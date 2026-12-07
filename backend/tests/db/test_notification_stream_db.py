"""S-242：通知即時推播讀取資料庫的通知狀態（GitHub 登入的成員）"""

import uuid
from collections.abc import Iterator
from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_session_factory
from app.core.config import get_settings
from app.main import app
from app.services import invitations, notification_stream
from tests.auth_helpers import bearer, make_token, use_fake_supabase

client = TestClient(app)
HUBOT = {"sub": "5f0c6a8e-1d2b-4c3a-9e8f-000000000999", "github_id": 2002, "login": "hubot"}


@pytest.fixture(autouse=True)
def fake_github(monkeypatch: pytest.MonkeyPatch, db: Session) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    monkeypatch.setattr(invitations, "lookup_github_user", lambda login: 2002 if login == "hubot" else None)
    # 串流每次檢查會開新的 session；測試改用包在交易裡的 session，才看得到測試寫入的資料
    app.dependency_overrides[get_session_factory] = lambda: lambda: nullcontext(db)
    yield
    app.dependency_overrides.pop(get_session_factory, None)
    get_settings.cache_clear()


def setup_invite() -> tuple[str, str, uuid.UUID]:
    lead = make_token()
    created = client.post("/api/projects", headers=bearer(lead), json={"name": "Taskline", "prefix": "TL"})
    assert created.status_code == 200, created.json()
    hubot = make_token(**HUBOT)
    hubot_id = uuid.UUID(client.get("/api/me", headers=bearer(hubot)).json()["id"])
    return lead, hubot, hubot_id


def test_state_changes_when_a_notification_arrives_and_is_handled(db: Session) -> None:
    lead, hubot, hubot_id = setup_invite()

    def state() -> notification_stream.NotificationState:
        return notification_stream.db_state(hubot_id, lambda: nullcontext(db))

    assert state() == notification_stream.NotificationState(total=0, pending=0, latest="")

    inv = client.post("/api/invitations", headers=bearer(lead), json={"githubLogin": "hubot"}).json()
    arrived = state()
    assert (arrived.total, arrived.pending) == (1, 1)
    assert arrived.latest

    client.post(f"/api/invitations/{inv['id']}/accept", headers=bearer(hubot))
    handled = state()
    assert (handled.total, handled.pending) == (1, 0)


def test_stream_endpoint_reads_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(notification_stream, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(notification_stream, "MAX_SECONDS", 0.05)
    lead, hubot, _ = setup_invite()
    client.post("/api/invitations", headers=bearer(lead), json={"githubLogin": "hubot"})

    res = client.get("/api/notifications/stream", headers=bearer(hubot))
    assert res.status_code == 200
    assert '"total": 1, "pending": 1' in res.text
    # 串流結束後，同一個 client 的其他請求仍正常（登入驗證用的 session 有正確歸還）
    assert client.get("/api/notifications", headers=bearer(hubot)).status_code == 200
