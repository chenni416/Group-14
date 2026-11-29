"""執行計畫改存資料庫：儲存、勾選、確認都寫進 execution_plans，重新載入還在。

規則本身（各種錯誤情況）由 tests/test_execution_flow.py 用記憶體假資料驗證；這裡只驗證和資料表的接線。
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import ExecutionPlan as PlanRow
from tests.auth_helpers import use_fake_supabase
from tests.db.test_journey import Team, post

client = TestClient(app)

PLAN = {
    "checklist": [
        {"id": "c1", "text": "寫登入 API", "done": False, "acIndex": 0, "dueAt": "2026-12-05"},
        {"id": "c2", "text": "補測試", "done": False, "acIndex": None, "dueAt": None},
    ],
    "checkpoints": [{"id": "k1", "title": "API 完成", "dueAt": "2026-12-08", "reachedAt": None}],
    "depChecks": [{"id": "d1", "text": "資料表已建立", "met": True, "source": "S-100"}],
}


@pytest.fixture(autouse=True)
def fake_supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def accepted_task(team: Team) -> str:
    """成員已接受的任務（ASSIGNED），可以建立執行計畫"""
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    task = team.task("登入 API", team.hubot_id, 3)
    post(team.lead, "/api/tasks/drafts/approve")
    assert post(team.bot, f"/api/tasks/{task}/accept").json()["state"] == "ASSIGNED"
    return task


def test_plan_is_saved_toggled_and_confirmed_in_the_database(db: Session) -> None:
    team = Team()
    task = accepted_task(team)
    url = f"/api/tasks/{task}/execution-plan"

    assert client.get(url, headers=team.bot).json() is None  # 還沒有計畫
    saved = client.put(url, headers=team.bot, json=PLAN)
    assert saved.status_code == 200, saved.json()
    assert client.put(url, headers=team.lead, json=PLAN).status_code == 403  # Leader 不是負責人

    assert post(team.bot, f"{url}/items/c1/toggle").json()["checklist"][0]["done"] is True
    assert post(team.bot, f"{url}/checkpoints/k1/toggle").json()["checkpoints"][0]["reachedAt"] is not None
    confirmed = post(team.bot, f"{url}/confirm")
    assert confirmed.status_code == 200, confirmed.json()

    # 新的請求：從資料表重新載入
    loaded = client.get(url, headers=team.lead).json()  # 任何成員都可以讀
    assert (loaded["origin"], loaded["edited"]) == ("human", False)
    assert [(c["id"], c["done"]) for c in loaded["checklist"]] == [("c1", True), ("c2", False)]
    assert loaded["checkpoints"][0]["reachedAt"] is not None
    assert loaded["confirmedAt"] is not None
    assert [p["taskId"] for p in client.get("/api/execution-plans", headers=team.lead).json()] == [task]

    db.expire_all()
    row = db.scalars(select(PlanRow)).one()
    assert row.confirmed_at is not None
    assert [c["id"] for c in row.checklist] == ["c1", "c2"]
    assert row.checklist[0]["done"] is True
    assert row.dep_checks == [{"id": "d1", "text": "資料表已建立", "met": True, "source": "S-100"}]


def test_invalid_plan_writes_nothing(db: Session) -> None:
    team = Team()
    task = accepted_task(team)
    bad = {**PLAN, "checklist": [{**PLAN["checklist"][0], "text": " "}]}
    assert client.put(f"/api/tasks/{task}/execution-plan", headers=team.bot, json=bad).status_code == 422
    assert db.scalar(select(func.count()).select_from(PlanRow)) == 0


def test_plan_is_deleted_with_its_project(db: Session) -> None:
    team = Team()
    task = accepted_task(team)
    client.put(f"/api/tasks/{task}/execution-plan", headers=team.bot, json=PLAN)
    assert db.scalar(select(func.count()).select_from(PlanRow)) == 1
    # 改用刪除專案，驗證計畫跟著任務一起清掉
    deleted = client.request("DELETE", "/api/project", headers=team.lead, json={"confirmName": "Taskline"})
    assert deleted.status_code in (200, 204), deleted.json()
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(PlanRow)) == 0
