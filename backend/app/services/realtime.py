"""即時更新（S-242）：Server-Sent Events 串流，通知鈴、看板與任務狀態不用重新整理就更新。

推送兩種事件，內容都只有「摘要」（數量與最後修改時間），前端收到後再用原本的 API 重新讀取：
- `notifications`：我的通知（帳號層級）新增或狀態改變
- `project`：目前專案的任務、Sprint、延續事項新增、修改或刪除（看板、Sprint 規劃、確認與認領都靠它更新）

運作方式：
- 連上（包含斷線後重新連上）時馬上送出目前的摘要，前端據此補上斷線期間錯過的變動
- 之後每 POLL_SECONDS 秒檢查一次，摘要有變才推送；沒有變化時每 HEARTBEAT_SECONDS 秒送一行註解（心跳），
  避免代理伺服器把閒置的連線切斷
- 每條連線最多 MAX_SECONDS 秒就結束，前端會自動重新連線；重新部署或存檔重啟時不會被長連線卡住
- 每次檢查都開新的資料庫 session、用完馬上歸還：Supabase 的 Transaction pooler 連線數有限，不能整條串流都佔住
- 用輪詢資料庫而不是在程式內廣播：不論誰（另一個請求、GitHub webhook 的背景工作）改了資料表都看得到
"""

import asyncio
import hashlib
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.models import BacklogItem as BacklogRow
from app.models import Notification as NotificationRow
from app.models import Sprint as SprintRow
from app.models import Task as TaskRow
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


@dataclass(frozen=True)
class ProjectState:
    version: str
    """任務、Sprint、延續事項的數量與最後修改時間組成的摘要；任何一項新增、修改或刪除都會改變"""


@dataclass(frozen=True)
class Snapshot:
    notifications: NotificationState
    project: ProjectState | None
    """沒有專案（還沒加入任何專案）時為 None"""


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value else ""


def _project_state(db: Session, project_id: uuid.UUID) -> ProjectState:
    """一個查詢算出三張表的數量與最後修改時間（刪除會讓數量改變，修改會讓時間改變）"""

    def summary(model: type[TaskRow] | type[SprintRow] | type[BacklogRow]) -> tuple:
        where = model.project_id == project_id
        return (
            select(func.count()).select_from(model).where(where).scalar_subquery(),
            select(func.max(model.updated_at)).where(where).scalar_subquery(),
        )

    row = db.execute(select(*summary(TaskRow), *summary(SprintRow), *summary(BacklogRow))).one()
    parts = [str(v) if not isinstance(v, datetime) else _iso(v) for v in row]
    return ProjectState(version="|".join(parts))


def db_snapshot(member_id: uuid.UUID, project_id: uuid.UUID | None, open_session: SessionFactory) -> Snapshot:
    """GitHub 登入的成員：讀通知與目前專案的摘要（同一個 session，用完就歸還）"""
    with open_session() as db:
        total, pending, latest = db.execute(
            select(
                func.count(),
                func.count().filter(NotificationRow.status == "pending"),
                func.max(NotificationRow.created_at),
            ).where(NotificationRow.recipient_member_id == member_id)
        ).one()
        project = _project_state(db, project_id) if project_id else None
    return Snapshot(NotificationState(total=total, pending=pending, latest=_iso(latest)), project)


def memory_snapshot(store: MemoryStore, member_id: str) -> Snapshot:
    """開發用的示範成員（X-Demo-User）：讀記憶體版的資料（只在本機開發用，資料量小）"""
    mine = [n for n in store.notifications if n.to_id == member_id]
    notes = NotificationState(
        total=len(mine),
        pending=sum(n.status == "pending" for n in mine),
        latest=max((n.created_at for n in mine), default=""),
    )
    data = {
        "tasks": [t.model_dump(mode="json") for t in store.tasks.values()],
        "sprints": [s.model_dump(mode="json") for s in store.sprints.values()],
        "backlog": [b.model_dump(mode="json") for b in store.backlog],
    }
    digest = hashlib.sha1(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return Snapshot(notes, ProjectState(version=digest))


def format_event(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def event_stream(
    read: Callable[[], Snapshot],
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
    last: Snapshot | None = None
    while clock() - started < max_seconds:
        if await is_disconnected():
            return
        # 查詢資料庫是同步的：放到執行緒，不要卡住其他請求
        snap = await run_in_threadpool(read)
        sent = False
        if last is None or snap.notifications != last.notifications:
            yield format_event("notifications", asdict(snap.notifications))
            sent = True
        if snap.project is not None and (last is None or snap.project != last.project):
            yield format_event("project", asdict(snap.project))
            sent = True
        last = snap
        if sent:
            last_sent = clock()
        elif clock() - last_sent >= heartbeat:
            last_sent = clock()
            yield ": ping\n\n"
        await sleep(poll)
