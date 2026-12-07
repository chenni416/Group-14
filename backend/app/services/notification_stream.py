"""通知即時推播（S-242）：Server-Sent Events 串流，讓通知鈴不用重新整理就更新。

- 連上（包含斷線後重新連上）時馬上送出目前的通知狀態，前端據此補上斷線期間錯過的通知
- 之後每 POLL_SECONDS 秒檢查一次：通知新增，或狀態改變（例如任務被接受、通知被標為已讀）就推播
- 沒有變化時每 HEARTBEAT_SECONDS 秒送一行註解（心跳），避免代理伺服器把閒置的連線切斷
- 每條連線最多 MAX_SECONDS 秒就結束，前端會自動重新連線；這樣重新部署或存檔重啟時不會被長連線卡住
- 每次檢查都開新的資料庫 session、用完馬上歸還：Supabase 的 Transaction pooler 連線數有限，不能整條串流都佔住

推播的內容只有數量與最新時間（{total, pending, latest}），通知本身仍由前端呼叫 GET /notifications 讀取。
"""

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.models import Notification as NotificationRow
from app.repo import MemoryStore

POLL_SECONDS = 2.0
HEARTBEAT_SECONDS = 15.0
MAX_SECONDS = 55.0
RETRY_MS = 3000
"""告訴瀏覽器斷線後隔多久重連（前端自己的重連邏輯也會參考同樣的節奏）"""

SessionFactory = Callable[[], AbstractContextManager[Session]]


@dataclass(frozen=True)
class NotificationState:
    total: int
    pending: int
    latest: str
    """最新一則通知的建立時間；沒有通知時為空字串"""


def db_state(member_id: uuid.UUID, open_session: SessionFactory) -> NotificationState:
    """GitHub 登入的成員：一個查詢算出通知數、待處理數與最新時間"""
    with open_session() as db:
        total, pending, latest = db.execute(
            select(
                func.count(),
                func.count().filter(NotificationRow.status == "pending"),
                func.max(NotificationRow.created_at),
            ).where(NotificationRow.recipient_member_id == member_id)
        ).one()
    return NotificationState(total=total, pending=pending, latest=latest.isoformat() if latest else "")


def memory_state(store: MemoryStore, member_id: str) -> NotificationState:
    """開發用的示範成員（X-Demo-User）：讀記憶體版的通知"""
    mine = [n for n in store.notifications if n.to_id == member_id]
    return NotificationState(
        total=len(mine),
        pending=sum(n.status == "pending" for n in mine),
        latest=max((n.created_at for n in mine), default=""),
    )


def format_event(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def event_stream(
    read_state: Callable[[], NotificationState],
    is_disconnected: Callable[[], Awaitable[bool]],
    *,
    poll: float | None = None,
    heartbeat: float | None = None,
    max_seconds: float | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> AsyncIterator[str]:
    """產生 SSE 文字。參數沒給時用模組常數（測試可以 monkeypatch 常數或直接傳入）"""
    poll = POLL_SECONDS if poll is None else poll
    heartbeat = HEARTBEAT_SECONDS if heartbeat is None else heartbeat
    max_seconds = MAX_SECONDS if max_seconds is None else max_seconds

    yield f"retry: {RETRY_MS}\n\n"
    started = last_sent = clock()
    last: NotificationState | None = None
    while clock() - started < max_seconds:
        if await is_disconnected():
            return
        # 查詢資料庫是同步的：放到執行緒，不要卡住其他請求
        state = await run_in_threadpool(read_state)
        if state != last:
            last = state
            last_sent = clock()
            yield format_event("notifications", asdict(state))
        elif clock() - last_sent >= heartbeat:
            last_sent = clock()
            yield ": ping\n\n"
        await sleep(poll)
