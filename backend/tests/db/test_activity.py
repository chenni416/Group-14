"""最新動態（GET /api/activity）：從任務、驗收紀錄、GitHub PR 整理出來，依時間由新到舊。"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import AcceptanceRecord as RecordRow
from app.models import GithubPullRequest as PullRequestRow
from app.models import Member as MemberRow
from app.models import Task as TaskRow
from tests.auth_helpers import bearer, make_token, use_fake_supabase

client = TestClient(app)
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def setup(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def new_project(name: str = "動態", prefix: str = "ac") -> tuple[dict[str, str], str]:
    """建立專案、Sprint 1 與兩張任務 S-101、S-102，回傳（標頭, 自己的成員 id）"""
    h = bearer(make_token())
    pid = client.post("/api/projects", headers=h, json={"name": name, "prefix": prefix}).json()["id"]
    h = {**h, "X-Project-Id": pid}
    me = client.get("/api/me", headers=h).json()["id"]
    client.post(
        "/api/sprints",
        headers=h,
        json={
            "name": "Sprint 1",
            "startDate": "2026-12-01",
            "endDate": "2026-12-14",
            "goal": "測試",
            "capacity": {me: 20},
            "minutes": "測試。",
            "docs": [],
        },
    )
    for title in ("建立資料表", "設備清單頁"):
        res = client.post(
            "/api/tasks",
            headers=h,
            json={
                "title": title,
                "domain": "BE",
                "storyPoints": 3,
                "storyPointsReason": "測試",
                "assigneeId": me,
                "acceptanceCriteria": ["條件一"],
                "policy": {"mode": "pool", "targets": [], "rule": "any"},
                "source": "測試",
            },
        )
        assert res.status_code == 200, res.json()
    return h, me


def task(db: Session, code: str) -> TaskRow:
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    assert row is not None
    return row


def add_pr(db: Session, t: TaskRow, author_github_id: int | None, author_login: str, opened_at: datetime) -> None:
    db.add(
        PullRequestRow(
            project_id=t.project_id,
            github_id=uuid.uuid4().int % 10**12,
            repo_id=1,
            number=7,
            title="登入 API",
            url="https://github.com/example/repo/pull/7",
            author_login=author_login,
            author_github_id=author_github_id,
            head_branch="feat/login",
            base_branch="main",
            head_sha="abc123",
            state="open",
            task_code=t.code,
            task_id=t.id,
            opened_at=opened_at,
            github_updated_at=opened_at,
        )
    )


def test_empty_project_has_no_activity(db: Session) -> None:
    h, _ = new_project()
    res = client.get("/api/activity", headers=h)
    assert res.status_code == 200
    assert res.json() == []


def test_activity_is_collected_from_existing_data_newest_first(db: Session) -> None:
    h, me = new_project()
    s101, s102 = task(db, "S-101"), task(db, "S-102")
    s101.completed_at = NOW - timedelta(hours=3)
    s102.reviewer_member_id = uuid.UUID(me)
    s102.claimed_at = NOW - timedelta(hours=2)
    db.add(
        RecordRow(
            task_id=s102.id, decision="approved", reviewer_member_id=uuid.UUID(me), created_at=NOW - timedelta(hours=1)
        )
    )
    me_row = db.get(MemberRow, uuid.UUID(me))
    add_pr(db, s101, me_row.github_id, me_row.github_login, NOW - timedelta(minutes=10))
    db.flush()

    items = client.get("/api/activity", headers=h).json()
    assert [(a["type"], a["taskId"], a["text"]) for a in items] == [
        ("pr", "S-101", "發了 PR #7「登入 API」"),
        ("review", "S-102", "通過了 S-102「設備清單頁」的審查"),
        ("review", "S-102", "認領了 S-102「設備清單頁」的審查"),
        ("done", "S-101", "完成了 S-101「建立資料表」"),
    ]
    assert {a["memberId"] for a in items} == {me}  # PR 作者用 GitHub 帳號對回專案成員


def test_pr_author_outside_project_shows_github_login(db: Session) -> None:
    h, _ = new_project()
    add_pr(db, task(db, "S-101"), None, "outside-dev", NOW)
    db.flush()
    [item] = client.get("/api/activity", headers=h).json()
    assert (item["memberId"], item["actorName"]) == (None, "outside-dev")


def test_activity_is_scoped_to_current_project(db: Session) -> None:
    a, _ = new_project("專案 A", "A")
    b, _ = new_project("專案 B", "B")
    task_a = db.scalars(select(TaskRow).where(TaskRow.code == "S-101")).first()
    assert task_a is not None
    task_a.completed_at = NOW
    db.flush()
    total = len(client.get("/api/activity", headers=a).json()) + len(client.get("/api/activity", headers=b).json())
    assert total == 1  # 只會出現在其中一個專案


def test_activity_requires_login(db: Session) -> None:
    assert client.get("/api/activity").status_code == 401
