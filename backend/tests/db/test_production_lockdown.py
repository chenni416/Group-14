"""GitHub 登入的成員：不會看到示範用的假資料；正式環境不提供範例會議紀錄；建立 Sprint 的預設 Capacity。"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from tests.auth_helpers import use_fake_supabase
from tests.db.test_journey import Team

client = TestClient(app)


@pytest.fixture(autouse=True)
def fake_supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def test_real_member_does_not_get_fake_search_hits(db: Session) -> None:
    team = Team()
    # 示範身分搜尋 webhook 會得到固定的示意片段；GitHub 登入的成員沒有 RAG，不能拿假片段冒充專案文件
    assert client.get("/api/docs/search?q=webhook", headers=team.lead).json() == []
    assert client.get("/api/docs/search?q=測試", headers=team.bot).json() == []


def test_sample_minutes_depend_on_the_environment(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    team = Team()
    dev = client.get("/api/planning/minutes/sample", headers=team.lead)
    assert dev.status_code == 200
    assert dev.json().strip()

    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    prod = client.get("/api/planning/minutes/sample", headers=team.lead)
    assert prod.status_code == 404
    assert prod.json()["code"] == "NOT_FOUND"


def test_demo_header_does_not_work_for_a_real_deployment(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    team = Team()  # 真實登入仍然可用
    assert client.get("/api/tasks", headers=team.lead).status_code == 200
    assert client.get("/api/tasks", headers={"X-Demo-User": "m1"}).status_code == 401


def test_new_sprint_defaults_to_the_previous_capacity(db: Session) -> None:
    team = Team()
    first = client.get("/api/sprints/defaults", headers=team.lead).json()
    assert first["capacity"] == {team.lead_id: 0, team.hubot_id: 0}  # 第一個 Sprint：用成員的預設值

    res = client.post(
        "/api/sprints",
        headers=team.lead,
        json={
            "name": "Sprint 1",
            "startDate": "2026-12-01",
            "endDate": "2026-12-14",
            "goal": "目標",
            "capacity": {team.lead_id: 12, team.hubot_id: 7},
            "minutes": "",
            "docs": [],
        },
    )
    assert res.status_code == 200, res.json()
    second = client.get("/api/sprints/defaults", headers=team.lead).json()
    assert second["capacity"] == {team.lead_id: 12, team.hubot_id: 7}  # 沿用上一個 Sprint，不用重填
    assert (second["id"], second["startDate"]) == (2, "2026-12-15")
