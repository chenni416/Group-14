"""通知 API，對應前端 contracts.ts 的 notifications。

- GitHub 登入的成員：讀寫 notifications 資料表（app/services/notifications.py）
- 開發用的示範成員（X-Demo-User）：沿用記憶體版假資料（MemoryStore）
- 即時推播（S-242）：GET /notifications/stream，見 app/services/notification_stream.py

前端 mock 實作（規則可直接當規格移植）：
- frontend/src/services/mock/tasks.ts
"""

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.api.deps import Db, SessionFactory
from app.core.auth import AccountMember
from app.repo import Store
from app.schemas.collab import Notification
from app.services import notification_stream, notifications, projects, workspace_flow

router = APIRouter(tags=["通知"])


@router.get(
    "/notifications", operation_id="notifications.list", summary="目前登入者的通知", response_model=list[Notification]
)
def list_notifications(store: Store, me: AccountMember, db: Db) -> list[Notification]:
    member_id = projects.parse_uuid(me.id)
    if member_id is None:
        return workspace_flow.list_notifications(store, me)
    return notifications.list_mine(db, member_id)


@router.get(
    "/notifications/stream",
    operation_id="notifications.stream",
    summary="通知即時推播（Server-Sent Events，S-242）",
    response_class=StreamingResponse,
)
async def stream_notifications(
    request: Request, store: Store, me: AccountMember, db: Db, open_session: SessionFactory
) -> StreamingResponse:
    member_id = projects.parse_uuid(me.id)
    # 登入驗證用完這個 session 就歸還連線：串流期間每次檢查另外開新的 session，不整條連線都佔住
    db.close()

    def read() -> notification_stream.NotificationState:
        if member_id is None:
            return notification_stream.memory_state(store, me.id)
        return notification_stream.db_state(member_id, open_session)

    return StreamingResponse(
        notification_stream.event_stream(read, request.is_disconnected),
        media_type="text/event-stream",
        # X-Accel-Buffering：請 nginx 等代理伺服器不要緩衝，事件才會即時送到瀏覽器
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/notifications/read-all", operation_id="notifications.markAllRead", summary="全部標為已讀", status_code=204
)
def mark_all_read(me: AccountMember, db: Db) -> None:
    member_id = projects.parse_uuid(me.id)
    if member_id is not None:
        notifications.mark_all_read(db, member_id)


@router.post("/notifications/{id}/read", operation_id="notifications.markRead", summary="標為已讀", status_code=204)
def mark_read(id: str, me: AccountMember, db: Db) -> None:
    member_id = projects.parse_uuid(me.id)
    if member_id is not None:
        notifications.mark_read(db, member_id, id)
