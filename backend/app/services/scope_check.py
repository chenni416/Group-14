"""任務的 branch 有新 commit 時，AI 檢查有沒有做了現有驗收條件沒涵蓋的事，有的話自動新增驗收條件。

- 觸發：GitHub 同步（webhook 與補救用的 POST /github/sync 共用 github_sync.sync_project）發現
  某個**已經對應到任務**的 branch
  有新的 commit 或 PR 的 head 變了（`SyncResult.new_commit_tasks`），接著在背景請 AI 檢查。
  和 services/auto_check.py（重新判定既有條件）、services/branch_check.py（沒有對應任務的新 branch）是同一套背景作法；
  這裡先執行，auto_check 之後照它自己的規則判定
- 只處理：進行中、審查中的任務。其他任務的規格完全不碰；只加在這個任務自己身上
- AI 看到的（一次呼叫）：任務目標與目前全部的驗收條件、「自上次檢查之後」新的 commit 訊息
  （新的在前，最多 MAX_COMMITS 個）、
  PR 標題與說明（最多 MAX_BODY 字）、變更的檔案路徑（最多 MAX_FILES 個）。**不讀程式碼內容**。
  預設答案是「沒有超出現有條件」，只有 commit 明確做了條件沒涵蓋的事才提出新條件
- AI 的輸出不被信任：長度、重複（不分大小寫與空白）、數量都由程式檢查；通過的才新增
- 上限（都是常數，下面）：每次每個任務最多 MAX_NEW_PER_RUN 條；每個任務滾動 24 小時最多 MAX_PER_DAY 條
  （從修改紀錄裡原因以 SCOPE_AI_PREFIX 開頭的紀錄算出來，重新啟動也不會失效）；驗收條件總數仍不超過 12 條；
  同一個任務兩次檢查至少間隔 MIN_INTERVAL；每次同步最多檢查 MAX_TASKS_PER_RUN 個任務；
  每個專案每小時最多 MAX_PROJECT_CALLS_PER_HOUR 次這種 AI 呼叫。
  這是系統自己觸發的，不計入成員每分鐘的 AI 次數（ai_limits）
- 「上次檢查到哪個 commit」只放在這個行程的記憶體（`memory`）：不新增資料表欄位。重新啟動後每個任務最多多檢查一次
  （AI 的預設答案是不新增，而且 24 小時上限來自資料庫，所以不會因此失控）；有多個行程時各自記錄
- AI 呼叫期間不持有專案的鎖、也不佔用資料庫連線：先讀取、關掉連線、呼叫 AI，最後重新載入（這時才上鎖）寫回，
  並重新檢查任務狀態與上限（讀取到寫回之間可能已經改變）
- 單一任務失敗（GitHub 或 AI 暫時有問題）只記錄，不影響其他任務，也不影響同步本身
"""

import logging
import threading
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.ai import audit
from app.ai.llm import LlmClient, get_llm
from app.ai.prompts import load_prompt
from app.ai.schemas import LlmScopeCheck
from app.core.errors import ApiError
from app.db.session import get_sessionmaker
from app.models import GithubCommit as CommitRow
from app.repo import db_store
from app.repo.memory import MemoryStore
from app.schemas.task import Task
from app.services import branch_check, criteria_change, github_sync
from app.services._render import block, task_text

log = logging.getLogger(__name__)

ACTIVE_STATES = ("IN_PROGRESS", "IN_REVIEW")
MAX_TASKS_PER_RUN = 3
"""每次同步最多檢查幾個任務"""
MAX_NEW_PER_RUN = 2
"""每次檢查每個任務最多新增幾條"""
MAX_PER_DAY = 3
"""每個任務滾動 24 小時最多新增幾條（含所有次檢查）"""
DAY = timedelta(hours=24)
MIN_INTERVAL = timedelta(minutes=5)
"""同一個任務兩次檢查至少間隔多久"""
MAX_PROJECT_CALLS_PER_HOUR = 20
HOUR = timedelta(hours=1)
MAX_COMMITS = 30
MAX_FILES = 60
MAX_BODY = 2000
MAX_MESSAGE = 300
SEEN_LIMIT = 200
"""記住的 commit 數量上限（只用來判斷哪些 commit 是新的）"""

Key = tuple[uuid.UUID, str]
"""（專案, 任務編號）"""


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ScopeMemory:
    """這個行程的記憶體：每個任務上次檢查到的 commit、上次檢查的時間，以及每個專案最近一小時的 AI 呼叫次數。
    時間來源可以注入（測試用），執行緒安全。重新啟動歸零"""

    def __init__(self, clock: Callable[[], datetime] = _utcnow) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._seen: dict[Key, tuple[str, frozenset[str]]] = {}
        self._attempted: dict[Key, datetime] = {}
        self._calls: dict[uuid.UUID, deque[datetime]] = {}

    def now(self) -> datetime:
        return self.clock()

    def spaced(self, key: Key) -> bool:
        """距離上次檢查這個任務已經夠久了嗎"""
        with self._lock:
            last = self._attempted.get(key)
        return last is None or self.now() - last >= MIN_INTERVAL

    def seen(self, key: Key) -> tuple[str, frozenset[str]] | None:
        with self._lock:
            return self._seen.get(key)

    def attempt(self, key: Key) -> None:
        with self._lock:
            self._attempted[key] = self.now()

    def done(self, key: Key, head: str, shas: set[str]) -> None:
        with self._lock:
            self._seen[key] = (head, frozenset(shas))

    def allow_project_call(self, project_id: uuid.UUID) -> bool:
        """這個專案這一小時還可以再呼叫 AI 嗎？可以的話同時記一次"""
        now = self.now()
        with self._lock:
            calls = self._calls.setdefault(project_id, deque())
            while calls and now - calls[0] >= HOUR:
                calls.popleft()
            if len(calls) >= MAX_PROJECT_CALLS_PER_HOUR:
                return False
            calls.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._seen.clear()
            self._attempted.clear()
            self._calls.clear()
        self.clock = _utcnow


memory = ScopeMemory()


# ---------- 規則 ----------


def _when(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def added_today(store: MemoryStore, task: Task, now: datetime) -> int:
    """這個任務最近 24 小時內，由這種檢查新增的條件數（從修改紀錄算）"""
    return sum(
        1
        for c in store.criteria_changes
        if c.task_id == task.id
        and c.status == "applied"
        and c.reason.startswith(criteria_change.SCOPE_AI_PREFIX)
        and now - _when(c.created_at) < DAY
    )


def capacity(store: MemoryStore, task: Task, now: datetime) -> int:
    """這次最多還能新增幾條：每次上限、24 小時上限、驗收條件總數上限，取最小的"""
    return min(
        MAX_NEW_PER_RUN,
        MAX_PER_DAY - added_today(store, task, now),
        criteria_change.MAX_CRITERIA - len(task.acceptance_criteria),
    )


def clean_new_criteria(task: Task, texts: list[str], limit: int) -> list[str]:
    """AI 提出的新條件：2–200 字、去掉任務已有的與彼此重複的（不分大小寫與空白），最多 limit 條"""
    seen = {"".join(c.split()).lower() for c in task.acceptance_criteria}
    out: list[str] = []
    for raw in texts[:10]:
        if len(out) >= limit:
            break
        text = " ".join(str(raw).split())
        key = "".join(text.split()).lower()
        if not criteria_change.MIN_TEXT <= len(text) <= criteria_change.MAX_TEXT or key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _applicable(task: Task | None) -> bool:
    return task is not None and task.state in ACTIVE_STATES and bool(task.assignee_id)


# ---------- 讀取、AI、寫回 ----------


@dataclass
class Prepared:
    key: Key
    user: str
    head: str
    shas: set[str]
    task_id: str


def _commit_lines(rows: list, seen: frozenset[str] | None) -> tuple[list[str], set[str], list]:
    """（新的 commit 訊息，目前所有 commit 的 sha，新的 commit 資料列）"""
    shas = {r.sha for r in rows}
    new = [r for r in rows if seen is None or r.sha not in seen]
    lines = [f"- {' '.join(r.message.split())[:MAX_MESSAGE]}" for r in new[:MAX_COMMITS]]
    return lines, shas, new


def _changes_text(task: Task, files: list[str]) -> str:
    pr = task.pr
    pr_text = (
        f"PR #{pr.number} {pr.title or ''}\nPR 說明：{' '.join((pr.summary or '').split())[:MAX_BODY] or '（無）'}"
        if pr is not None
        else "（沒有 PR）"
    )
    return f"{pr_text}\n變更的檔案：\n" + "\n".join(f"- {f}" for f in files[:MAX_FILES])


def prepare(db, project_id: uuid.UUID, store: MemoryStore, code: str) -> Prepared | None:  # noqa: ANN001
    """判斷這個任務要不要檢查，並整理要給 AI 的資料；不用檢查回傳 None"""
    task = store.tasks.get(code)
    if not _applicable(task) or task is None:
        return None
    key: Key = (project_id, code)
    if not memory.spaced(key):
        return None
    if capacity(store, task, memory.now()) <= 0:
        return None
    rows = list(
        db.execute(
            select(CommitRow.sha, CommitRow.message, CommitRow.branch)
            .where(CommitRow.project_id == project_id, CommitRow.task_code == code)
            .order_by(CommitRow.committed_at.desc(), CommitRow.sha)
            .limit(SEEN_LIMIT)
        )
    )
    head = (task.pr.head_sha if task.pr and task.pr.head_sha else "") or (rows[0].sha if rows else "")
    if not head:
        return None
    remembered = memory.seen(key)
    if remembered is not None and remembered[0] == head:
        return None  # 這個 commit 已經檢查過
    lines, shas, new = _commit_lines(rows, remembered[1] if remembered else None)
    if not new:
        memory.done(key, head, shas)  # head 變了但沒有新的 commit（例如 PR 重新指向）：記下來就好
        return None
    files = list(task.pr.changed_files or []) if task.pr else []
    if not files:
        branch = (
            new[0].branch if new else ""
        ) or task.branch  # 以實際記錄 commit 的 branch 為準（任務記錄的名稱可能不同）
        try:
            project = github_sync._linked_project(db, project_id)  # noqa: SLF001
            facts = branch_check.gather_facts(db, project, branch) if branch else None
            files = list(facts.files) if facts else []
        except Exception:  # noqa: BLE001 - 讀不到變更的檔案時只用 commit 訊息判斷
            log.info("新 commit 的範圍檢查：讀不到 %s 的變更檔案", code)
    if not memory.allow_project_call(project_id):
        log.info("新 commit 的範圍檢查：專案 %s 這一小時的 AI 次數已用完", project_id)
        return None
    user = (
        block("task_spec", task_text(task))
        + "\n\n"
        + block("new_commits", "\n".join(lines))
        + "\n\n"
        + block("branch_changes", _changes_text(task, files))
    )
    return Prepared(key=key, user=user, head=head, shas=shas, task_id=task.id)


def _check_one(project_id: uuid.UUID, code: str, llm: LlmClient) -> tuple[bool, int]:
    """回傳（有沒有呼叫 AI，新增了幾條）"""
    session = get_sessionmaker()
    with session() as db:  # 1. 讀取：判斷要不要做、整理資料，然後把連線還回去
        store, _ = db_store.load(db, project_id)
        prepared = prepare(db, project_id, store, code)
    if prepared is None:
        return False, 0
    memory.attempt(prepared.key)  # 失敗也算一次，間隔從現在開始算
    # 2. 呼叫 AI（沒有鎖、沒有連線）
    result = llm.generate_json(system=load_prompt("scope_check"), user=prepared.user, schema=LlmScopeCheck)
    memory.done(prepared.key, prepared.head, prepared.shas)  # AI 有回答就記下檢查到這個 commit（沒有新增也一樣）
    added = 0
    with session() as db:  # 3. 寫回：重新載入（這時才上鎖），狀態與上限可能已經改變
        store, snap = db_store.load(db, project_id, lock=True)
        current = store.tasks.get(code)
        if not _applicable(current) or current is None:
            return True, 0
        room = capacity(store, current, memory.now())
        texts = clean_new_criteria(current, list(result.new_criteria), room) if room > 0 else []
        dropped = len(result.new_criteria) - len(texts)
        if dropped > 0:
            audit.note("scope_check_drop", f"AI 提出 {len(result.new_criteria)} 條，採用 {len(texts)} 條", task_id=code)
        if texts:
            criteria_change.add_by_commit_ai(store, current, texts, prepared.head, result.reason)
            db_store.save(db, store, snap)
            db.commit()
            added = len(texts)
    return True, added


def run(project_id: uuid.UUID, task_codes: list[str], llm: LlmClient | None = None) -> list[str]:
    """回傳這次新增了驗收條件的任務編號"""
    if not task_codes:
        return []
    try:
        client = llm or get_llm()
    except ApiError as exc:
        log.warning("新 commit 的範圍檢查：AI 無法使用（%s）", exc.message)
        return []
    changed: list[str] = []
    called = 0
    for code in task_codes:
        if called >= MAX_TASKS_PER_RUN:
            break
        try:
            did_call, added = _check_one(project_id, code, client)
        except Exception:  # noqa: BLE001 - 背景工作：任何錯誤都只記錄
            log.exception("新 commit 的範圍檢查 %s 失敗", code)
            called += 1  # 失敗也算一個，避免一直重試同一批
            continue
        called += int(did_call)
        if added:
            changed.append(code)
    return changed
