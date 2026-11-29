"""問題回報（資料庫版）：回報、改派、回應、解決、要求重新規劃。讀取（列表）在 collab.py。

規則移植自前端 services/mock/collab.ts 的 issues 與 mocks/handlers/issues.ts（推薦處理人）。
問題是獨立的資料表（issues、issue_responses），不經過 MemoryStore，所以和 retros.py 一樣直接讀寫資料庫，
通知（type = issue，ref_id = 問題 id）也直接寫 notifications。

推薦處理人（三條規則）：
1. 問題類型為「前置依賴」：被依賴、尚未完成、負責人不是回報者的任務的負責人
2. 否則同領域、本 Sprint 剩餘容量最多的成員（排除回報者）
3. 都找不到時指給 Leader（不是回報者的 Leader；沒有就第一位成員）

與前端 mock 不同的地方（mock 沒有檢查，這裡補上）：
- 處理人、被改派的人必須是專案成員
- 已結案（resolved、replan）的問題不能再解決或要求重新規劃
- 通知專案所有的 Leader（mock 只有一位）
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.models import Issue as IssueRow
from app.models import IssueResponse as ResponseRow
from app.models import Notification as NotificationRow
from app.models import Sprint as SprintRow
from app.models import Task as TaskRow
from app.models import TaskDependency as DependencyRow
from app.schemas.collab import AssignIssueBody, Issue, ReportIssueInput, TextBody
from app.schemas.member import Member
from app.services import collab, projects

LOAD_STATES = ("TODO", "IN_PROGRESS", "IN_REVIEW")
CLOSED = ("resolved", "replan")


def _invalid(cond: bool, message: str) -> None:
    if not cond:
        raise ApiError(message, status=422, code="VALIDATION_ERROR")


def _forbid(cond: bool, message: str) -> None:
    if not cond:
        raise ApiError(message, status=403, code="FORBIDDEN")


def _not_found(message: str) -> ApiError:
    return ApiError(message, status=404, code="NOT_FOUND")


def _members(db: Session, project_id: uuid.UUID) -> dict[uuid.UUID, Member]:
    return {uuid.UUID(m.id): m for m in projects.list_project_members(db, project_id)}


def _member(members: dict[uuid.UUID, Member], raw: str) -> uuid.UUID:
    key = projects.parse_uuid(raw)
    if key is None or key not in members:
        raise _not_found("找不到這位成員")
    return key


def _issue(db: Session, project_id: uuid.UUID, issue_id: str) -> IssueRow:
    """這個專案的問題（問題所屬的專案由任務決定）；寫入時鎖住該列"""
    key = projects.parse_uuid(issue_id)
    row = (
        db.scalars(
            select(IssueRow)
            .join(TaskRow, IssueRow.task_id == TaskRow.id)
            .where(IssueRow.id == key, TaskRow.project_id == project_id)
            .with_for_update(of=IssueRow)
        ).one_or_none()
        if key
        else None
    )
    if row is None:
        raise _not_found("找不到這個問題")
    return row


def _result(db: Session, project_id: uuid.UUID, issue_id: uuid.UUID) -> Issue:
    return next(i for i in collab.list_issues(db, project_id) if i.id == str(issue_id))


def _notify(
    db: Session, to: uuid.UUID | None, sender: uuid.UUID, task_id: uuid.UUID, issue_id: uuid.UUID, text: str
) -> None:
    if to is None or to == sender:
        return
    db.add(
        NotificationRow(
            recipient_member_id=to,
            sender_member_id=sender,
            type="issue",
            task_id=task_id,
            ref_id=issue_id,
            text=text,
            created_at=datetime.now(UTC),
        )
    )


def _notify_leaders(
    db: Session,
    members: dict[uuid.UUID, Member],
    sender: uuid.UUID,
    task_id: uuid.UUID,
    issue_id: uuid.UUID,
    text: str,
    *,
    skip: uuid.UUID | None = None,
) -> None:
    for member_id, m in members.items():
        if m.role == "Leader" and member_id != skip:
            _notify(db, member_id, sender, task_id, issue_id, text)


def _resolve_notifications(db: Session, issue_id: uuid.UUID) -> None:
    db.execute(update(NotificationRow).where(NotificationRow.ref_id == issue_id).values(status="done"))


# ---------- 推薦處理人 ----------


def recommend_owner(
    db: Session, task: TaskRow, issue_type: str, members: dict[uuid.UUID, Member], reporter: uuid.UUID
) -> tuple[uuid.UUID, str]:
    """(推薦的處理人, 理由)"""
    if issue_type == "dependency":
        deps = db.scalars(
            select(TaskRow)
            .join(DependencyRow, DependencyRow.depends_on_task_id == TaskRow.id)
            .where(DependencyRow.task_id == task.id)
            .order_by(TaskRow.code)
        )
        for dep in deps:
            if dep.state != "DONE" and dep.assignee_member_id and dep.assignee_member_id != reporter:
                name = members[dep.assignee_member_id].name if dep.assignee_member_id in members else "成員"
                return dep.assignee_member_id, f"被依賴的 {dep.code} 由 {name} 負責"

    sprint = db.get(SprintRow, task.sprint_id)
    capacity = (sprint.capacity if sprint else None) or {}
    load: dict[uuid.UUID, int] = {}
    for assignee, points in db.execute(
        select(TaskRow.assignee_member_id, TaskRow.story_points).where(
            TaskRow.sprint_id == task.sprint_id, TaskRow.state.in_(LOAD_STATES), TaskRow.assignee_member_id.is_not(None)
        )
    ):
        load[assignee] = load.get(assignee, 0) + points
    candidates = [
        (member_id, m, int(capacity.get(str(member_id), m.capacity)) - load.get(member_id, 0))
        for member_id, m in members.items()
        if m.domain == task.domain and member_id != reporter
    ]
    if candidates:
        member_id, m, remain = max(candidates, key=lambda c: c[2])  # 剩餘容量相同時取先加入的
        return member_id, f"{m.name} 與此任務同領域，剩餘容量最多（{remain} SP）"

    leader = next((i for i, m in members.items() if m.role == "Leader" and i != reporter), None)
    return leader or next(iter(members)), "同領域沒有可協助的成員，指給 Leader 判斷"


# ---------- 寫入 ----------


def report(db: Session, project_id: uuid.UUID, me: Member, member_id: uuid.UUID, body: ReportIssueInput) -> Issue:
    """回報問題：系統推薦處理人（回報者也可以指定），通知處理人與 Leader"""
    description = body.description.strip()
    _invalid(bool(description), "請描述遇到的問題")
    task = db.scalars(
        select(TaskRow).where(TaskRow.project_id == project_id, TaskRow.code == body.task_id)
    ).one_or_none()
    if task is None:
        raise _not_found("找不到這個任務")
    members = _members(db, project_id)
    prefer = _member(members, body.prefer_owner_id) if body.prefer_owner_id else None
    suggested, reason = recommend_owner(db, task, body.type, members, member_id)
    owner = prefer or suggested
    now = datetime.now(UTC)
    row = IssueRow(
        task_id=task.id,
        type=body.type,
        description=description,
        reporter_member_id=member_id,
        owner_member_id=owner,
        suggested_owner_member_id=suggested,
        owner_reason=f"回報者指定；系統推薦：{reason}" if prefer and prefer != suggested else reason,
        status="assigned",
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.flush()
    _notify(db, owner, member_id, task.id, row.id, f"請你協助處理：{description}")
    text = f"新問題已指派給 {members[owner].name}，可改派：{description}"
    _notify_leaders(db, members, member_id, task.id, row.id, text, skip=owner)
    db.commit()
    return _result(db, project_id, row.id)


def assign(db: Session, project_id: uuid.UUID, member_id: uuid.UUID, issue_id: str, body: AssignIssueBody) -> Issue:
    """Leader 改派處理人"""
    row = _issue(db, project_id, issue_id)
    if row.status in CLOSED:
        raise ApiError("這個問題已經結案", status=409, code="INVALID_STATE")
    owner = _member(_members(db, project_id), body.owner_id)
    row.owner_member_id = owner
    row.status = "assigned"
    row.updated_at = datetime.now(UTC)
    _resolve_notifications(db, row.id)
    _notify(db, owner, member_id, row.task_id, row.id, f"請你協助處理：{row.description}")
    db.commit()
    return _result(db, project_id, row.id)


def respond(
    db: Session, project_id: uuid.UUID, me: Member, member_id: uuid.UUID, issue_id: str, body: TextBody
) -> Issue:
    """處理人或 Leader 回應，通知回報者"""
    row = _issue(db, project_id, issue_id)
    _forbid(row.owner_member_id == member_id or me.role == "Leader", "只有處理人或 Leader 可以回應")
    text = body.text.strip()
    _invalid(bool(text), "請填寫回應內容")
    if row.status in CLOSED:
        raise ApiError("這個問題已經結案", status=409, code="INVALID_STATE")
    now = datetime.now(UTC)
    db.add(ResponseRow(issue_id=row.id, author_member_id=member_id, text=text, created_at=now))
    row.status = "responded"
    row.updated_at = now
    _resolve_notifications(db, row.id)
    _notify(db, row.reporter_member_id, member_id, row.task_id, row.id, f"你回報的問題已回應：{text}")
    db.commit()
    return _result(db, project_id, row.id)


def resolve(db: Session, project_id: uuid.UUID, me: Member, member_id: uuid.UUID, issue_id: str) -> Issue:
    """回報者或 Leader 確認解決"""
    row = _issue(db, project_id, issue_id)
    _forbid(row.reporter_member_id == member_id or me.role == "Leader", "只有回報者或 Leader 可以確認解決")
    if row.status in CLOSED:
        raise ApiError("這個問題已經結案", status=409, code="INVALID_STATE")
    row.status = "resolved"
    row.updated_at = datetime.now(UTC)
    _resolve_notifications(db, row.id)
    db.commit()
    return _result(db, project_id, row.id)


def replan(db: Session, project_id: uuid.UUID, me: Member, member_id: uuid.UUID, issue_id: str) -> Issue:
    """回報者或 Leader 要求重新規劃，通知 Leader"""
    row = _issue(db, project_id, issue_id)
    _forbid(row.reporter_member_id == member_id or me.role == "Leader", "只有回報者或 Leader 可以要求重新規劃")
    if row.status in CLOSED:
        raise ApiError("這個問題已經結案", status=409, code="INVALID_STATE")
    row.status = "replan"
    row.updated_at = datetime.now(UTC)
    _resolve_notifications(db, row.id)
    _notify_leaders(
        db, _members(db, project_id), member_id, row.task_id, row.id, f"需要重新規劃：{row.description}", skip=member_id
    )
    db.commit()
    return _result(db, project_id, row.id)
