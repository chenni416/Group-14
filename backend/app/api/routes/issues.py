"""問題回報 API，對應前端 contracts.ts 的 issues。

前端 mock 實作（規則可直接當規格移植）：
- frontend/src/services/mock/collab.ts
- frontend/src/mocks/handlers/issues.ts

GitHub 登入的成員讀寫資料庫（services/issues.py、collab.py）。開發用的示範成員（X-Demo-User）沒有問題資料：
讀取回傳空清單，寫入回 409。

各端點是否已實作、資料來源（資料庫或記憶體）與是否需要登入，見 docs/api-status.md（由 scripts/route_status.py 產生）。
"""

import uuid

from fastapi import APIRouter
from sqlalchemy.orm import Session

from app.api.deps import Db, ProjectId
from app.core.auth import CurrentMember, require_leader
from app.core.errors import ApiError
from app.schemas.collab import AssignIssueBody, Issue, ReportIssueInput, TextBody
from app.schemas.member import Member
from app.services import collab, issues, projects

router = APIRouter(tags=["問題回報"])


def _scope(me: Member, db: Session, project_id: str | None) -> tuple[uuid.UUID, uuid.UUID]:
    """(成員 id, 目前專案 id)；開發用的示範成員（X-Demo-User）沒有問題資料，不能寫入"""
    member_id = projects.parse_uuid(me.id)
    if member_id is None:
        raise ApiError("示範身分沒有問題資料，請用 GitHub 登入", status=409, code="DEMO_NOT_SUPPORTED")
    return member_id, projects.require_current_project_id(db, member_id, project_id)


@router.get("/issues", operation_id="issues.list", summary="問題列表", response_model=list[Issue])
def list_issues(me: CurrentMember, db: Db, project_id: ProjectId = None) -> list[Issue]:
    member_id = projects.parse_uuid(me.id)
    if member_id is None:  # 示範成員（X-Demo-User）沒有問題資料
        return []
    return collab.list_issues(db, projects.require_current_project_id(db, member_id, project_id))


@router.post("/issues", operation_id="issues.report", summary="回報問題（系統推薦處理人並通知）", response_model=Issue)
def report(body: ReportIssueInput, me: CurrentMember, db: Db, project_id: ProjectId = None) -> Issue:
    member_id, current = _scope(me, db, project_id)
    return issues.report(db, current, me, member_id, body)


@router.post("/issues/{id}/assign", operation_id="issues.assign", summary="改派處理人", response_model=Issue)
def assign(id: str, body: AssignIssueBody, me: CurrentMember, db: Db, project_id: ProjectId = None) -> Issue:
    require_leader(me)
    member_id, current = _scope(me, db, project_id)
    return issues.assign(db, current, member_id, id, body)


@router.post("/issues/{id}/respond", operation_id="issues.respond", summary="回應問題", response_model=Issue)
def respond(id: str, body: TextBody, me: CurrentMember, db: Db, project_id: ProjectId = None) -> Issue:
    member_id, current = _scope(me, db, project_id)
    return issues.respond(db, current, me, member_id, id, body)


@router.post("/issues/{id}/resolve", operation_id="issues.resolve", summary="標記已解決", response_model=Issue)
def resolve(id: str, me: CurrentMember, db: Db, project_id: ProjectId = None) -> Issue:
    member_id, current = _scope(me, db, project_id)
    return issues.resolve(db, current, me, member_id, id)


@router.post(
    "/issues/{id}/replan", operation_id="issues.replan", summary="需要重新規劃（通知 Leader）", response_model=Issue
)
def replan(id: str, me: CurrentMember, db: Db, project_id: ProjectId = None) -> Issue:
    member_id, current = _scope(me, db, project_id)
    return issues.replan(db, current, me, member_id, id)
