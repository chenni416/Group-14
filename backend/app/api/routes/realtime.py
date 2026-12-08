"""即時更新 API（S-242）：通知與目前專案的任務、Sprint 變動，見 app/services/realtime.py

前端：frontend/src/services/http/realtimeStream.ts（用 fetch 讀串流，才能帶 Authorization 標頭）
"""

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.api.deps import Db, ProjectId, SessionFactory
from app.core.auth import AccountMember
from app.repo import Store
from app.services import projects, realtime

router = APIRouter(tags=["即時更新"])


@router.get(
    "/realtime",
    operation_id="realtime.subscribe",
    summary="即時更新（Server-Sent Events）：我的通知、目前專案的任務與 Sprint",
    response_class=StreamingResponse,
)
async def subscribe(
    request: Request,
    store: Store,
    me: AccountMember,
    db: Db,
    open_session: SessionFactory,
    project_id: ProjectId = None,
) -> StreamingResponse:
    member_id = projects.parse_uuid(me.id)
    if member_id is None:

        def read() -> realtime.Snapshot:
            return realtime.memory_snapshot(store, me.id)
    else:
        # 帳號層級：專案無效（例如剛被移出）時不報錯，只推送通知；前端從專案失效復原後會重新連線
        current = projects.current_membership(db, member_id, project_id, strict=False)
        current_id = current[0].id if current else None

        def read() -> realtime.Snapshot:
            return realtime.db_snapshot(member_id, current_id, open_session)

    # 登入驗證用完這個 session 就歸還連線：串流期間每次檢查另外開新的 session，不整條連線都佔住
    db.close()
    return StreamingResponse(
        realtime.event_stream(read, request.is_disconnected),
        media_type="text/event-stream",
        # X-Accel-Buffering：請 nginx 等代理伺服器不要緩衝，事件才會即時送到瀏覽器
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
