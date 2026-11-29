"""Sprint 回顧（services/retros.py）：資料寫進 retros、retro_entries、retro_actions，規則與權限。"""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import Retro as RetroRow
from app.models import RetroAction as ActionRow
from app.models import RetroEntry as EntryRow
from tests.auth_helpers import use_fake_supabase
from tests.db.test_journey import Team, post

client = TestClient(app)

ENTRY = {"well": "合作順暢", "hard": "估點不準", "improve": "會前先看需求"}


@pytest.fixture(autouse=True)
def fake_supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def started_team() -> Team:
    """Sprint 1 已啟動（進行中），可以建立回顧"""
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    task = team.task("登入 API", team.hubot_id, 3)
    post(team.lead, "/api/tasks/drafts/approve")
    post(team.bot, f"/api/tasks/{task}/accept")
    assert post(team.lead, "/api/sprints/1/start").status_code == 200
    return team


def count(db: Session, model) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def test_reading_does_not_create_a_retro(db: Session) -> None:
    team = started_team()
    res = client.get("/api/sprints/1/retro", headers=team.lead)
    assert res.status_code == 200
    assert res.json() == {"sprintId": 1, "status": "open", "entries": [], "actions": []}
    assert client.get("/api/retros", headers=team.lead).json() == []
    assert count(db, RetroRow) == 0
    assert client.get("/api/sprints/9/retro", headers=team.lead).status_code == 404


def test_planning_sprint_has_no_retro(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    res = post(team.bot, "/api/sprints/1/retro/entries", ENTRY)
    assert res.status_code == 409
    assert res.json()["code"] == "SPRINT_NOT_STARTED"
    assert count(db, RetroRow) == 0


def test_each_member_has_one_entry_and_resubmitting_replaces_it(db: Session) -> None:
    team = started_team()
    assert post(team.bot, "/api/sprints/1/retro/entries", {"well": " ", "hard": "", "improve": ""}).status_code == 422

    first = post(team.bot, "/api/sprints/1/retro/entries", ENTRY)
    assert first.status_code == 200, first.json()
    assert [(e["byId"], e["well"]) for e in first.json()["entries"]] == [(team.hubot_id, "合作順暢")]

    post(team.lead, "/api/sprints/1/retro/entries", {"well": "進度清楚", "hard": "", "improve": ""})
    again = post(team.bot, "/api/sprints/1/retro/entries", {**ENTRY, "well": "  改過的內容  "})
    entries = again.json()["entries"]
    assert [(e["byId"], e["well"]) for e in entries] == [(team.hubot_id, "改過的內容"), (team.lead_id, "進度清楚")]
    assert count(db, EntryRow) == 2  # 重送是取代，不是新增


def test_actions_need_a_project_member_as_owner(db: Session) -> None:
    team = started_team()
    body = {"text": "會前先看需求", "ownerId": team.hubot_id}
    assert post(team.lead, "/api/sprints/1/retro/actions", {**body, "text": " "}).status_code == 422
    assert post(team.lead, "/api/sprints/1/retro/actions", {**body, "ownerId": str(uuid.uuid4())}).status_code == 404
    assert post(team.lead, "/api/sprints/1/retro/actions", {**body, "ownerId": "m1"}).status_code == 404
    assert count(db, RetroRow) == 0  # 失敗的請求沒有建立回顧

    res = post(team.bot, "/api/sprints/1/retro/actions", body)  # 成員也可以新增
    assert res.status_code == 200, res.json()
    (action,) = res.json()["actions"]
    assert (action["text"], action["ownerId"], action["done"]) == ("會前先看需求", team.hubot_id, False)
    assert (action["fromSprintId"], action["usedInSprintId"]) == (1, None)


def test_toggle_is_limited_to_the_owner_and_leaders(db: Session) -> None:
    team = started_team()
    post(team.lead, "/api/sprints/1/retro/actions", {"text": "寫 Runbook", "ownerId": team.lead_id})
    post(team.lead, "/api/sprints/1/retro/actions", {"text": "補測試", "ownerId": team.hubot_id})
    lead_action, bot_action = client.get("/api/sprints/1/retro", headers=team.lead).json()["actions"]

    url = "/api/sprints/1/retro/actions/{}/toggle"
    assert post(team.bot, url.format(lead_action["id"])).status_code == 403  # 不是負責人也不是 Leader
    assert post(team.bot, url.format(bot_action["id"])).json()["actions"][1]["done"] is True  # 負責人
    assert post(team.lead, url.format(bot_action["id"])).json()["actions"][1]["done"] is False  # Leader 可以更新別人的
    assert post(team.lead, url.format("not-a-uuid")).status_code == 404
    assert post(team.lead, url.format(uuid.uuid4())).status_code == 404
    assert count(db, ActionRow) == 2


def test_close_is_leader_only_and_makes_entries_read_only(db: Session) -> None:
    team = started_team()
    post(team.lead, "/api/sprints/1/retro/actions", {"text": "補測試", "ownerId": team.hubot_id})
    (action,) = client.get("/api/sprints/1/retro", headers=team.lead).json()["actions"]

    assert post(team.bot, "/api/sprints/1/retro/close").status_code == 403
    closed = post(team.lead, "/api/sprints/1/retro/close")
    assert closed.status_code == 200, closed.json()
    assert closed.json()["status"] == "closed"

    assert post(team.bot, "/api/sprints/1/retro/entries", ENTRY).json()["code"] == "RETRO_CLOSED"
    assert post(team.lead, "/api/sprints/1/retro/actions", {"text": "x", "ownerId": team.lead_id}).status_code == 409
    assert post(team.lead, "/api/sprints/1/retro/close").status_code == 409
    # 回顧結束後，行動仍可以更新完成狀態（會帶到下一個 Sprint 追蹤）
    done = post(team.bot, f"/api/sprints/1/retro/actions/{action['id']}/toggle")
    assert done.status_code == 200
    assert done.json()["actions"][0]["done"] is True

    db.expire_all()
    row = db.scalars(select(RetroRow)).one()
    assert (row.status, row.closed_at is not None) == ("closed", True)


def test_close_creates_the_retro_when_nobody_wrote_anything(db: Session) -> None:
    team = started_team()
    assert post(team.lead, "/api/sprints/1/retro/close").json()["status"] == "closed"
    assert count(db, RetroRow) == 1


def test_list_returns_existing_retros_in_sprint_order(db: Session) -> None:
    team = started_team()
    post(team.bot, "/api/sprints/1/retro/entries", ENTRY)
    retros = client.get("/api/retros", headers=team.bot).json()
    assert [(r["sprintId"], r["status"], len(r["entries"])) for r in retros] == [(1, "open", 1)]


def test_retros_are_isolated_between_projects(db: Session) -> None:
    team = started_team()
    post(team.bot, "/api/sprints/1/retro/entries", ENTRY)
    other_id = client.post("/api/projects", headers=team.lead, json={"name": "Other", "prefix": "ot"}).json()["id"]
    other = {**team.lead, "X-Project-Id": other_id}
    assert client.get("/api/sprints/1/retro", headers=other).status_code == 404  # 另一個專案沒有 Sprint 1
    assert client.get("/api/retros", headers=other).json() == []
    assert post(other, "/api/sprints/1/retro/entries", ENTRY).status_code == 404
