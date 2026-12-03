"""驗收條件的修改：只有 Leader 可以直接改，其他人只能建議，每次都留下紀錄並通知相關的人。

為什麼要有這個流程：驗收條件在核准派工後就鎖死，實作時才發現條件寫錯的話，只能硬過或退回；
但如果誰都能隨時改，就可能被惡意或不小心改動，影響別人的工作與審查。所以：
- Leader 可以改，改了立刻生效；負責人與審查者只能「建議」，由 Leader 接受或婉拒
- 一定要寫原因；已完成、已延後的任務不能改；至少要保留一條；條件數量有上限
- 只有被改的那一條會被重置（勾選與 AI 判斷），其他條件的狀態保留
- 審查中已經有人核准的，核准會被清掉，要依新的條件重新審查
- 每次修改都有紀錄（誰、何時、改了什麼、為什麼），並通知負責人與審查者
"""

import uuid
from datetime import UTC, datetime

from app.core.errors import ApiError
from app.repo.memory import MemoryStore
from app.schemas.acceptance import AcceptanceItemState
from app.schemas.criteria import CriteriaChange, CriteriaChangeInput, DecideCriteriaChangeInput
from app.schemas.member import Member
from app.schemas.task import Task
from app.services import acceptance_ticks
from app.services.task_lifecycle import can_review

EDITABLE_STATES = ("ASSIGNED", "TODO", "IN_PROGRESS", "IN_REVIEW")
MAX_CRITERIA = 12
MAX_PENDING_PER_MEMBER = 3
MIN_TEXT = 2
MAX_TEXT = 200


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _short(text: str, n: int = 24) -> str:
    return text if len(text) <= n else text[:n] + "…"


def _summary(change: CriteriaChange) -> str:
    where = f"第 {(change.position or 0) + 1} 條"
    if change.op == "replace":
        return f"{where}改成「{_short(change.new_text)}」"
    if change.op == "remove":
        return f"刪除{where}「{_short(change.old_text)}」"
    return f"新增「{_short(change.new_text)}」"


def _validate(task: Task, body: CriteriaChangeInput) -> tuple[int | None, str]:
    """回傳（位置，整理過的新內容）；不合規定就丟錯誤"""
    if task.state not in EDITABLE_STATES:
        raise ApiError("這個任務目前不能修改驗收條件", status=409, code="INVALID_STATE")
    if len(body.reason.strip()) < MIN_TEXT:
        raise ApiError("請說明為什麼要修改", status=422, code="VALIDATION_ERROR")
    criteria = task.acceptance_criteria
    text = body.text.strip()
    if body.op in ("replace", "add"):
        if not MIN_TEXT <= len(text) <= MAX_TEXT:
            raise ApiError(f"驗收條件請寫 {MIN_TEXT}–{MAX_TEXT} 個字", status=422, code="VALIDATION_ERROR")
        if text in criteria:
            raise ApiError("已經有一條一樣的驗收條件", status=422, code="VALIDATION_ERROR")
    if body.op in ("replace", "remove"):
        if body.position is None or not 0 <= body.position < len(criteria):
            raise ApiError("找不到這條驗收條件", status=404, code="NOT_FOUND")
    if body.op == "remove" and len(criteria) <= 1:
        raise ApiError("至少要保留一條驗收條件", status=409, code="INVALID_STATE")
    if body.op == "add" and len(criteria) >= MAX_CRITERIA:
        raise ApiError(f"驗收條件最多 {MAX_CRITERIA} 條", status=409, code="INVALID_STATE")
    return (body.position if body.op != "add" else None), text


def _apply(store: MemoryStore, task: Task, change: CriteriaChange) -> None:
    """把一次修改套用到任務：改驗收條件、只重置被改的那一條的狀態、清掉審查中的核准"""
    criteria = list(task.acceptance_criteria)
    items = acceptance_ticks.normalized_items(task)
    position = change.position or 0
    if change.op == "replace":
        criteria[position] = change.new_text
        items[position] = AcceptanceItemState()
    elif change.op == "add":
        criteria.append(change.new_text)
        items.append(AcceptanceItemState())
    else:
        del criteria[position]
        del items[position]
    task.acceptance_criteria = criteria
    task.acceptance_items = items
    task.edited = True
    if task.state == "IN_REVIEW" and task.approvals:
        task.approvals = []  # 條件變了，之前的核准是依舊條件，要重新審查
    applied = [c.revision or 0 for c in store.criteria_changes if c.task_id == task.id and c.status == "applied"]
    change.status = "applied"
    change.revision = max(applied, default=0) + 1


def _interested(task: Task) -> set[str]:
    """這個任務的相關人：負責人、審查者與指定的審查成員"""
    ids = {task.assignee_id, task.reviewer_id or "", *task.policy.targets}
    ids.discard("")
    return ids


def _notify_applied(store: MemoryStore, task: Task, change: CriteriaChange, by: Member, requester: str) -> None:
    text = f"驗收條件已修改（{_summary(change)}）：{change.reason}"
    for member_id in _interested(task) | {requester}:
        if member_id != by.id and member_id:
            store.notify(member_id, "info", task.id, by.id, text)


def propose(store: MemoryStore, me: Member, task_id: str, body: CriteriaChangeInput) -> CriteriaChange:
    task = store.find_task(task_id)
    is_leader = me.role == "Leader"
    if not is_leader and me.id != task.assignee_id and not can_review(task, me.id):
        raise ApiError("只有 Leader、任務負責人或審查者可以修改或建議修改驗收條件", status=403, code="FORBIDDEN")
    position, text = _validate(task, body)
    change = CriteriaChange(
        id=str(uuid.uuid4()),
        task_id=task.id,
        kind="edit" if is_leader else "suggestion",
        op=body.op,
        position=position,
        old_text=task.acceptance_criteria[position] if position is not None else "",
        new_text=text if body.op != "remove" else "",
        reason=body.reason.strip(),
        status="pending",
        requested_by=me.id,
        created_at=_now(),
    )
    if is_leader:
        _apply(store, task, change)
        change.decided_by, change.decided_at = me.id, change.created_at
        _notify_applied(store, task, change, me, requester=me.id)
    else:
        waiting = [
            c
            for c in store.criteria_changes
            if c.task_id == task.id and c.requested_by == me.id and c.status == "pending"
        ]
        if len(waiting) >= MAX_PENDING_PER_MEMBER:
            raise ApiError(
                f"你已經有 {MAX_PENDING_PER_MEMBER} 個建議在等 Leader 決定，請等 Leader 回覆後再提出新的",
                status=409,
                code="CONFLICT",
            )
        for leader in (m for m in store.members if m.role == "Leader" and m.id != me.id):
            store.notify(
                leader.id, "info", task.id, me.id, f"有人建議修改驗收條件（{_summary(change)}）：{change.reason}"
            )
    store.criteria_changes.append(change)
    return change


def decide(
    store: MemoryStore, me: Member, task_id: str, change_id: str, body: DecideCriteriaChangeInput
) -> CriteriaChange:
    task = store.find_task(task_id)
    if me.role != "Leader":
        raise ApiError("只有 Leader 可以決定要不要採用建議", status=403, code="FORBIDDEN")
    change = next((c for c in store.criteria_changes if c.id == change_id and c.task_id == task.id), None)
    if change is None:
        raise ApiError("找不到這個建議", status=404, code="NOT_FOUND")
    if change.status != "pending":
        raise ApiError("這個建議已經處理過了", status=409, code="CONFLICT")
    if body.accept:
        if task.state not in EDITABLE_STATES:
            raise ApiError("這個任務目前不能修改驗收條件", status=409, code="INVALID_STATE")
        criteria = task.acceptance_criteria
        if change.op in ("replace", "remove"):
            position = change.position if change.position is not None else -1
            if not 0 <= position < len(criteria) or criteria[position] != change.old_text:
                raise ApiError("這條驗收條件在建議之後已經被改過了，請對方重新建議", status=409, code="CONFLICT")
            if change.op == "remove" and len(criteria) <= 1:
                raise ApiError("至少要保留一條驗收條件", status=409, code="INVALID_STATE")
        if change.op == "add" and (change.new_text in criteria or len(criteria) >= MAX_CRITERIA):
            raise ApiError("已經有一樣的條件，或條件數量已達上限", status=409, code="CONFLICT")
        _apply(store, task, change)
    else:
        change.status = "declined"
    change.decided_by, change.decided_at, change.decided_note = me.id, _now(), body.note.strip()
    if body.accept:
        _notify_applied(store, task, change, me, requester=change.requested_by)
    elif change.requested_by != me.id:
        note = f"：{change.decided_note}" if change.decided_note else ""
        store.notify(change.requested_by, "info", task.id, me.id, f"你建議的修改沒有採用（{_summary(change)}）{note}")
    return change


def list_changes(store: MemoryStore, task_id: str) -> list[CriteriaChange]:
    """新的在前"""
    task = store.find_task(task_id)
    # 先依時間由舊到新穩定排序、再反轉：時間相同（時鐘精度不夠細）時，以新增的先後順序為準
    mine = sorted((c for c in store.criteria_changes if c.task_id == task.id), key=lambda c: c.created_at)
    return list(reversed(mine))
