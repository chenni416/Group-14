"""接收 GitHub webhook：簽章驗證與事件紀錄（POST /api/github/webhook、app/services/github_webhook.py）"""

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.integrations.github.webhook import sign
from app.main import app
from app.models import GithubWebhookEvent

client = TestClient(app)

SECRET = "whsec-test"
URL = "/api/github/webhook"


@pytest.fixture(autouse=True)
def webhook_secret(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _send(event: str, payload: dict[str, Any], *, delivery: str | None = None, secret: str = SECRET) -> Any:
    body = json.dumps(payload).encode()
    return client.post(
        URL,
        content=body,
        headers={
            "X-GitHub-Event": event,
            "X-GitHub-Delivery": delivery or str(uuid.uuid4()),
            "X-Hub-Signature-256": sign(secret, body),
            "Content-Type": "application/json",
        },
    )


PR_PAYLOAD = {"action": "opened", "installation": {"id": 77}, "repository": {"id": 11, "full_name": "octocat/Taskline"}}


def test_records_a_handled_event(db: Session) -> None:
    res = _send("pull_request", PR_PAYLOAD, delivery="d-1")
    assert res.status_code == 202
    assert res.json() == {"status": "received"}
    row = db.get(GithubWebhookEvent, "d-1")
    assert row is not None
    assert (row.event, row.action, row.installation_id, row.repo_id, row.status) == (
        "pull_request",
        "opened",
        77,
        11,
        "received",
    )
    assert row.payload == PR_PAYLOAD


def test_unhandled_event_is_recorded_as_ignored(db: Session) -> None:
    # 在 GitHub 設定 webhook 時會先送一個 ping
    res = _send("ping", {"zen": "Keep it logically awesome.", "hook_id": 1}, delivery="d-ping")
    assert res.json() == {"status": "ignored"}
    row = db.get(GithubWebhookEvent, "d-ping")
    assert row is not None and row.status == "ignored" and row.installation_id is None


def test_redelivery_is_not_recorded_twice(db: Session) -> None:
    assert _send("pull_request", PR_PAYLOAD, delivery="d-2").json() == {"status": "received"}
    res = _send("pull_request", PR_PAYLOAD, delivery="d-2")
    assert res.status_code == 202
    assert res.json() == {"status": "duplicate"}


def test_wrong_signature_is_rejected(db: Session) -> None:
    res = _send("pull_request", PR_PAYLOAD, delivery="d-bad", secret="wrong")
    assert res.status_code == 401
    assert res.json()["code"] == "INVALID_SIGNATURE"
    assert db.get(GithubWebhookEvent, "d-bad") is None


def test_missing_signature_is_rejected(db: Session) -> None:
    res = client.post(URL, content=b"{}", headers={"X-GitHub-Event": "push", "X-GitHub-Delivery": "d-none"})
    assert res.status_code == 401


def test_webhook_is_disabled_without_a_secret(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "")
    get_settings.cache_clear()
    res = _send("pull_request", PR_PAYLOAD, secret="")
    assert res.status_code == 503
    assert res.json()["code"] == "WEBHOOK_NOT_CONFIGURED"


def test_payload_must_be_a_json_object(db: Session) -> None:
    body = b"[1, 2]"
    res = client.post(
        URL,
        content=body,
        headers={"X-GitHub-Event": "push", "X-GitHub-Delivery": "d-arr", "X-Hub-Signature-256": sign(SECRET, body)},
    )
    assert res.status_code == 400
    assert res.json()["code"] == "INVALID_PAYLOAD"
