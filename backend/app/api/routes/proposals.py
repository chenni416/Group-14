"""提案 API，對應前端 contracts.ts 的 proposals。

前端 mock 實作（規則可直接當規格移植）：
- frontend/src/services/mock/collab.ts

各端點是否已實作、資料來源（資料庫或記憶體）與是否需要登入，見 docs/api-status.md（由 scripts/route_status.py 產生）。
"""

import uuid

from fastapi import APIRouter
from sqlalchemy.orm import Session

from app.api.deps import Db, ProjectId
from app.core.auth import CurrentMember, require_leader
from app.core.errors import ApiError
from app.schemas.collab import CreateProposalInput, DecideProposalInput, Proposal, TextBody
from app.schemas.member import Member
from app.services import collab, projects, proposals

router = APIRouter(tags=["提案"])


def _scope(me: Member, db: Session, project_id: str | None) -> tuple[uuid.UUID, uuid.UUID]:
    """(成員 id, 目前專案 id)；開發用的示範成員（X-Demo-User）沒有提案資料，不能寫入"""
    member_id = projects.parse_uuid(me.id)
    if member_id is None:
        raise ApiError("示範身分沒有提案資料，請用 GitHub 登入", status=409, code="DEMO_NOT_SUPPORTED")
    return member_id, projects.require_current_project_id(db, member_id, project_id)


@router.get("/proposals", operation_id="proposals.list", summary="提案列表", response_model=list[Proposal])
def list_proposals(me: CurrentMember, db: Db, project_id: ProjectId = None) -> list[Proposal]:
    member_id = projects.parse_uuid(me.id)
    if member_id is None:  # 示範成員（X-Demo-User）沒有提案資料
        return []
    return collab.list_proposals(db, projects.require_current_project_id(db, member_id, project_id))


@router.post("/proposals", operation_id="proposals.create", summary="新增提案（通知 Leader）", response_model=Proposal)
def create(body: CreateProposalInput, me: CurrentMember, db: Db, project_id: ProjectId = None) -> Proposal:
    member_id, current = _scope(me, db, project_id)
    return proposals.create(db, current, member_id, body)


@router.post("/proposals/{id}/comments", operation_id="proposals.comment", summary="提案留言", response_model=Proposal)
def comment(id: str, body: TextBody, me: CurrentMember, db: Db, project_id: ProjectId = None) -> Proposal:
    member_id, current = _scope(me, db, project_id)
    return proposals.comment(db, current, member_id, id, body)


@router.post("/proposals/{id}/decide", operation_id="proposals.decide", summary="Leader 決策", response_model=Proposal)
def decide(id: str, body: DecideProposalInput, me: CurrentMember, db: Db, project_id: ProjectId = None) -> Proposal:
    require_leader(me)
    member_id, current = _scope(me, db, project_id)
    return proposals.decide(db, current, me, member_id, id, body)
