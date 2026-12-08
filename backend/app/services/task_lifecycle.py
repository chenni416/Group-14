"""任務核准派工之後的流程：成員接受／協商退回，以及 Sprint 啟動與結束。

規則移植自前端 services/mock/tasks.ts（accept、negotiate、sprints.start、sprints.end）。
操作的是 MemoryStore；GitHub 登入的成員由 `ProjectStore` 載入與寫回資料庫（見 repo/db_store.py）。

開始開發、送審、審查、完成都不是在這裡操作：任務的 TODO／IN_PROGRESS／IN_REVIEW／DONE
由 GitHub 的 branch、commit、PR 決定（services/github_sync.py），看板只顯示結果。

與前端 mock 不同的地方（mock 沒有檢查，這裡補上，避免 API 被亂序呼叫）：
- 每個動作都檢查任務目前的狀態（例如只有 PENDING_MEMBER 的任務可以接受）
- 通知 Leader 時通知專案所有的 Leader（mock 只有一位）

還沒做：Sprint 結束時自動建立回顧（retros）。
"""

from app.core.errors import ApiError
from app.repo.memory import MemoryStore
from app.schemas.member import Member
from app.schemas.sprint import EndSprintResult, Sprint, SprintSummary, StartSprintResult
from app.schemas.task import NegotiateInput, Negotiation, ReturnSnapshot, Task
from app.services.task_edit_flow import defer_task, delete_task

BOARD_STATES = ("TODO", "IN_PROGRESS", "IN_REVIEW", "DONE")
"""上看板的狀態（Sprint 啟動後）"""


def is_unfinished(task: Task) -> bool:
    return task.state in BOARD_STATES and task.state != "DONE"


def carry_owner(task: Task) -> str:
    return task.carry_assignee_id or task.assignee_id


def carry_points(task: Task) -> int:
    return task.carry_points if task.carry_points is not None else task.story_points


def carry_confirmer(task: Task) -> str:
    """需要確認帶入／延後決定的成員：帶入給新負責人確認，延後給目前負責人確認"""
    return task.assignee_id if task.carry is False else carry_owner(task)


def carry_answer(task: Task) -> str:
    if task.carry:
        return "已接受帶入下個 Sprint"
    return "已確認移除" if task.carry_remove else "已確認延後"


def _leaders(store: MemoryStore) -> list[Member]:
    return [m for m in store.members if m.role == "Leader"]


def _notify_leaders(store: MemoryStore, type_: str, task: Task, from_id: str, text: str) -> None:
    for leader in _leaders(store):
        if leader.id != from_id:
            store.notify(leader.id, type_, task.id, from_id, text)  # type: ignore[arg-type]


def _assignee_only(task: Task, me: Member, action: str) -> None:
    if task.assignee_id != me.id:
        raise ApiError(f"只有負責人可以{action}", status=403, code="FORBIDDEN")


def _expect_state(task: Task, states: tuple[str, ...], action: str) -> None:
    if task.state not in states:
        raise ApiError(f"任務目前的狀態（{task.state}）不能{action}", status=409, code="INVALID_STATE")


# ---------- 成員：接受與協商退回 ----------


def accept(store: MemoryStore, me: Member, task_id: str) -> Task:
    task = store.find_task(task_id)
    if task.carry_status == "pending":  # 上一輪任務的帶入／延後決定
        if carry_confirmer(task) != me.id:
            raise ApiError("只有被指派的成員可以確認", status=403, code="FORBIDDEN")
        task.carry_status = "accepted"
        store.resolve_notifications(task.id, ["invite"])
        _notify_leaders(store, "info", task, me.id, carry_answer(task))
        return task
    _assignee_only(task, me, "接受")
    _expect_state(task, ("PENDING_MEMBER",), "接受")
    task.state = "ASSIGNED"
    store.resolve_notifications(task.id, ["invite"])
    _notify_leaders(store, "info", task, me.id, "已接受任務指派")
    return task


def _snapshot(task: Task) -> ReturnSnapshot:
    return ReturnSnapshot(
        title=task.title,
        acceptance_criteria=list(task.acceptance_criteria),
        story_points=task.story_points,
        story_points_reason=task.story_points_reason,
        assignee_id=task.assignee_id,
        policy=task.policy.model_copy(deep=True),
    )


def negotiate(store: MemoryStore, me: Member, task_id: str, body: NegotiateInput) -> Task:
    reason = body.reason.strip()
    if not reason:
        raise ApiError("請填寫原因", status=422, code="VALIDATION_ERROR")
    task = store.find_task(task_id)
    if task.carry_status == "pending":
        if carry_confirmer(task) != me.id:
            raise ApiError("只有被指派的成員可以協商", status=403, code="FORBIDDEN")
        task.carry_status = "returned"
        task.negotiation = Negotiation(by_id=me.id, reason=reason, suggest_id=body.suggest_id)
    else:
        _assignee_only(task, me, "協商")
        _expect_state(task, ("PENDING_MEMBER",), "協商退回")
        task.state = "RETURNED"
        task.negotiation = Negotiation(by_id=me.id, reason=reason, suggest_id=body.suggest_id, target=body.target)
        task.return_snapshot = _snapshot(task)
    store.resolve_notifications(task.id, ["invite"])
    _notify_leaders(store, "returned", task, me.id, reason)
    return task


# ---------- Sprint 啟動與結束 ----------


def _summary(store: MemoryStore, sprint_id: int) -> SprintSummary:
    tasks = [t for t in store.sprint_tasks(sprint_id) if t.state != "DEFERRED"]
    return SprintSummary(
        total=sum(t.story_points for t in tasks),
        done=sum(t.story_points for t in tasks if t.state == "DONE"),
        tasks=len(tasks),
    )


def start_sprint(store: MemoryStore, sprint_id: int) -> StartSprintResult:
    """啟動規劃中的 Sprint：所有任務都被成員接受、上一輪帶入／延後的決定都被確認後，
    上一輪未完成的任務依決定帶入（改派、改點數）或延後到延續事項，本輪任務進入待辦"""
    sprint = store.find_sprint(sprint_id)
    if sprint.status != "planning":
        raise ApiError("只有規劃中的 Sprint 可以啟動", status=409, code="INVALID_STATE")
    ready = store.plan_tasks(sprint_id)
    if not ready:
        raise ApiError("這個 Sprint 還沒有任務", status=409, code="SPRINT_NOT_READY")
    waiting = [t.id for t in ready if t.state != "ASSIGNED"]
    if waiting:
        raise ApiError(f"仍有任務未被成員接受：{'、'.join(waiting)}", status=409, code="SPRINT_NOT_READY")
    prev_id = store.prev_sprint_id(sprint_id)
    prev_tasks = store.sprint_tasks(prev_id) if prev_id is not None else []
    unconfirmed = [t.id for t in prev_tasks if is_unfinished(t) and t.carry_status not in (None, "accepted")]
    if unconfirmed:
        raise ApiError(
            f"仍有上輪任務的帶入或延後決定未被成員確認：{'、'.join(unconfirmed)}", status=409, code="SPRINT_NOT_READY"
        )

    carried = deferred = removed = 0
    if prev_id is not None:
        prev = store.find_sprint(prev_id)
        prev.summary = _summary(store, prev_id)
        for t in prev_tasks:
            if not is_unfinished(t):
                continue
            if t.carry_remove:  # 決定移除：刪除任務（含指向它的相依與通知）
                delete_task(store, t.id)
                removed += 1
                continue
            if t.carry is not False:  # 尚未決定的任務視為帶入
                t.assignee_id = carry_owner(t)
                t.story_points = carry_points(t)
                t.sprint_id = sprint_id
                carried += 1
            else:
                defer_task(store, t, prev.name, f"{t.id} {t.title}")
                deferred += 1
            t.carry = None
            t.carry_remove = False
            t.carry_assignee_id = None
            t.carry_points = None
            t.carry_status = None
        prev.status = "closed"
    for other in store.sprints.values():  # 不會同時有兩個進行中的 Sprint
        if other.status == "active" and other.id != sprint_id:
            other.summary = _summary(store, other.id)
            other.status = "closed"

    # 延續事項：選擇移除的刪掉，繼續保留的下次規劃再決定
    store.backlog = [b for b in store.backlog if not (b.used_in_sprint_id is None and b.decision == "remove")]
    for b in store.backlog:
        if b.used_in_sprint_id is None:
            b.decision = None
    for t in ready:
        t.state = "TODO"
    sprint.status = "active"
    sprint.step = 5
    store.active_sprint_id = sprint_id
    store.planning_sprint_id = None
    return StartSprintResult(carried_over=carried, deferred=deferred, removed=removed)


def end_sprint(store: MemoryStore, sprint_id: int) -> EndSprintResult:
    sprint: Sprint = store.find_sprint(sprint_id)
    if sprint.status != "active":
        raise ApiError("只有進行中的 Sprint 可以結束", status=409, code="INVALID_STATE")
    sprint.summary = _summary(store, sprint_id)
    sprint.status = "closed"
    return EndSprintResult(unfinished=sum(1 for t in store.sprint_tasks(sprint_id) if is_unfinished(t)))
