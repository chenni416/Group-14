"""GitHub webhook（POST /api/github/webhook、app/services/github_webhook.py）：簽章驗證、事件紀錄、背景同步。

GitHub API 以 tests/db/test_github_sync.py 的假資料取代，不會連到 GitHub。
TestClient 會在回應後同步執行背景工作，所以送出後就可以直接檢查結果。
"""

import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError
from app.integrations.github import client as gh
from app.integrations.github.webhook import sign
from app.main import app
from app.models import GithubWebhookEvent, Project
from app.models import Task as TaskRow
from app.services import auto_check, github_webhook
from tests.auth_helpers import use_fake_supabase
from tests.db.test_github_sync import REPO_ID, T0, FakeGitHub, _branch, _commit, _linked_project, _pr, _task

client = TestClient(app)

SECRET = "whsec-test"
URL = "/api/github/webhook"


@pytest.fixture(autouse=True)
def webhook_secret(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    use_fake_supabase(monkeypatch)
    github = FakeGitHub()
    for name in ("installation_token", "list_branches", "branch_commits", "list_pull_requests", "pull_request_detail"):
        monkeypatch.setattr(gh, name, getattr(github, name))
    return github


@pytest.fixture(autouse=True)
def rechecks(monkeypatch: pytest.MonkeyPatch) -> list[tuple[uuid.UUID, list[str]]]:
    """記錄要求重新判定驗收條件的任務（判定本身的行為見 tests/db/test_github_sync.py）"""
    calls: list[tuple[uuid.UUID, list[str]]] = []
    monkeypatch.setattr(auto_check, "run", lambda project_id, codes: calls.append((project_id, codes)) or [])
    return calls


@pytest.fixture(autouse=True)
def same_session(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """背景處理會自己開 session；改用測試的 session，才看得到同一個交易裡的資料，也不會連到其他資料庫"""

    @contextmanager
    def session() -> Iterator[Session]:
        yield db

    monkeypatch.setattr(github_webhook, "get_sessionmaker", lambda: session)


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


INSTALLATION_ID = 777  # 和 _linked_project 建立的安裝相同
PR_PAYLOAD = {
    "action": "opened",
    "installation": {"id": INSTALLATION_ID},
    "repository": {"id": REPO_ID, "full_name": "octocat/Taskline"},
}


def test_records_a_handled_event(db: Session) -> None:
    res = _send("pull_request", PR_PAYLOAD, delivery="d-1")
    assert res.status_code == 202
    assert res.json() == {"status": "received"}
    row = db.get(GithubWebhookEvent, "d-1")
    assert row is not None
    assert (row.event, row.action, row.installation_id, row.repo_id) == ("pull_request", "opened", 777, REPO_ID)
    assert row.payload == PR_PAYLOAD
    # 沒有專案連結這個 repo：背景處理後標記為 ignored
    assert (row.status, row.error) == ("ignored", "沒有專案連結這個 repo")
    assert row.processed_at is not None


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


# ---------- 背景同步 ----------


def _event(db: Session, delivery: str) -> GithubWebhookEvent:
    db.expire_all()
    row = db.get(GithubWebhookEvent, delivery)
    assert row is not None
    return row


def _state(db: Session, code: str) -> str:
    db.expire_all()
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    assert row is not None
    return row.state


def test_push_moves_the_task_to_in_progress(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, _pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader)
    fake.branches[_branch(code)] = [_commit("c1", T0)]
    res = _send("push", {**PR_PAYLOAD, "action": None, "ref": f"refs/heads/{_branch(code)}"}, delivery="d-push")
    assert res.json() == {"status": "received"}
    assert _state(db, code) == "IN_PROGRESS"
    event = _event(db, "d-push")
    assert (event.status, event.error) == ("processed", None)
    assert event.processed_at is not None


def test_opened_pull_request_sends_the_task_to_review(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, _pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader, state="IN_PROGRESS")
    fake.branches[_branch(code)] = [_commit("c1", T0)]
    fake.prs = [_pr(1, _branch(code))]
    _send("pull_request", PR_PAYLOAD, delivery="d-pr")
    assert _state(db, code) == "IN_REVIEW"
    assert _event(db, "d-pr").status == "processed"


def test_project_with_git_integration_off_is_not_synced(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader)
    fake.branches[_branch(code)] = [_commit("c1", T0)]
    project = db.get(Project, pid)
    assert project is not None
    project.git_integration = False
    db.commit()
    _send("push", PR_PAYLOAD, delivery="d-off")
    assert _state(db, code) == "TODO"
    assert _event(db, "d-off").status == "ignored"


def test_other_installation_with_the_same_repo_id_is_ignored(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, _pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader)
    fake.branches[_branch(code)] = [_commit("c1", T0)]
    _send("push", {**PR_PAYLOAD, "installation": {"id": 999}}, delivery="d-other")
    assert _state(db, code) == "TODO"
    assert _event(db, "d-other").status == "ignored"


def test_sync_failure_marks_the_event_failed(db: Session, fake: FakeGitHub, monkeypatch: pytest.MonkeyPatch) -> None:
    lh, _mh, _pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader)

    def down(*_: object) -> list[gh.Branch]:
        raise ApiError("無法連線到 GitHub", status=502, code="GITHUB_UNAVAILABLE")

    monkeypatch.setattr(gh, "list_branches", down)
    res = _send("push", PR_PAYLOAD, delivery="d-fail")
    assert res.status_code == 202  # GitHub 只看到已收到；失敗原因記在事件上
    event = _event(db, "d-fail")
    assert event.status == "failed"
    assert event.error is not None and "無法連線到 GitHub" in event.error
    assert _state(db, code) == "TODO"


def test_event_that_is_not_received_is_not_processed_again(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, _pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader)
    _send("push", PR_PAYLOAD, delivery="d-once")
    assert _event(db, "d-once").status == "processed"
    fake.branches[_branch(code)] = [_commit("c1", T0)]
    assert github_webhook.process("d-once") == {}
    assert _state(db, code) == "TODO"


# ---------- 新 commit 後重新判定驗收條件 ----------


def test_new_commit_on_a_pull_request_rechecks_the_task(
    db: Session, fake: FakeGitHub, rechecks: list[tuple[uuid.UUID, list[str]]]
) -> None:
    lh, _mh, pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader, state="IN_PROGRESS")
    fake.branches[_branch(code)] = [_commit("c1", T0)]
    fake.prs = [_pr(1, _branch(code))]
    _send("pull_request", PR_PAYLOAD, delivery="d-open")
    assert rechecks == []  # 第一次看到這個 PR，不算新 commit

    fake.branches[_branch(code)] = [_commit("c1", T0), _commit("c2", T0 + timedelta(hours=1))]
    fake.prs = [_pr(1, _branch(code), head_sha="h2", updated_at=T0 + timedelta(hours=1))]
    _send("push", PR_PAYLOAD, delivery="d-push2")
    assert rechecks == [(pid, [code])]
    assert _event(db, "d-push2").status == "processed"


def test_failed_sync_does_not_recheck(
    db: Session, fake: FakeGitHub, rechecks: list[tuple[uuid.UUID, list[str]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    _linked_project(db)

    def down(*_: object) -> list[gh.Branch]:
        raise ApiError("無法連線到 GitHub", status=502, code="GITHUB_UNAVAILABLE")

    monkeypatch.setattr(gh, "list_branches", down)
    _send("push", PR_PAYLOAD, delivery="d-down")
    assert rechecks == []
