"""最新動態 API，對應前端 contracts.ts 的 activity（Dashboard 的「最新動態」）"""

from fastapi import APIRouter

from app.api.deps import Db, ProjectId
from app.core.auth import CurrentMember
from app.schemas.activity import Activity
from app.services import activity, projects

router = APIRouter(tags=["最新動態"])


@router.get("/activity", operation_id="activity.list", summary="目前專案的最新動態", response_model=list[Activity])
def list_activity(me: CurrentMember, db: Db, project_id: ProjectId = None) -> list[Activity]:
    member_id = projects.parse_uuid(me.id)
    if member_id is None:  # 示範成員（X-Demo-User）沒有動態資料
        return []
    return activity.recent(db, projects.require_current_project_id(db, member_id, project_id))
