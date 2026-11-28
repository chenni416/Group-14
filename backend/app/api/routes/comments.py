"""任務留言 API，對應前端 contracts.ts 的 comments。

前端 mock 實作（規則可直接當規格移植）：
- frontend/src/services/mock/collab.ts

GitHub 登入的成員讀寫資料庫（services/task_comments.py）。開發用的示範成員（X-Demo-User）沒有留言資料：
讀取回傳空清單，新增回 409，標為已讀不做任何事。

各端點是否已實作、資料來源（資料庫或記憶體）與是否需要登入，見 docs/api-status.md（由 scripts/route_status.py 產生）。
"""

import uuid

from fastapi import APIRouter
from sqlalchemy.orm import Session

from app.api.deps import Db, ProjectId
from app.core.auth import CurrentMember
from app.core.errors import ApiError
from app.schemas.collab import AddCommentInput, TaskComment
from app.schemas.member import Member
from app.services import projects, task_comments

router = APIRouter(tags=["任務留言"])


def _scope(me: Member, db: Session, project_id: str | None) -> tuple[uuid.UUID, uuid.UUID] | None:
    """(成員 id, 目前專案 id)；示範成員回傳 None"""
    member_id = projects.parse_uuid(me.id)
    if member_id is None:
        return None
    return member_id, projects.require_current_project_id(db, member_id, project_id)


@router.get(
    "/tasks/{task_id}/comments", operation_id="comments.list", summary="任務留言列表", response_model=list[TaskComment]
)
def list_comments(task_id: str, me: CurrentMember, db: Db, project_id: ProjectId = None) -> list[TaskComment]:
    scope = _scope(me, db, project_id)
    if scope is None:
        return []
    return task_comments.list_comments(db, scope[1], task_id)


@router.post(
    "/tasks/{task_id}/comments",
    operation_id="comments.add",
    summary="新增留言，@ 標注的成員會收到通知",
    response_model=TaskComment,
)
def add(task_id: str, body: AddCommentInput, me: CurrentMember, db: Db, project_id: ProjectId = None) -> TaskComment:
    scope = _scope(me, db, project_id)
    if scope is None:
        raise ApiError("示範身分沒有留言資料，請用 GitHub 登入", status=409, code="DEMO_NOT_SUPPORTED")
    return task_comments.add_comment(db, scope[1], scope[0], task_id, body)


@router.post(
    "/tasks/{task_id}/comments/read",
    operation_id="comments.markRead",
    summary="把目前登入者在這項任務的 @ 通知標為已處理",
    status_code=204,
)
def mark_read(task_id: str, me: CurrentMember, db: Db, project_id: ProjectId = None) -> None:
    scope = _scope(me, db, project_id)
    if scope is not None:
        task_comments.mark_read(db, scope[1], scope[0], task_id)
