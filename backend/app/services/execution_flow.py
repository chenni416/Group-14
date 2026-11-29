"""執行計畫的儲存、確認與勾選（負責人操作自己任務的計畫）。

AI 產生計畫建議在 task_flow.suggest_execution_plan。規則移植自前端 services/mock/collab.ts 的 execution。
操作的是 MemoryStore；GitHub 登入的成員由 `ProjectStore` 載入與寫回資料庫（execution_plans，見 repo/db_store.py）。

與前端 mock 不同的地方（mock 沒有檢查，這裡補上，避免 API 被亂填呼叫）：
- Checklist、Checkpoint、前置條件的 id 不能重複（勾選是用 id 找項目）
- Checklist 項目的 acIndex 必須是存在的驗收條件
"""

from datetime import UTC, datetime

from app.core.errors import ApiError
from app.repo.memory import MemoryStore
from app.schemas.collab import ChecklistItem, Checkpoint, DepCheck, ExecutionPlan, SaveExecutionPlanInput
from app.schemas.member import Member
from app.schemas.task import Task

PLAN_STATES = ("ASSIGNED", "TODO", "IN_PROGRESS")
"""可以建立執行計畫的狀態：任務接受後、完成前"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _owned_task(store: MemoryStore, me: Member, task_id: str) -> Task:
    task = store.find_task(task_id)
    if task.assignee_id != me.id:
        raise ApiError("只有負責人可以建立或調整執行計畫", status=403, code="FORBIDDEN")
    return task


def _plan(store: MemoryStore, task_id: str) -> ExecutionPlan:
    plan = store.plans.get(task_id)
    if plan is None:
        raise ApiError("這個任務還沒有執行計畫", status=404, code="NOT_FOUND")
    return plan


def _invalid(cond: bool, message: str) -> None:
    if not cond:
        raise ApiError(message, status=422, code="VALIDATION_ERROR")


def _unique(ids: list[str], label: str) -> None:
    _invalid(len(set(ids)) == len(ids), f"{label}的 id 不能重複")


def save_plan(store: MemoryStore, me: Member, task_id: str, body: SaveExecutionPlanInput) -> ExecutionPlan:
    """儲存（沒有計畫時建立）；已確認的計畫可以直接編輯"""
    task = _owned_task(store, me, task_id)
    current = store.plans.get(task_id)
    if current is None and task.state not in PLAN_STATES:
        raise ApiError("任務接受後、完成前才能建立執行計畫", status=409, code="INVALID_STATE")
    _invalid(all(c.text.strip() for c in body.checklist), "Checklist 項目不能是空白")
    _invalid(all(c.title.strip() for c in body.checkpoints), "Checkpoint 需要名稱")
    _invalid(all(c.text.strip() for c in body.dep_checks), "前置條件不能是空白")
    _unique([c.id for c in body.checklist], "Checklist 項目")
    _unique([c.id for c in body.checkpoints], "Checkpoint")
    _unique([c.id for c in body.dep_checks], "前置條件")
    criteria = len(task.acceptance_criteria)
    _invalid(
        all(c.ac_index is None or 0 <= c.ac_index < criteria for c in body.checklist),
        "Checklist 對應的驗收條件不存在",
    )
    plan = current or ExecutionPlan(
        task_id=task_id, checklist=[], checkpoints=[], dep_checks=[], origin="human", edited=False, confirmed_at=None
    )
    plan.checklist = [ChecklistItem(**{**c.model_dump(), "text": c.text.strip()}) for c in body.checklist]
    plan.checkpoints = [Checkpoint(**{**c.model_dump(), "title": c.title.strip()}) for c in body.checkpoints]
    plan.dep_checks = [DepCheck(**{**c.model_dump(), "text": c.text.strip()}) for c in body.dep_checks]
    if plan.origin == "ai":
        plan.edited = True
    store.plans[task_id] = plan
    return plan


def confirm_plan(store: MemoryStore, me: Member, task_id: str) -> ExecutionPlan:
    _owned_task(store, me, task_id)
    plan = store.plans.get(task_id)
    _invalid(plan is not None and bool(plan.checklist), "請先建立至少一個 Checklist 項目")
    assert plan is not None
    plan.confirmed_at = _now()
    return plan


def toggle_item(store: MemoryStore, me: Member, task_id: str, item_id: str) -> ExecutionPlan:
    _owned_task(store, me, task_id)
    plan = _plan(store, task_id)
    item = next((c for c in plan.checklist if c.id == item_id), None)
    if item is None:
        raise ApiError("找不到 Checklist 項目", status=404, code="NOT_FOUND")
    item.done = not item.done
    return plan


def toggle_checkpoint(store: MemoryStore, me: Member, task_id: str, checkpoint_id: str) -> ExecutionPlan:
    _owned_task(store, me, task_id)
    plan = _plan(store, task_id)
    cp = next((c for c in plan.checkpoints if c.id == checkpoint_id), None)
    if cp is None:
        raise ApiError("找不到 Checkpoint", status=404, code="NOT_FOUND")
    cp.reached_at = None if cp.reached_at else _now()
    return plan
