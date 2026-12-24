"""偵測到新 commit 後，在背景重新判定驗收條件（S112）。

- 觸發：GitHub 同步發現某任務 PR 的 head commit 變了。
  同步平常來自 webhook 收到事件後的背景同步，也可能來自補救用的 POST /github/sync
  （app/services/github_webhook.py），所以有 webhook 時，push 之後就會自動重新判定
- 只處理：進行中或審查中、而且**已經有任一成員按過「請 AI 幫我看」**的任務
  （結果存在資料庫，所有人共用；避免默默替沒人要的任務花錢）
- 控制：同一個任務至少間隔 2 分鐘；每次同步最多處理 3 個任務
- AI 呼叫期間不持有專案的鎖、也不佔用資料庫連線：先讀取並整理程式碼、關掉連線、呼叫 AI，
  最後再重新載入（這時才上鎖）把結論寫回，所以不會擋住其他人的操作
- 單一任務失敗（GitHub 或 AI 暫時有問題）只記錄，不影響其他任務，也不影響同步本身
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from app.ai.llm import LlmClient, get_llm
from app.core.errors import ApiError
from app.db.session import get_sessionmaker
from app.repo import db_store
from app.schemas.task import Task
from app.services import acceptance_ai, acceptance_code, acceptance_state

log = logging.getLogger(__name__)

MAX_TASKS_PER_SYNC = 3
MIN_INTERVAL = timedelta(minutes=2)
ACTIVE_STATES = ("IN_PROGRESS", "IN_REVIEW")


def eligible(task: Task | None, now: datetime) -> bool:
    if task is None or task.state not in ACTIVE_STATES or task.pr is None or not task.pr.head_sha:
        return False
    judged = [i for i in task.acceptance_items if i.ai]
    if not judged:
        return False  # 沒有人要求過 AI 檢查
    if all(i.ai_commit == task.pr.head_sha for i in judged):
        return False  # 已經是最新的 commit
    last = max((datetime.fromisoformat(i.ai_at) for i in judged if i.ai_at), default=None)
    return last is None or now - last >= MIN_INTERVAL


def run(project_id: uuid.UUID, task_codes: list[str], llm: LlmClient | None = None) -> list[str]:
    """回傳這次實際重新判定的任務編號"""
    try:
        client = llm or get_llm()
    except ApiError as exc:
        log.warning("自動重新判定驗收條件：AI 無法使用（%s）", exc.message)
        return []
    done: list[str] = []
    for code in task_codes[:MAX_TASKS_PER_SYNC]:
        try:
            if _check_one(project_id, code, client):
                done.append(code)
        except Exception:  # noqa: BLE001 - 背景工作：任何錯誤都只記錄
            log.exception("自動重新判定 %s 的驗收條件失敗", code)
    return done


def _check_one(project_id: uuid.UUID, code: str, llm: LlmClient) -> bool:
    session = get_sessionmaker()
    # 1. 讀取：判斷要不要做、向 GitHub 取程式碼，然後把連線還回去
    with session() as db:
        store, _ = db_store.load(db, project_id)
        task = store.tasks.get(code)
        if not eligible(task, datetime.now(UTC)) or task is None or task.pr is None:
            return False
        sha = task.pr.head_sha
        code_ctx, note = acceptance_code.load_code_context(db, project_id, task)
        snapshot = task.model_copy(deep=True)
    # 2. 呼叫 AI（沒有鎖、沒有連線）
    result = acceptance_ai.check_delivery(snapshot, llm, code_ctx, note)
    # 3. 寫回：重新載入（這時才上鎖），任務狀態可能已經改變
    with session() as db:
        store, snap = db_store.load(db, project_id, lock=True)
        current = store.tasks.get(code)
        if current is None or current.state not in ACTIVE_STATES:
            return False
        acceptance_state.record_ai_check(current, result, commit=sha)
        db_store.save(db, store, snap)
        db.commit()
    return True
