"""回顧 API，對應前端 contracts.ts 的 retros。

前端 mock 實作（規則可直接當規格移植）：
- frontend/src/services/mock/collab.ts

GitHub 登入的成員讀寫資料庫（services/retros.py）。開發用的示範成員（X-Demo-User）沒有回顧資料：
讀取回傳空的回顧，寫入回 409。

各端點是否已實作、資料來源（資料庫或記憶體）與是否需要登入，見 docs/api-status.md（由 scripts/route_status.py 產生）。
"""

import uuid

from fastapi import APIRouter
from sqlalchemy.orm import Session

from app.api.deps import Db, ProjectId
from app.core.auth import CurrentMember, require_leader
from app.core.errors import ApiError
from app.schemas.collab import AddRetroActionInput, Retro, SubmitRetroEntryInput
from app.schemas.member import Member
from app.services import projects, retros

router = APIRouter(tags=["回顧"])


def _scope(me: Member, db: Session, project_id: str | None) -> tuple[uuid.UUID, uuid.UUID] | None:
    """(成員 id, 目前專案 id)；示範成員回傳 None"""
    member_id = projects.parse_uuid(me.id)
    if member_id is None:
        return None
    return member_id, projects.require_current_project_id(db, member_id, project_id)


def _demo_write() -> ApiError:
    return ApiError("示範身分沒有回顧資料，請用 GitHub 登入", status=409, code="DEMO_NOT_SUPPORTED")


@router.get("/sprints/{sprint_id}/retro", operation_id="retros.get", summary="單一 Sprint 的回顧", response_model=Retro)
def get_retros(sprint_id: int, me: CurrentMember, db: Db, project_id: ProjectId = None) -> Retro:
    scope = _scope(me, db, project_id)
    if scope is None:
        return Retro(sprint_id=sprint_id, status="open", entries=[], actions=[])
    return retros.get_retro(db, scope[1], sprint_id)


@router.get("/retros", operation_id="retros.list", summary="所有回顧", response_model=list[Retro])
def list_retros(me: CurrentMember, db: Db, project_id: ProjectId = None) -> list[Retro]:
    scope = _scope(me, db, project_id)
    if scope is None:
        return []
    return retros.list_retros(db, scope[1])


@router.post(
    "/sprints/{sprint_id}/retro/entries",
    operation_id="retros.submitEntry",
    summary="送出個人回顧",
    response_model=Retro,
)
def submit_entry(
    sprint_id: int, body: SubmitRetroEntryInput, me: CurrentMember, db: Db, project_id: ProjectId = None
) -> Retro:
    scope = _scope(me, db, project_id)
    if scope is None:
        raise _demo_write()
    return retros.submit_entry(db, scope[1], scope[0], sprint_id, body)


@router.post(
    "/sprints/{sprint_id}/retro/actions", operation_id="retros.addAction", summary="新增改善行動", response_model=Retro
)
def add_action(
    sprint_id: int, body: AddRetroActionInput, me: CurrentMember, db: Db, project_id: ProjectId = None
) -> Retro:
    scope = _scope(me, db, project_id)
    if scope is None:
        raise _demo_write()
    return retros.add_action(db, scope[1], sprint_id, body)


@router.post(
    "/sprints/{sprint_id}/retro/actions/{action_id}/toggle",
    operation_id="retros.toggleAction",
    summary="切換改善行動完成狀態",
    response_model=Retro,
)
def toggle_action(sprint_id: int, action_id: str, me: CurrentMember, db: Db, project_id: ProjectId = None) -> Retro:
    scope = _scope(me, db, project_id)
    if scope is None:
        raise _demo_write()
    return retros.toggle_action(db, scope[1], me, scope[0], sprint_id, action_id)


@router.post("/sprints/{sprint_id}/retro/close", operation_id="retros.close", summary="結束回顧", response_model=Retro)
def close(sprint_id: int, me: CurrentMember, db: Db, project_id: ProjectId = None) -> Retro:
    require_leader(me)
    scope = _scope(me, db, project_id)
    if scope is None:
        raise _demo_write()
    return retros.close_retro(db, scope[1], sprint_id)
