"""任務留言（services/task_comments.py）與提案（services/proposals.py）：資料表、規則、權限與通知。"""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import BacklogItem as BacklogRow
from app.models import Proposal as ProposalRow
from app.models import ProposalComment as ProposalCommentRow
from app.models import TaskComment as CommentRow
from tests.auth_helpers import use_fake_supabase
from tests.db.test_journey import Team, post

client = TestClient(app)


@pytest.fixture(autouse=True)
def fake_supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def team_with_task() -> tuple[Team, str]:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    return team, team.task("登入 API", team.hubot_id, 3)


def names(team: Team) -> dict[str, str]:
    """成員 id → 顯示名稱（@ 標注比對的是這個名稱）"""
    return {m["id"]: m["name"] for m in client.get("/api/members", headers=team.lead).json()}


def notes(headers: dict, type_: str) -> list[dict]:
    return [n for n in client.get("/api/notifications", headers=headers).json() if n["type"] == type_]


def count(db: Session, model) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


# ---------- 任務留言 ----------


def comment(headers: dict, task: str, text: str, mentions: list[str] | None = None):
    return post(headers, f"/api/tasks/{task}/comments", {"text": text, "mentions": mentions or []})


def test_comment_keeps_only_real_mentions_and_notifies_them(db: Session) -> None:
    team, task = team_with_task()
    lead_name = names(team)[team.lead_id]
    res = comment(
        team.bot,
        task,
        f" 請看一下 @{lead_name} ",
        [team.lead_id, team.lead_id, team.hubot_id],  # 重複、自己
    )
    assert res.status_code == 200, res.json()
    body = res.json()
    assert (body["taskId"], body["byId"], body["text"]) == (task, team.hubot_id, f"請看一下 @{lead_name}")
    assert body["mentions"] == [team.lead_id]  # 重複只算一次，標注自己不算

    (note,) = notes(team.lead, "mention")
    assert (note["refId"], note["taskId"], note["status"], note["text"]) == (
        body["id"],
        task,
        "pending",
        f"請看一下 @{lead_name}",
    )
    assert notes(team.bot, "mention") == []


def test_mention_must_appear_in_the_text_and_text_is_truncated_in_the_notification(db: Session) -> None:
    team, task = team_with_task()
    lead_name = names(team)[team.lead_id]
    assert comment(team.bot, task, "沒有真的標注", [team.lead_id]).json()["mentions"] == []
    assert notes(team.lead, "mention") == []

    long_text = f"@{lead_name} " + "很長的內容" * 20
    assert comment(team.bot, task, long_text, [team.lead_id]).status_code == 200
    (note,) = notes(team.lead, "mention")
    assert note["text"] == f"{long_text[:60]}…"


def test_comment_validates_input(db: Session) -> None:
    team, task = team_with_task()
    assert comment(team.bot, task, "  ").status_code == 422
    assert comment(team.bot, task, "嗨", [str(uuid.uuid4())]).status_code == 404
    assert comment(team.bot, task, "嗨", ["m1"]).status_code == 404
    assert comment(team.bot, "S-999", "嗨").status_code == 404
    assert count(db, CommentRow) == 0


def test_comments_are_listed_oldest_first(db: Session) -> None:
    team, task = team_with_task()
    assert client.get(f"/api/tasks/{task}/comments", headers=team.lead).json() == []
    comment(team.bot, task, "第一則")
    comment(team.lead, task, "第二則")
    comment(team.bot, task, "第三則")
    listed = client.get(f"/api/tasks/{task}/comments", headers=team.lead).json()
    assert [(c["text"], c["byId"]) for c in listed] == [
        ("第一則", team.hubot_id),
        ("第二則", team.lead_id),
        ("第三則", team.hubot_id),
    ]


def test_mark_read_only_touches_my_mention_notifications_of_that_task(db: Session) -> None:
    team, task = team_with_task()
    other_task = team.task("另一個任務", team.hubot_id, 2)
    lead_name = names(team)[team.lead_id]
    comment(team.bot, task, f"@{lead_name} 看這個", [team.lead_id])
    comment(team.bot, other_task, f"@{lead_name} 看另一個", [team.lead_id])

    assert post(team.bot, f"/api/tasks/{task}/comments/read").status_code == 204  # 我沒有被標注，什麼都不會變
    assert [n["status"] for n in notes(team.lead, "mention")] == ["pending", "pending"]
    assert post(team.lead, f"/api/tasks/{task}/comments/read").status_code == 204
    by_task = {n["taskId"]: n["status"] for n in notes(team.lead, "mention")}
    assert by_task == {task: "done", other_task: "pending"}


def test_comments_are_isolated_between_projects(db: Session) -> None:
    team, task = team_with_task()
    other_id = client.post("/api/projects", headers=team.lead, json={"name": "Other", "prefix": "ot"}).json()["id"]
    other = {**team.lead, "X-Project-Id": other_id}
    assert client.get(f"/api/tasks/{task}/comments", headers=other).status_code == 404
    assert comment(other, task, "嗨").status_code == 404
    assert post(other, f"/api/tasks/{task}/comments/read").status_code == 404


# ---------- 提案 ----------


def propose(headers: dict, **over: object):
    body = {"title": "加入暗色模式", "description": " 很多人晚上用 ", "kind": "idea", "taskId": None, **over}
    return post(headers, "/api/proposals", body)


def test_proposal_needs_a_sprint(db: Session) -> None:
    team = Team()  # 沒有任何 Sprint
    res = propose(team.bot)
    assert res.status_code == 409
    assert res.json()["code"] == "NO_SPRINT"


def test_create_proposal_notifies_leaders_but_not_the_author(db: Session) -> None:
    team, task = team_with_task()
    res = propose(team.bot, taskId=task)
    assert res.status_code == 200, res.json()
    proposal = res.json()
    assert (proposal["status"], proposal["kind"], proposal["authorId"], proposal["taskId"]) == (
        "open",
        "idea",
        team.hubot_id,
        task,
    )
    assert (proposal["title"], proposal["description"], proposal["sprintId"]) == ("加入暗色模式", "很多人晚上用", 1)
    (note,) = notes(team.lead, "proposal")
    assert (note["refId"], note["taskId"], note["text"]) == (proposal["id"], task, "新提案待決策：加入暗色模式")
    assert notes(team.bot, "proposal") == []
    assert [p["id"] for p in client.get("/api/proposals", headers=team.bot).json()] == [proposal["id"]]


def test_proposal_belongs_to_the_active_sprint(db: Session) -> None:
    team, task = team_with_task()
    post(team.lead, "/api/tasks/drafts/approve")
    post(team.bot, f"/api/tasks/{task}/accept")
    assert post(team.lead, "/api/sprints/1/start").status_code == 200
    team.sprint("Sprint 2", "2026-12-15", "2026-12-28")  # 規劃中的 Sprint 2
    assert propose(team.bot).json()["sprintId"] == 1  # 提案屬於進行中的 Sprint 1


def test_create_proposal_validates_input(db: Session) -> None:
    team, task = team_with_task()
    assert propose(team.bot, title="  ").status_code == 422
    assert propose(team.bot, kind="bug").status_code == 422
    assert propose(team.bot, taskId="S-999").status_code == 404
    assert count(db, ProposalRow) == 0


def test_anyone_can_comment_on_a_proposal(db: Session) -> None:
    team, task = team_with_task()
    proposal = propose(team.bot).json()
    url = f"/api/proposals/{proposal['id']}/comments"
    assert post(team.lead, url, {"text": "  "}).status_code == 422
    assert post(team.lead, url, {"text": "好主意"}).status_code == 200
    res = post(team.bot, url, {"text": "我來做"})
    assert [(c["byId"], c["text"]) for c in res.json()["comments"]] == [
        (team.lead_id, "好主意"),
        (team.hubot_id, "我來做"),
    ]
    assert post(team.lead, f"/api/proposals/{uuid.uuid4()}/comments", {"text": "x"}).status_code == 404
    assert count(db, ProposalCommentRow) == 2


def test_decide_is_leader_only_once_and_needs_a_reason(db: Session) -> None:
    team, task = team_with_task()
    proposal = propose(team.bot).json()
    url = f"/api/proposals/{proposal['id']}/decide"
    assert post(team.bot, url, {"decision": "adopted", "reason": "我決定"}).status_code == 403
    assert post(team.lead, url, {"decision": "adopted", "reason": "  "}).status_code == 422
    assert post(team.lead, url, {"decision": "open", "reason": "x"}).status_code == 422

    res = post(team.lead, url, {"decision": "adopted", "reason": " 下個 Sprint 就做 "})
    assert res.status_code == 200, res.json()
    body = res.json()
    assert (body["status"], body["decision"], body["decidedById"]) == ("adopted", "下個 Sprint 就做", team.lead_id)
    assert [n["status"] for n in notes(team.lead, "proposal")] == ["done"]  # Leader 的待辦處理掉了
    (info,) = [n for n in notes(team.bot, "info") if n["refId"] == proposal["id"]]
    assert info["text"] == "你的提案「加入暗色模式」已決策：下個 Sprint 就做"
    assert post(team.lead, url, {"decision": "rejected", "reason": "改變主意"}).status_code == 409  # 只能決策一次
    assert count(db, BacklogRow) == 0  # 採用不會進延續事項


def test_next_sprint_decision_goes_to_the_backlog(db: Session) -> None:
    team, task = team_with_task()
    proposal = propose(team.bot).json()
    res = post(team.lead, f"/api/proposals/{proposal['id']}/decide", {"decision": "nextSprint", "reason": "這輪排不下"})
    assert res.status_code == 200, res.json()
    backlog = client.get("/api/backlog", headers=team.lead).json()
    (item,) = [b for b in backlog if "加入暗色模式" in b["text"]]
    assert (item["text"], item["kind"], item["decision"], item["usedInSprintId"]) == (
        "提案「加入暗色模式」",
        "deferred",
        None,
        None,
    )
    assert item["fromSprint"] == "Sprint 1"


def test_proposals_are_isolated_between_projects(db: Session) -> None:
    team, task = team_with_task()
    proposal = propose(team.bot).json()
    other_id = client.post("/api/projects", headers=team.lead, json={"name": "Other", "prefix": "ot"}).json()["id"]
    other = {**team.lead, "X-Project-Id": other_id}
    assert post(other, f"/api/proposals/{proposal['id']}/comments", {"text": "x"}).status_code == 404
    assert (
        post(other, f"/api/proposals/{proposal['id']}/decide", {"decision": "adopted", "reason": "x"}).status_code
        == 404
    )
    assert propose(other, taskId=task).status_code == 404  # 另一個專案沒有這個任務
    assert client.get("/api/proposals", headers=other).json() == []
