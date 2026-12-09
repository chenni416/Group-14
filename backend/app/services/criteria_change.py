"""驗收條件的修改：專案裡的每位成員都可以直接修改，立刻生效，不需要 Leader 同意；每次都留下紀錄並通知相關的人。

為什麼這樣設計：實作時才發現條件寫錯、或做法和原本的規劃不同是常態，
所以讓成員直接改，而不是卡在等人同意。追蹤改成「改了什麼、誰改的」，而不是事前核准：
- 任何成員都可以新增、改寫、刪除驗收條件，改了立刻生效
- 每次修改都有紀錄（誰、何時、改了什麼、為什麼），只增不改，可以追溯來源
- 通知任務負責人與 Leader（修改的人自己不用通知）
- 已完成、已延後的任務不能改；至少要保留一條；條件數量有上限
- 只有被改的那一條會被重置（AI 判斷），其他條件的狀態保留
- 原因可以不填，但填了會一起記錄與通知

舊版「成員建議、Leader 決定」留下的等待中建議，仍可以用 `decide` 處理（任何成員都可以接受或婉拒），
不會再產生新的建議。
"""

import uuid
from datetime import UTC, datetime

from app.core.errors import ApiError
from app.repo.memory import MemoryStore
from app.schemas.acceptance import AcceptanceItemState
from app.schemas.criteria import CriteriaChange, CriteriaChangeInput, DecideCriteriaChangeInput
from app.schemas.member import Member
from app.schemas.task import Task
from app.services import acceptance_state

EDITABLE_STATES = ("ASSIGNED", "TODO", "IN_PROGRESS", "IN_REVIEW")
MAX_CRITERIA = 12
MIN_TEXT = 2
MAX_TEXT = 200
BRANCH_AI_PREFIX = "[AI 分支檢查] "
"""新 branch 的 AI 檢查（services/branch_check.py）新增條件時，修改紀錄的原因以這個開頭；
條件本身是否「AI 新增」記在 task_acceptance_items.ai_added"""
SCOPE_AI_PREFIX = "[AI 新 commit 檢查] "
"""任務的 branch 有新 commit 時，AI 檢查（services/scope_check.py）新增條件的修改紀錄，原因以這個開頭；
每個任務 24 小時內最多新增幾條，就是由這個開頭的紀錄算出來的（不另外記在資料表）"""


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
    """把一次修改套用到任務：改驗收條件、只重置被改的那一條的 AI 判斷"""
    criteria = list(task.acceptance_criteria)
    items = acceptance_state.normalized_items(task)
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
    applied = [c.revision or 0 for c in store.criteria_changes if c.task_id == task.id and c.status == "applied"]
    change.status = "applied"
    change.revision = max(applied, default=0) + 1


def _interested(store: MemoryStore, task: Task) -> set[str]:
    """這個任務的相關人：負責人與所有 Leader"""
    ids = {task.assignee_id, *(m.id for m in store.members if m.role == "Leader")}
    ids.discard("")
    return ids


def _notify_applied(store: MemoryStore, task: Task, change: CriteriaChange, by: Member, requester: str) -> None:
    who = next((m.name for m in store.members if m.id == change.requested_by), "")
    reason = f"：{change.reason}" if change.reason else ""
    text = f"{who or '成員'}修改了驗收條件（{_summary(change)}）{reason}"
    for member_id in _interested(store, task) | {requester}:
        if member_id != by.id and member_id:
            store.notify(member_id, "info", task.id, by.id, text)


def propose(store: MemoryStore, me: Member, task_id: str, body: CriteriaChangeInput) -> CriteriaChange:
    """修改驗收條件：任何成員都可以改，立刻生效（沿用 propose 這個名稱，端點路徑不變）"""
    task = store.find_task(task_id)
    position, text = _validate(task, body)
    change = CriteriaChange(
        id=str(uuid.uuid4()),
        task_id=task.id,
        kind="edit",
        op=body.op,
        position=position,
        old_text=task.acceptance_criteria[position] if position is not None else "",
        new_text=text if body.op != "remove" else "",
        reason=body.reason.strip(),
        status="pending",
        requested_by=me.id,
        created_at=_now(),
    )
    _apply(store, task, change)
    change.decided_by, change.decided_at = me.id, change.created_at
    _notify_applied(store, task, change, me, requester=me.id)
    store.criteria_changes.append(change)
    return change


def add_by_branch_ai(
    store: MemoryStore, task: Task, author: Member, branch: str, text: str, reason: str
) -> CriteriaChange:
    """新 branch 的 AI 檢查新增一條驗收條件（加在 branch 作者自己的任務上）。

    和成員直接新增走同一套檢查與紀錄；紀錄的修改人是 branch 作者（那是他的 branch），原因以 BRANCH_AI_PREFIX 開頭。
    通知任務負責人與 Leader（作者自己不用通知）"""
    position, clean = _validate(task, CriteriaChangeInput(op="add", text=text))
    reason = f"{BRANCH_AI_PREFIX}branch「{branch}」{reason}".strip()
    change = CriteriaChange(
        id=str(uuid.uuid4()),
        task_id=task.id,
        kind="edit",
        op="add",
        position=position,
        old_text="",
        new_text=clean,
        reason=reason,
        status="pending",
        requested_by=author.id,
        created_at=_now(),
    )
    _apply(store, task, change)
    task.acceptance_items[-1].ai_added = True
    change.decided_by, change.decided_at = author.id, change.created_at
    for member_id in _interested(store, task):
        if member_id != author.id:
            store.notify(
                member_id,
                "info",
                task.id,
                author.id,
                f"AI 依 branch「{branch}」為 {task.id} 新增了驗收條件：{_short(clean, 40)}",
            )
    store.criteria_changes.append(change)
    return change


def add_by_commit_ai(
    store: MemoryStore, task: Task, texts: list[str], commit: str, reason: str
) -> list[CriteriaChange]:
    """任務的 branch 有新 commit，AI 檢查發現做了現有條件沒涵蓋的事：替這個任務新增驗收條件。

    只加在這個任務自己身上（呼叫端保證）；紀錄的修改人是任務負責人（那是他的 branch），原因以 SCOPE_AI_PREFIX 開頭並寫明
    是依哪個 commit。條件標示「AI 新增」。通知任務負責人與所有 Leader（一則，列出新增的條件）"""
    assignee = next((m for m in store.members if m.id == task.assignee_id), None)
    if assignee is None:
        raise ApiError("這個任務沒有負責人", status=409, code="INVALID_STATE")
    reason = f"{SCOPE_AI_PREFIX}commit {commit[:7]}：{' '.join(reason.split())[:MAX_TEXT]}".strip()
    changes: list[CriteriaChange] = []
    for text in texts:
        position, clean = _validate(task, CriteriaChangeInput(op="add", text=text))
        change = CriteriaChange(
            id=str(uuid.uuid4()),
            task_id=task.id,
            kind="edit",
            op="add",
            position=position,
            old_text="",
            new_text=clean,
            reason=reason,
            status="pending",
            requested_by=assignee.id,
            created_at=_now(),
        )
        _apply(store, task, change)
        task.acceptance_items[-1].ai_added = True
        change.decided_by, change.decided_at = assignee.id, change.created_at
        store.criteria_changes.append(change)
        changes.append(change)
    if changes:
        listed = "；".join(_short(c.new_text, 30) for c in changes)
        for member_id in _interested(store, task):
            store.notify(
                member_id,
                "info",
                task.id,
                assignee.id,
                f"AI 依新的 commit（{commit[:7]}）為 {task.id} 新增了 {len(changes)} 條驗收條件：{listed}",
            )
    return changes


def decide(
    store: MemoryStore, me: Member, task_id: str, change_id: str, body: DecideCriteriaChangeInput
) -> CriteriaChange:
    """處理舊版留下的等待中建議（任何成員都可以）；之後不會再產生新的建議"""
    task = store.find_task(task_id)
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
