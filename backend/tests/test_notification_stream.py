"""S-242：通知即時推播（SSE）的串流邏輯與端點（示範成員，不需要資料庫）"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.repo import MemoryStore
from app.schemas.collab import Notification
from app.services import notification_stream
from app.services.notification_stream import NotificationState, event_stream

A = NotificationState(total=1, pending=1, latest="2026-12-01T10:00:00")
B = NotificationState(total=2, pending=2, latest="2026-12-01T10:05:00")
C = NotificationState(total=2, pending=1, latest="2026-12-01T10:05:00")


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def run(
    states: list[NotificationState],
    *,
    poll: float = 1,
    heartbeat: float = 100,
    max_seconds: float = 100,
    disconnect_after: int | None = None,
) -> list[str]:
    """依序回傳 states（用完就停在最後一個），收集串流送出的文字"""
    clock = FakeClock()
    reads = iter(states)
    last = states[-1]
    checks = 0

    def read() -> NotificationState:
        return next(reads, last)

    async def disconnected() -> bool:
        nonlocal checks
        checks += 1
        return disconnect_after is not None and checks > disconnect_after

    async def collect() -> list[str]:
        stream = event_stream(
            read, disconnected, poll=poll, heartbeat=heartbeat, max_seconds=max_seconds, sleep=clock.sleep, clock=clock
        )
        return [chunk async for chunk in stream]

    return asyncio.run(collect())


def events(chunks: list[str]) -> list[str]:
    return [c for c in chunks if c.startswith("event:")]


def test_first_event_is_sent_immediately_with_retry_hint() -> None:
    chunks = run([A], max_seconds=1)
    assert chunks[0] == "retry: 3000\n\n"
    assert chunks[1] == 'event: notifications\ndata: {"total": 1, "pending": 1, "latest": "2026-12-01T10:00:00"}\n\n'


def test_new_notification_and_status_change_are_pushed_once() -> None:
    # A → A（沒變，不推）→ B（新通知）→ C（被處理，待處理數減少）
    chunks = run([A, A, B, C], max_seconds=6)
    assert len(events(chunks)) == 3
    assert '"total": 2, "pending": 2' in events(chunks)[1]
    assert '"total": 2, "pending": 1' in events(chunks)[2]


def test_heartbeat_only_when_nothing_changes() -> None:
    chunks = run([A], poll=1, heartbeat=5, max_seconds=13)
    assert len(events(chunks)) == 1
    assert chunks.count(": ping\n\n") == 2


def test_stops_when_client_disconnects() -> None:
    chunks = run([A, B, C], disconnect_after=1)
    assert len(events(chunks)) == 1


def test_memory_state_counts_only_my_notifications() -> None:
    def note(id: str, to_id: str, created_at: str, status: str) -> Notification:
        return Notification.model_validate(
            {"id": id, "toId": to_id, "fromId": "m1", "type": "info", "taskId": "S-1", "text": id}
            | {"createdAt": created_at, "status": status}
        )

    store = MemoryStore()
    store.notifications = [
        note("1", "m2", "t1", "pending"),
        note("2", "m2", "t3", "done"),
        note("3", "m3", "t9", "pending"),
    ]
    assert notification_stream.memory_state(store, "m2") == NotificationState(total=2, pending=1, latest="t3")
    assert notification_stream.memory_state(store, "m9") == NotificationState(total=0, pending=0, latest="")


def test_stream_endpoint_for_demo_member(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(notification_stream, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(notification_stream, "MAX_SECONDS", 0.05)
    res = TestClient(app).get("/api/notifications/stream", headers={"X-Demo-User": "m1"})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    assert res.headers["cache-control"] == "no-cache"
    assert "event: notifications" in res.text


def test_stream_requires_login() -> None:
    res = TestClient(app).get("/api/notifications/stream")
    assert res.status_code == 401
