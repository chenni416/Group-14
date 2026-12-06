"""S-251：Sprint Goal 由 AI 產生後寫回資料庫；失敗時資料庫保持空白（GitHub 登入的成員走資料庫）"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm import get_llm
from app.ai.schemas import LlmSprintGoal
from app.core.config import get_settings
from app.core.errors import ApiError
from app.main import app
from app.models import Sprint as SprintRow
from tests.auth_helpers import bearer, make_token, use_fake_supabase

client = TestClient(app)


class GoalLlm:
    def generate_json(self, *, system: str, user: str, schema):
        assert schema is LlmSprintGoal
        return LlmSprintGoal(goal="讓成員能用 GitHub 登入並看到錯誤提示")

    def generate_text(self, *, system: str, user: str) -> str:
        raise AssertionError("不應呼叫 generate_text")


class FailingLlm:
    def generate_json(self, *, system: str, user: str, schema):
        raise ApiError("AI 服務回應逾時，請重試", status=504, code="AI_TIMEOUT")

    def generate_text(self, *, system: str, user: str) -> str:
        raise AssertionError("不應呼叫 generate_text")


@pytest.fixture(autouse=True)
def setup(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    app.dependency_overrides.pop(get_llm, None)
    get_settings.cache_clear()


def new_project_with_tasks(goal: str) -> dict[str, str]:
    """建立專案、Sprint 1（Sprint Goal 為 goal）與兩張任務，回傳標頭"""
    h = bearer(make_token())
    pid = client.post("/api/projects", headers=h, json={"name": "Taskline", "prefix": "tl"}).json()["id"]
    h = {**h, "X-Project-Id": pid}
    me = client.get("/api/me", headers=h).json()["id"]
    res = client.post(
        "/api/sprints",
        headers=h,
        json={
            "name": "Sprint 1",
            "startDate": "2026-12-01",
            "endDate": "2026-12-14",
            "goal": goal,
            "capacity": {me: 20},
            "minutes": "討論登入。",
            "docs": [],
        },
    )
    assert res.status_code == 200, res.json()
    for title in ["實作 GitHub 登入", "登入失敗的錯誤訊息"]:
        res = client.post(
            "/api/tasks",
            headers=h,
            json={
                "title": title,
                "domain": "BE",
                "storyPoints": 3,
                "storyPointsReason": "",
                "assigneeId": me,
                "acceptanceCriteria": ["可以登入"],
                "policy": {"mode": "pool", "targets": [], "rule": "any"},
                "source": "要有登入功能",
            },
        )
        assert res.status_code == 200, res.json()
    return h


def goal_in_db(db: Session) -> str:
    db.expire_all()
    return db.scalar(select(SprintRow.goal))


def test_generated_goal_is_saved(db: Session) -> None:
    h = new_project_with_tasks(goal="")
    app.dependency_overrides[get_llm] = lambda: GoalLlm()
    res = client.post("/api/sprints/1/goal/generate", headers=h)
    assert res.status_code == 200, res.json()
    assert res.json()["goal"] == "讓成員能用 GitHub 登入並看到錯誤提示"
    assert goal_in_db(db) == "讓成員能用 GitHub 登入並看到錯誤提示"
    assert client.get("/api/sprints", headers=h).json()[0]["goal"] == "讓成員能用 GitHub 登入並看到錯誤提示"


def test_failure_keeps_goal_blank_in_db(db: Session) -> None:
    h = new_project_with_tasks(goal="")
    app.dependency_overrides[get_llm] = lambda: FailingLlm()
    res = client.post("/api/sprints/1/goal/generate", headers=h)
    assert res.status_code == 504
    assert res.json()["code"] == "AI_TIMEOUT"
    assert goal_in_db(db) == ""


def test_existing_goal_is_not_overwritten_in_db(db: Session) -> None:
    h = new_project_with_tasks(goal="完成登入")
    app.dependency_overrides[get_llm] = lambda: GoalLlm()
    res = client.post("/api/sprints/1/goal/generate", headers=h)
    assert res.status_code == 409
    assert goal_in_db(db) == "完成登入"
