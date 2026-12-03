"""驗收條件的勾選與 AI 判斷：負責人與審查者都可以勾，Leader 不另外限制。

勾選只是「我確認這條做到了」的標記，不會改變任務狀態；核准或要求修改時，勾選結果會寫進驗收紀錄。
資料存在 `task.acceptance_items`（資料表 task_acceptance_items），開發中就可以勾，不必等到送審。
"""

from datetime import UTC, datetime

from app.core.errors import ApiError
from app.repo.memory import MemoryStore
from app.schemas.acceptance import AcceptanceCheck, AcceptanceItemState
from app.schemas.member import Member
from app.schemas.task import Task
from app.services.task_lifecycle import can_review

TICKABLE_STATES = ("IN_PROGRESS", "IN_REVIEW")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def normalized_items(task: Task) -> list[AcceptanceItemState]:
    """狀態清單的長度要和驗收條件一致（條件數量改變時補齊或截掉）"""
    items = list(task.acceptance_items)
    total = len(task.acceptance_criteria)
    return [*items[:total], *[AcceptanceItemState() for _ in range(total - len(items))]]


def set_tick(store: MemoryStore, me: Member, task_id: str, index: int, checked: bool) -> Task:
    task = store.find_task(task_id)
    if task.state not in TICKABLE_STATES:
        raise ApiError("開始開發之後、完成之前才能勾選驗收條件", status=409, code="INVALID_STATE")
    if me.id != task.assignee_id and not can_review(task, me.id):
        raise ApiError("只有任務負責人或審查者可以勾選驗收條件", status=403, code="FORBIDDEN")
    if not 0 <= index < len(task.acceptance_criteria):
        raise ApiError("找不到這條驗收條件", status=404, code="NOT_FOUND")

    items = normalized_items(task)
    items[index] = items[index].model_copy(
        update={"checked": checked, "by_id": me.id if checked else None, "at": _now() if checked else None}
    )
    task.acceptance_items = items
    return task


def record_ai_check(task: Task, check: AcceptanceCheck, commit: str | None = None) -> None:
    """把這次 AI 檢查的結論記下來（連同當時 PR 的 commit，之後用來判斷結果是否過期）。不動人工勾選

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
