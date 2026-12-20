"""驗收條件的勾選與 AI 判斷，存在資料庫（task_acceptance_items），所有人看到同一份。

- 勾選：任何專案成員都可以勾或取消勾選，代表「我確認這條做到了」；只是標記，不改變任務狀態
  （任務狀態仍由 GitHub 的 commit、PR、合併決定，見 services/github_sync.py）。記錄最後是誰、何時勾的
- AI 判斷：任何專案成員都可以請 AI 檢查，只是參考。每條判斷記錄檢查的時間（ai_at）與當時 PR 的 commit（ai_commit），
  畫面用前者顯示「AI 檢查同步時間」，用後者判斷 PR 之後有新 commit、結果是否過期
- 兩者互不影響：AI 重新檢查不會動勾選，勾選也不會改 AI 的判斷；條件內容被修改時，那一條的勾選與判斷一起重置
"""

from datetime import UTC, datetime

from app.core.errors import ApiError
from app.repo.memory import MemoryStore
from app.schemas.acceptance import AcceptanceCheck, AcceptanceItemState
from app.schemas.member import Member
from app.schemas.task import Task


def _now() -> str:
    return datetime.now(UTC).isoformat()


def normalized_items(task: Task) -> list[AcceptanceItemState]:
    """狀態清單的長度要和驗收條件一致（條件數量改變時補齊或截掉）"""
    items = list(task.acceptance_items)
    total = len(task.acceptance_criteria)
    return [*items[:total], *[AcceptanceItemState() for _ in range(total - len(items))]]


def set_tick(store: MemoryStore, me: Member, task_id: str, index: int, checked: bool) -> Task:
    """勾選或取消勾選一條驗收條件。能讀到這個專案（store）就是專案成員，所以不另外限制角色或任務狀態"""
    task = store.find_task(task_id)
    if not 0 <= index < len(task.acceptance_criteria):
        raise ApiError("找不到這條驗收條件", status=404, code="NOT_FOUND")
    items = normalized_items(task)
    items[index] = items[index].model_copy(
        update={"checked": checked, "by_id": me.id if checked else None, "at": _now() if checked else None}
    )
    task.acceptance_items = items
    return task


def record_ai_check(task: Task, check: AcceptanceCheck, commit: str | None = None) -> None:
    """把這次 AI 檢查的結論記下來（連同檢查時間與當時 PR 的 commit，之後用來判斷結果是否過期）。不動成員的勾選

    commit 是「AI 看的是哪個 commit」：背景自動檢查期間 PR 可能又有新 commit，所以由呼叫端指定；
    沒指定時用任務目前 PR 的 head commit"""
    commit = commit or (task.pr.head_sha if task.pr else None)
    items = normalized_items(task)
    now = _now()
    for i, result in enumerate(check.items[: len(items)]):
        items[i] = items[i].model_copy(
            update={
                "ai": result.ai,
                "ai_reason": result.evidence,
                "ai_at": now,
                "ai_commit": commit,
                "ai_ref": result.ref,
                "ai_prev": items[i].ai,  # 重新判斷之前的結論；原本符合、現在不符時畫面標示「比上次差」
            }
        )
    task.acceptance_items = items
