"""手動新增任務（Active Board、Sprint 規劃的派工追蹤）

- 所有成員都可以新增；成員只能指派給自己，Leader 可以指派給任何人
- 不經過成員確認：規劃中的 Sprint 直接算已接受（ASSIGNED），啟動後變 To Do；進行中的 Sprint 直接進 To Do
- Leader 加給別人時，負責人收到資訊通知
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import Task as TaskRow
from tests.auth_helpers import use_fake_supabase
from tests.db.test_journey import Team, post

client = TestClient(app)


@pytest.fixture(autouse=True)
def fake_supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def body(**over: object) -> dict:
    return {"title": "補上錯誤訊息", "domain": "FE", "storyPoints": 2, **over}


def add(headers: dict, **over: object):
    return client.post("/api/sprints/1/tasks", headers=headers, json=body(**over))


def states(db: Session) -> dict[str, str]:
    db.expire_all()
    return {r.code: r.state for r in db.scalars(select(TaskRow))}


def test_add_tasks_while_planning_then_start_sprint(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")

    # Leader 加給 Hubot：直接算已接受，Hubot 收到資訊通知
    res = add(team.lead, assigneeId=team.hubot_id, acceptanceCriteria=["錯誤時顯示原因", "  "])
    assert res.status_code == 200, res.json()
    task = res.json()
    assert (task["id"], task["state"], task["assigneeId"], task["epic"]) == (
        "S-101",
        "ASSIGNED",
        team.hubot_id,
        "手動任務",
    )
    assert task["acceptanceCriteria"] == ["錯誤時顯示原因"]
    notes = [n for n in client.get("/api/notifications", headers=team.bot).json() if n["taskId"] == "S-101"]
    assert [(n["type"], n["status"]) for n in notes] == [("info", "pending")]
    assert "新增了任務 S-101「補上錯誤訊息」給你" in notes[0]["text"]

    # 成員加給自己（不填負責人＝自己）：不用通知自己；沒填驗收條件時依領域補預設
    mine = add(team.bot, title="自己的任務", domain="BE").json()
    assert (mine["id"], mine["state"], mine["assigneeId"]) == ("S-102", "ASSIGNED", team.hubot_id)
    assert mine["acceptanceCriteria"][0] == "成果與會議決議一致"
    assert not [n for n in client.get("/api/notifications", headers=team.bot).json() if n["taskId"] == "S-102"]

    # 全部都已接受，可以直接啟動；啟動後進 To Do
    started = post(team.lead, "/api/sprints/1/start")
    assert started.status_code == 200, started.json()
    assert states(db) == {"S-101": "TODO", "S-102": "TODO"}

    # Sprint 進行中新增：直接進 To Do
    during = add(team.bot, title="臨時修 bug").json()
    assert (during["id"], during["state"]) == ("S-103", "TODO")
    assert states(db)["S-103"] == "TODO"


def test_member_can_only_add_tasks_for_themselves(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    res = add(team.bot, assigneeId=team.lead_id)
    assert res.status_code == 403
    assert res.json()["code"] == "FORBIDDEN"
    assert states(db) == {}


def test_invalid_input(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    assert add(team.lead, title="   ").status_code == 400
    assert add(team.lead, storyPoints=4).status_code == 400
    assert add(team.lead, assigneeId="00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.post("/api/sprints/9/tasks", headers=team.lead, json=body()).status_code == 404
    assert states(db) == {}
