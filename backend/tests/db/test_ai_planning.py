"""AI 規劃流程（分析 → 回答問題 → 拆解 → 重新平衡 → 核准派工）走真實資料表。

語言模型用假的回應（不需要 API 金鑰）；其餘每一步都走真實的 API 與資料庫。
之前資料庫測試只涵蓋「分析」，拆解與重新平衡只用記憶體假資料驗證過。
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import schemas as s
from app.ai.llm import get_llm
from app.core.config import get_settings
from app.main import app
from app.models import Sprint as SprintRow
from app.models import Task as TaskRow
from app.models import TaskDependency as DependencyRow
from tests.auth_helpers import use_fake_supabase
from tests.db.test_journey import Team, post
from tests.test_ai_services import FakeLlm, llm_task
from tests.test_flows import story

client = TestClient(app)


@pytest.fixture(autouse=True)
def fake_supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    app.dependency_overrides.pop(get_llm, None)
    get_settings.cache_clear()


def planning_llm(team: Team) -> FakeLlm:
    """分析問題、Story 切分、Task 拆解、指派（沒有上一輪，所以沒有跨 Sprint 相依）"""
    return FakeLlm(
        s.LlmQuestions(questions=[s.LlmQuestion(question="Prompt 保留幾版？", options=["全部", "10 版"])]),
        s.LlmStoryDraft(stories=[story()]),
        s.LlmTaskDraft(
            tasks=[
                llm_task(1, "對話 API", story_points=3),
                llm_task(
                    1,
                    "對話介面",
                    domain="FE",
                    story_points=3,
                    deps=[s.LlmTaskDep(story_no=1, task_no=1, reason="先有 API")],
                ),
            ]
        ),
        s.LlmAssignments(
            assignments=[
                s.LlmAssignment(task_code="S-111", member_id=team.hubot_id, reason="後端"),
                s.LlmAssignment(task_code="S-112", member_id=team.lead_id, reason="前端"),
            ]
        ),
    )


def decomposed_team() -> tuple[Team, FakeLlm]:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14", minutes="- Prompt 要能還原版本")
    fake = planning_llm(team)
    app.dependency_overrides[get_llm] = lambda: fake
    assert post(team.lead, "/api/sprints/1/analyze", {"minutes": "- Prompt 要能還原版本"}).json() == {"unanswered": 1}
    assert client.put("/api/sprints/1/questions/q-1", headers=team.lead, json={"answer": "全部"}).status_code == 200
    return team, fake


def test_decompose_saves_ai_draft_tasks_and_dependencies(db: Session) -> None:
    team, fake = decomposed_team()
    res = post(team.lead, "/api/sprints/1/decompose")
    assert res.status_code == 200, res.json()
    assert res.json() == {"created": 2}

    tasks = {t["id"]: t for t in client.get("/api/tasks", headers=team.lead).json()}
    assert sorted(tasks) == ["S-111", "S-112"]
    api, ui = tasks["S-111"], tasks["S-112"]
    assert (api["state"], api["origin"], api["sprintId"], api["assigneeId"]) == ("AI_DRAFT", "ai", 1, team.hubot_id)
    assert (ui["assigneeId"], ui["suggestedAssigneeId"]) == (team.lead_id, team.lead_id)
    assert api["epic"] == "S1-1 任務內 AI 對話"
    assert [d["id"] for d in ui["dependsOn"]] == ["S-111"]

    # 資料真的在資料表裡（任務、相依、Sprint 的規劃進度）
    db.expire_all()
    rows = {t.code: t for t in db.scalars(select(TaskRow))}
    assert {c: r.state for c, r in rows.items()} == {"S-111": "AI_DRAFT", "S-112": "AI_DRAFT"}
    assert rows["S-111"].assignee_member_id is not None
    deps = db.scalars(select(DependencyRow)).all()
    assert [(d.task_id, d.depends_on_task_id) for d in deps] == [(rows["S-112"].id, rows["S-111"].id)]
    assert db.scalars(select(SprintRow)).one().planning_step == 4
    # 已回答的釐清結果有帶進 AI 的輸入
    story_call = next(c for c in fake.calls if c[0] is s.LlmStoryDraft)
    assert "Prompt 保留幾版？ → 全部" in story_call[2]


def test_dependencies_tab_reads_dependencies_from_the_database(db: Session) -> None:
    """Sprint 規劃的「依賴與平行」：GitHub 登入的專案也要回傳資料庫裡的相依（原本一律回傳空清單）"""
    team, _ = decomposed_team()
    assert client.get("/api/sprints/1/dependencies", headers=team.lead).json() == []  # 還沒拆解：沒有任務
    post(team.lead, "/api/sprints/1/decompose")

    res = client.get("/api/sprints/1/dependencies", headers=team.lead)
    assert res.status_code == 200, res.json()
    deps = res.json()
    assert [(d["scope"], d["taskId"], d["dependsOnId"], d["risk"]) for d in deps] == [("same", "S-112", "S-111", "mid")]
    # 不存在的 Sprint 照樣回 404
    assert client.get("/api/sprints/99/dependencies", headers=team.lead).status_code == 404


def test_dependencies_of_a_closed_sprint_are_still_returned(db: Session) -> None:
    """已結束的 Sprint：Task 總覽的「依賴與平行」仍從資料庫讀到相依（下一輪開始後，看板只顯示新的 Sprint）"""
    team, _ = decomposed_team()
    post(team.lead, "/api/sprints/1/decompose")
    sprint = db.scalars(select(SprintRow)).one()
    sprint.status = "closed"
    db.commit()

    res = client.get("/api/sprints/1/dependencies", headers=team.lead)
    assert res.status_code == 200, res.json()
    assert [(d["taskId"], d["dependsOnId"]) for d in res.json()] == [("S-112", "S-111")]


def test_decompose_again_keeps_tasks_edited_by_the_leader(db: Session) -> None:
    team, _ = decomposed_team()
    post(team.lead, "/api/sprints/1/decompose")
    edit = client.patch("/api/tasks/S-111", headers=team.lead, json={"title": "Leader 改過的標題"})
    assert edit.status_code == 200

    again = planning_llm(team)
    app.dependency_overrides[get_llm] = lambda: again
    assert post(team.lead, "/api/sprints/1/decompose").json() == {"created": 1}  # 只重做沒被改過的 S-112
    tasks = {t["id"]: t for t in client.get("/api/tasks", headers=team.lead).json()}
    assert sorted(tasks) == ["S-111", "S-112"]
    assert tasks["S-111"]["title"] == "Leader 改過的標題"


def test_drafts_can_be_approved_and_then_accepted(db: Session) -> None:
    """拆解出來的草稿 → Leader 核准派工 → 成員收到邀請並接受"""
    team, _ = decomposed_team()
    post(team.lead, "/api/sprints/1/decompose")
    approved = post(team.lead, "/api/tasks/drafts/approve")
    assert approved.status_code == 200, approved.json()
    assert approved.json() == {"count": 2}
    states = {t["id"]: t["state"] for t in client.get("/api/tasks", headers=team.lead).json()}
    assert states == {"S-111": "PENDING_MEMBER", "S-112": "PENDING_MEMBER"}
    assert post(team.bot, "/api/tasks/S-111/accept").json()["state"] == "ASSIGNED"
    assert post(team.lead, "/api/tasks/S-112/accept").json()["state"] == "ASSIGNED"
    assert post(team.lead, "/api/sprints/1/start").status_code == 200


def test_rebalance_updates_the_suggested_assignees(db: Session) -> None:
    team, _ = decomposed_team()
    post(team.lead, "/api/sprints/1/decompose")
    swapped = FakeLlm(
        s.LlmAssignments(
            assignments=[
                s.LlmAssignment(task_code="S-111", member_id=team.lead_id, reason="換人"),
                s.LlmAssignment(task_code="S-112", member_id=team.hubot_id, reason="換人"),
            ]
        )
    )
    app.dependency_overrides[get_llm] = lambda: swapped
    res = post(team.lead, "/api/sprints/1/rebalance")
    assert res.status_code == 200, res.json()
    tasks = {t["id"]: t for t in client.get("/api/tasks", headers=team.lead).json()}
    assert (tasks["S-111"]["assigneeId"], tasks["S-112"]["assigneeId"]) == (team.lead_id, team.hubot_id)
    assert tasks["S-111"]["suggestReason"] == "換人"


# ---------- 送出規劃（畫面上的 Story 審核流程） ----------


def draft_body(team: Team, **over: object) -> dict:
    story_body = {
        "id": "st-1",
        "no": 1,
        "code": "S1-1",
        "title": "AI 對話",
        "userStory": "身為成員，我想要提問，以便釐清規格。",
        "storyPoints": 5,
        "scope": ["對話 API"],
        "rationale": "同一情境",
        "sources": [{"line": 2, "text": "對話"}],
        "dependsOn": [],
    }

    def task(no: int, **kw: object) -> dict:
        base = {
            "id": f"st-1-tk-{no}",
            "storyId": "st-1",
            "no": no,
            "code": f"S-11{no}",
            "title": f"Task {no}",
            "domain": "BE",
            "branchPrefix": "feat",
            "branchSlug": "chat-api",
            "storyPoints": 2,
            "acceptanceCriteria": ["API 回傳 200"],
            "assigneeId": team.hubot_id,
            "suggestedAssigneeId": team.hubot_id,
            "reviewer": {"mode": "pool", "memberId": None},
            "analysis": "可先以模擬資料開發",
            "assignReason": "領域相同",
            "dependsOn": [],
        }
        return {**base, **kw}

    base = {
        "sprintId": 1,
        "stories": [story_body],
        "tasks": [task(1), task(2, dependsOn=[{"id": "st-1-tk-1", "reason": "需要 API"}])],
    }
    return {**base, **over}


def test_submit_plan_creates_tasks_in_the_database(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    res = post(team.lead, "/api/planning/drafts/submit", draft_body(team))
    assert res.status_code == 200, res.json()
    assert res.json() == {"count": 2}

    tasks = {t["id"]: t for t in client.get("/api/tasks", headers=team.lead).json()}
    t2 = tasks["S-112"]
    assert (t2["state"], t2["assigneeId"], t2["sprintId"], t2["origin"]) == ("PENDING_MEMBER", team.hubot_id, 1, "ai")
    assert t2["dependsOn"] == [{"id": "S-111", "reason": "需要 API"}]  # 草稿 id 轉成正式任務編號
    assert (t2["epic"], t2["branch"]) == ("S1-1 AI 對話", "feat/S112-chat-api")

    db.expire_all()
    rows = {t.code: t for t in db.scalars(select(TaskRow))}
    assert {c: r.state for c, r in rows.items()} == {"S-111": "PENDING_MEMBER", "S-112": "PENDING_MEMBER"}
    assert len(db.scalars(select(DependencyRow)).all()) == 1
    notes = client.get("/api/notifications", headers=team.bot).json()
    invites = [n for n in notes if n["type"] == "invite" and n["taskId"]]  # 排除加入專案的邀請
    assert {n["taskId"] for n in invites} == {"S-111", "S-112"}
    assert post(team.lead, "/api/planning/drafts/submit", draft_body(team)).status_code == 409  # 不能重複送出


def test_submit_plan_records_deferred_tasks_in_the_backlog(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    body = draft_body(team)
    body["tasks"][1]["dependsOn"] = []
    body["tasks"][1]["deferred"] = True
    assert post(team.lead, "/api/planning/drafts/submit", body).json() == {"count": 1}
    backlog = client.get("/api/backlog", headers=team.lead).json()
    assert "S-112 Task 2" in [b["text"] for b in backlog]  # 個別延後的 Task 寫進延續事項
