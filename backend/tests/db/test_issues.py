"""問題回報（services/issues.py）：回報時推薦處理人、改派、回應、解決、要求重新規劃，以及通知。

Team 的任務領域是 BE，成員預設領域是 FE；需要「同領域」的測試先用 set_domain 調整。
"""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import Issue as IssueRow
from app.models import IssueResponse as ResponseRow
from app.models import Task as TaskRow
from app.models import TaskDependency as DependencyRow
from tests.auth_helpers import use_fake_supabase
from tests.db.test_journey import Team, post

client = TestClient(app)


@pytest.fixture(autouse=True)
def fake_supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def set_domain(team: Team, member_id: str, domain: str) -> None:
    res = client.patch(f"/api/members/{member_id}", headers=team.lead, json={"domain": domain})
    assert res.status_code == 200, res.json()


def team_with_task() -> tuple[Team, str]:
    """Leader（octocat）、成員 Hubot；一個 Hubot 負責的 BE 任務。回傳（團隊, 任務編號）"""
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    task = team.task("登入 API", team.hubot_id, 3)
    return team, task


def report(headers: dict, task: str, **over: object):
    body = {"taskId": task, "type": "tech", "description": "資料庫連不上", "preferOwnerId": None, **over}
    return post(headers, "/api/issues", body)


def issue_notes(team: Team, headers: dict) -> list[dict]:
    return [n for n in client.get("/api/notifications", headers=headers).json() if n["type"] == "issue"]


def count(db: Session, model) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


# ---------- 回報與推薦處理人 ----------


def test_report_recommends_a_member_of_the_same_domain_and_notifies(db: Session) -> None:
    team, task = team_with_task()
    set_domain(team, team.hubot_id, "BE")  # Hubot 是 BE；Leader（回報者）是 FE
    res = report(team.lead, task)
    assert res.status_code == 200, res.json()
    issue = res.json()
    assert (issue["status"], issue["ownerId"], issue["suggestedOwnerId"]) == ("assigned", team.hubot_id, team.hubot_id)
    assert (issue["reporterId"], issue["taskId"], issue["sprintId"]) == (team.lead_id, task, 1)
    assert "Hubot" in issue["ownerReason"] and "與此任務同領域，剩餘容量最多" in issue["ownerReason"]

    (note,) = issue_notes(team, team.bot)
    assert (note["refId"], note["taskId"], note["status"]) == (issue["id"], task, "pending")
    assert note["text"] == "請你協助處理：資料庫連不上"
    assert issue_notes(team, team.lead) == []  # 回報者自己是 Leader，不需要通知自己

    listed = client.get("/api/issues", headers=team.bot).json()
    assert [i["id"] for i in listed] == [issue["id"]]


def test_report_without_a_same_domain_member_falls_back_to_the_leader(db: Session) -> None:
    team, task = team_with_task()  # 沒有人是 BE
    issue = report(team.bot, task).json()
    assert issue["ownerId"] == team.lead_id
    assert issue["ownerReason"] == "同領域沒有可協助的成員，指給 Leader 判斷"
    assert [n["refId"] for n in issue_notes(team, team.lead)] == [issue["id"]]  # Leader 同時是處理人，只通知一次


def test_reporter_can_choose_the_owner(db: Session) -> None:
    team, task = team_with_task()
    set_domain(team, team.hubot_id, "BE")
    issue = report(team.lead, task, preferOwnerId=team.lead_id).json()
    assert (issue["ownerId"], issue["suggestedOwnerId"]) == (team.lead_id, team.hubot_id)
    assert issue["ownerReason"].startswith("回報者指定；系統推薦：")
    assert issue_notes(team, team.bot) == []  # 沒有指給 Hubot，所以不通知他


def test_dependency_issue_goes_to_the_owner_of_the_blocking_task(db: Session) -> None:
    team, task = team_with_task()
    blocker = team.task("資料表", team.lead_id, 2)
    codes = {c: i for c, i in db.execute(select(TaskRow.code, TaskRow.id))}
    db.add(DependencyRow(task_id=codes[task], depends_on_task_id=codes[blocker]))
    db.flush()
    issue = report(team.bot, task, type="dependency", description="等資料表").json()
    assert issue["ownerId"] == team.lead_id
    assert issue["ownerReason"].startswith(f"被依賴的 {blocker} 由 ")


def test_leaders_are_told_when_the_owner_is_someone_else(db: Session) -> None:
    team, task = team_with_task()
    set_domain(team, team.lead_id, "BE")  # 回報者 Hubot；同領域只有 Leader
    other = team.task("另一個任務", team.lead_id, 2)
    issue = report(team.bot, other, preferOwnerId=team.hubot_id).json()  # Hubot 自己回報並指給自己
    assert issue["ownerId"] == team.hubot_id
    texts = [n["text"] for n in issue_notes(team, team.lead)]
    assert texts == ["新問題已指派給 Hubot，可改派：資料庫連不上"]


def test_report_validates_input(db: Session) -> None:
    team, task = team_with_task()
    assert report(team.lead, task, description="  ").status_code == 422
    assert report(team.lead, task, type="bug").status_code == 422
    assert report(team.lead, "S-999").status_code == 404
    assert report(team.lead, task, preferOwnerId=str(uuid.uuid4())).status_code == 404
    assert report(team.lead, task, preferOwnerId="m1").status_code == 404
    assert count(db, IssueRow) == 0


# ---------- 改派、回應、解決、重新規劃 ----------


def reported(team: Team, task: str, headers: dict | None = None, **over: object) -> dict:
    res = report(headers or team.lead, task, **over)
    assert res.status_code == 200, res.json()
    return res.json()


def test_respond_is_limited_to_the_owner_and_leaders(db: Session) -> None:
    team, task = team_with_task()
    set_domain(team, team.hubot_id, "BE")
    issue = reported(team, task)  # 處理人是 Hubot
    url = f"/api/issues/{issue['id']}/respond"
    assert post(team.bot, url, {"text": "  "}).status_code == 422

    res = post(team.bot, url, {"text": "已重啟資料庫"})
    assert res.status_code == 200, res.json()
    body = res.json()
    assert body["status"] == "responded"
    assert [(r["byId"], r["text"]) for r in body["responses"]] == [(team.hubot_id, "已重啟資料庫")]
    assert [n["text"] for n in issue_notes(team, team.lead)] == ["你回報的問題已回應：已重啟資料庫"]
    assert [n["status"] for n in issue_notes(team, team.bot)] == ["done"]  # 處理人的待辦已處理

    # Leader 也可以回應；回應者不是處理人也不是 Leader 時被擋下
    other = reported(team, task, preferOwnerId=team.lead_id)  # 處理人是 Leader，Hubot 既不是處理人也不是 Leader
    assert post(team.bot, f"/api/issues/{other['id']}/respond", {"text": "我來"}).status_code == 403
    assert post(team.lead, f"/api/issues/{other['id']}/respond", {"text": "我來"}).status_code == 200
    assert count(db, ResponseRow) == 2


def test_assign_is_leader_only_and_moves_the_pending_notification(db: Session) -> None:
    team, task = team_with_task()
    set_domain(team, team.hubot_id, "BE")
    issue = reported(team, task)  # 處理人 Hubot
    url = f"/api/issues/{issue['id']}/assign"
    assert post(team.bot, url, {"ownerId": team.lead_id}).status_code == 403
    assert post(team.lead, url, {"ownerId": str(uuid.uuid4())}).status_code == 404

    res = post(team.lead, url, {"ownerId": team.lead_id})
    assert res.status_code == 200, res.json()
    assert (res.json()["ownerId"], res.json()["status"]) == (team.lead_id, "assigned")
    assert [n["status"] for n in issue_notes(team, team.bot)] == ["done"]  # 原處理人的待辦處理掉了
    assert issue_notes(team, team.lead) == []  # 改派給自己，不需要通知自己


def test_resolve_and_replan_need_the_reporter_or_a_leader(db: Session) -> None:
    team, task = team_with_task()
    set_domain(team, team.hubot_id, "BE")
    issue = reported(team, task)  # 回報者是 Leader，處理人是 Hubot
    assert post(team.bot, f"/api/issues/{issue['id']}/resolve").status_code == 403
    assert post(team.bot, f"/api/issues/{issue['id']}/replan").status_code == 403

    resolved = post(team.lead, f"/api/issues/{issue['id']}/resolve")
    assert resolved.status_code == 200, resolved.json()
    assert resolved.json()["status"] == "resolved"
    assert [n["status"] for n in issue_notes(team, team.bot)] == ["done"]
    for action in ("resolve", "replan"):  # 已結案，不能再變更
        assert post(team.lead, f"/api/issues/{issue['id']}/{action}").json()["code"] == "INVALID_STATE"
    assert post(team.lead, f"/api/issues/{issue['id']}/assign", {"ownerId": team.lead_id}).status_code == 409
    assert post(team.lead, f"/api/issues/{issue['id']}/respond", {"text": "x"}).status_code == 409


def test_replan_notifies_leaders(db: Session) -> None:
    team, task = team_with_task()
    issue = reported(team, task, headers=team.bot)  # 回報者 Hubot，處理人 Leader
    res = post(team.bot, f"/api/issues/{issue['id']}/replan")
    assert res.status_code == 200, res.json()
    assert res.json()["status"] == "replan"
    texts = [n["text"] for n in issue_notes(team, team.lead)]
    assert "需要重新規劃：資料庫連不上" in texts
    pending = [n for n in issue_notes(team, team.lead) if n["status"] == "pending"]
    assert [n["text"] for n in pending] == ["需要重新規劃：資料庫連不上"]  # 原本的待辦已處理，只剩這一則


def test_issues_are_isolated_between_projects(db: Session) -> None:
    team, task = team_with_task()
    issue = reported(team, task)
    other_id = client.post("/api/projects", headers=team.lead, json={"name": "Other", "prefix": "ot"}).json()["id"]
    other = {**team.lead, "X-Project-Id": other_id}
    assert report(other, task).status_code == 404  # 另一個專案沒有這個任務
    for action, body in (("assign", {"ownerId": team.lead_id}), ("respond", {"text": "x"}), ("resolve", None)):
        assert post(other, f"/api/issues/{issue['id']}/{action}", body).status_code == 404
    assert post(other, "/api/issues/not-a-uuid/resolve").status_code == 404
    assert client.get("/api/issues", headers=other).json() == []
