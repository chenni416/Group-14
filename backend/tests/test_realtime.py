"""S-242：即時更新（SSE）的串流邏輯與端點（示範成員，不需要資料庫）"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.repo import MemoryStore
from app.repo.seed import build_seed
from app.schemas.collab import Notification
from app.services import realtime
from app.services.realtime import NotificationState, ProjectState, Snapshot, event_stream

N1 = NotificationState(total=1, pending=1, latest="2026-12-01T10:00:00")
N2 = NotificationState(total=2, pending=2, latest="2026-12-01T10:05:00")
P1 = ProjectState(version="v1")
P2 = ProjectState(version="v2")


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def run(
    states: list[Snapshot],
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

    def read() -> Snapshot:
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


def events(chunks: list[str], name: str) -> list[str]:
    return [c for c in chunks if c.startswith(f"event: {name}\n")]


def test_first_snapshot_is_sent_immediately_with_retry_hint() -> None:
    chunks = run([Snapshot(N1, P1)], max_seconds=1)
    assert chunks[0] == "retry: 3000\n\n"
    assert chunks[1] == 'event: notifications\ndata: {"total": 1, "pending": 1, "latest": "2026-12-01T10:00:00"}\n\n'
    assert chunks[2] == 'event: project\ndata: {"version": "v1"}\n\n'


def test_only_the_part_that_changed_is_pushed() -> None:
    # 只有專案變（看板）→ 只推 project；只有通知變 → 只推 notifications
    chunks = run([Snapshot(N1, P1), Snapshot(N1, P2), Snapshot(N2, P2), Snapshot(N2, P2)], max_seconds=4)
    assert len(events(chunks, "notifications")) == 2
    assert len(events(chunks, "project")) == 2
    assert '"version": "v2"' in events(chunks, "project")[1]


def test_no_project_only_notifications() -> None:
    chunks = run([Snapshot(N1, None)], max_seconds=1)
    assert len(events(chunks, "notifications")) == 1
    assert events(chunks, "project") == []


def test_heartbeat_only_when_nothing_changes() -> None:
    chunks = run([Snapshot(N1, P1)], poll=1, heartbeat=5, max_seconds=13)
    assert chunks.count(": ping\n\n") == 2


def test_stops_when_client_disconnects() -> None:
    chunks = run([Snapshot(N1, P1), Snapshot(N2, P2)], disconnect_after=1)
    assert len(events(chunks, "notifications")) == 1


def test_memory_snapshot_counts_my_notifications_and_tracks_task_changes() -> None:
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
    before = realtime.memory_snapshot(store, "m2")
    assert before.notifications == NotificationState(total=2, pending=1, latest="t3")
    assert realtime.memory_snapshot(store, "m9").notifications == NotificationState(total=0, pending=0, latest="")
    assert realtime.memory_snapshot(store, "m2").project == before.project  # 沒變就相同


def test_memory_snapshot_project_changes_when_a_task_moves() -> None:
    store = build_seed()
    before = realtime.memory_snapshot(store, "m1").project
    task = next(iter(store.tasks.values()))
    task.state = "DONE" if task.state != "DONE" else "TODO"
    after = realtime.memory_snapshot(store, "m1").project
    assert after != before
    del store.tasks[task.id]
    assert realtime.memory_snapshot(store, "m1").project not in (before, after)


def test_stream_endpoint_for_demo_member(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(realtime, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(realtime, "MAX_SECONDS", 0.05)
    res = TestClient(app).get("/api/realtime", headers={"X-Demo-User": "m1"})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    assert res.headers["cache-control"] == "no-cache"
    assert "event: notifications" in res.text
    assert "event: project" in res.text


def test_stream_requires_login() -> None:
    assert TestClient(app).get("/api/realtime").status_code == 401
