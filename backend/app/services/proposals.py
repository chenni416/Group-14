"""提案（資料庫版）：新增、留言、Leader 決策。讀取（列表）在 collab.py。

規則移植自前端 services/mock/collab.ts 的 proposals。提案是獨立的資料表（proposals、proposal_comments），
不經過 MemoryStore，和 retros.py、issues.py 一樣直接讀寫資料庫。

- 新增：提案屬於目前進行中的 Sprint（沒有進行中時用最近的 Sprint）；通知專案所有的 Leader（發送者除外）
- 決策：只有 Leader，只能決策一次，必須填理由；選「延到下個 Sprint」時寫入延續事項，下次規劃再決定；
  通知提案人（type = info）

與前端 mock 不同的地方：
- 相關任務必須是這個專案的任務
- 專案還沒有任何 Sprint 時不能提案（提案要屬於某個 Sprint）
- 寫入時鎖住該提案，兩位 Leader 同時決策只有第一位成功
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.models import BacklogItem as BacklogRow
from app.models import Notification as NotificationRow
from app.models import Proposal as ProposalRow
from app.models import ProposalComment as CommentRow
from app.models import Sprint as SprintRow
from app.models import Task as TaskRow
from app.schemas.collab import CreateProposalInput, DecideProposalInput, Proposal, TextBody
from app.schemas.member import Member
from app.services import collab, notifications, projects


def _invalid(cond: bool, message: str) -> None:
    if not cond:
        raise ApiError(message, status=422, code="VALIDATION_ERROR")


def _proposal(db: Session, project_id: uuid.UUID, proposal_id: str) -> ProposalRow:
    """這個專案的提案（提案屬於哪個專案由 Sprint 決定）；鎖住該列"""
    key = projects.parse_uuid(proposal_id)
    row = (
        db.scalars(
            select(ProposalRow)
            .join(SprintRow, ProposalRow.sprint_id == SprintRow.id)
            .where(ProposalRow.id == key, SprintRow.project_id == project_id)
            .with_for_update(of=ProposalRow)
        ).one_or_none()
        if key
        else None
    )
    if row is None:
        raise ApiError("找不到這個提案", status=404, code="NOT_FOUND")
    return row


def _result(db: Session, project_id: uuid.UUID, proposal_id: uuid.UUID) -> Proposal:
    return next(p for p in collab.list_proposals(db, project_id) if p.id == str(proposal_id))


def _current_sprint(db: Session, project_id: uuid.UUID) -> SprintRow:
    active = db.scalars(select(SprintRow).where(SprintRow.project_id == project_id, SprintRow.status == "active"))
    sprint = (
        active.first()
        or db.scalars(
            select(SprintRow).where(SprintRow.project_id == project_id).order_by(SprintRow.number.desc())
        ).first()
    )
    if sprint is None:
        raise ApiError("專案還沒有 Sprint，不能提案", status=409, code="NO_SPRINT")
    return sprint


def create(db: Session, project_id: uuid.UUID, member_id: uuid.UUID, body: CreateProposalInput) -> Proposal:
    title = body.title.strip()
    _invalid(bool(title), "請輸入提案標題")
    task = None
    if body.task_id:
        task = db.scalars(
            select(TaskRow).where(TaskRow.project_id == project_id, TaskRow.code == body.task_id)
        ).one_or_none()
        if task is None:
            raise ApiError("找不到這個任務", status=404, code="NOT_FOUND")
    sprint = _current_sprint(db, project_id)
    row = ProposalRow(
        sprint_id=sprint.id,
        task_id=task.id if task else None,
        title=title,
        description=body.description.strip(),
        kind=body.kind,
        author_member_id=member_id,
        status="open",
        decision="",
        created_at=datetime.now(UTC),
    )
    db.add(row)
    db.flush()
    for leader in (m for m in projects.list_project_members(db, project_id) if m.role == "Leader"):
        notifications.add_for_task(
            db,
            uuid.UUID(leader.id),
            member_id,
            "proposal",
            task.id if task else None,
            row.id,
            f"新提案待決策：{title}",
        )
    db.commit()
    return _result(db, project_id, row.id)


def comment(db: Session, project_id: uuid.UUID, member_id: uuid.UUID, proposal_id: str, body: TextBody) -> Proposal:
    row = _proposal(db, project_id, proposal_id)
    text = body.text.strip()
    _invalid(bool(text), "請輸入留言")
    db.add(CommentRow(proposal_id=row.id, author_member_id=member_id, text=text, created_at=datetime.now(UTC)))
    db.commit()
    return _result(db, project_id, row.id)


def decide(
    db: Session, project_id: uuid.UUID, me: Member, member_id: uuid.UUID, proposal_id: str, body: DecideProposalInput
) -> Proposal:
    row = _proposal(db, project_id, proposal_id)
    if row.status != "open":
        raise ApiError("這個提案已經決策", status=409, code="INVALID_STATE")
    reason = body.reason.strip()
    _invalid(bool(reason), "請填寫決策理由")
    row.status = body.decision
    row.decision = reason
    row.decided_by_member_id = member_id
    db.execute(update(NotificationRow).where(NotificationRow.ref_id == row.id).values(status="done"))
    if body.decision == "nextSprint":
        # 下次規劃時在「上輪 Sprint 統整」決定納入、保留或移除
        db.add(
            BacklogRow(
                project_id=project_id, text=f"提案「{row.title}」", kind="deferred", from_sprint_id=row.sprint_id
            )
        )
    if row.author_member_id:
        notifications.add_for_task(
            db,
            row.author_member_id,
            member_id,
            "info",
            row.task_id,
            row.id,
            f"你的提案「{row.title}」已決策：{reason}",
        )
    db.commit()
    return _result(db, project_id, row.id)
