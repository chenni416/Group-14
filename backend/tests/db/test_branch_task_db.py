# ruff: noqa: F811
"""手動新增任務與新 branch 的結合（資料庫、API；GitHub 與 AI 都用假的）：

- A：新增任務時填實際的 branch，之後的 commit 與 PR 用它追蹤（不必用 feat/S301-task）
- B：沒有對應任務的 branch（unassigned、unclear）可以按「建立任務」，AI 草擬標題與驗收條件
- C：新增任務前請 AI 檢查是否和這個 Sprint 的任務重複，只提醒、不新增、不修改
"""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai.schemas import LlmBranchTask, LlmOverlap, LlmOverlapFinding
from app.core.errors import ApiError
from app.main import app
from app.models import GithubBranchCheck, Notification
from app.models import Sprint as SprintRow
from app.models import Task as TaskRow
from app.services import branch_task, task_overlap
from tests.db.test_branch_check_db import BRANCH, FakeBranchLlm, _checks, _setup, fake, llm  # noqa: F401
from tests.db.test_github_sync import FakeGitHub, _count, _get, _state, _sync

client = TestClient(app)


class FakeDraftLlm:
    """依 branch 草擬任務與新增前檢查共用的假 AI（看 schema 回不同的結果）"""

    def __init__(self) -> None:
        self.calls = 0
        self.users: list[str] = []
        self.task = LlmBranchTask(
            title="登入頁面",
            description="讓使用者可以登入。",
            criteria=["可以登入", "登入失敗有提示"],
            overlaps=[],
            suggested_prerequisites=[],
        )
        self.overlap = LlmOverlap(summary="沒有看到重複", findings=[], suggested_prerequisites=[])
        self.error: Exception | None = None

    def generate_json(self, *, system: str, user: str, schema: type):
        self.calls += 1
        self.users.append(user)
        if self.error is not None:
            raise self.error
        return self.task if schema is LlmBranchTask else self.overlap

    def generate_text(self, *, system: str, user: str) -> str:
        return ""


@pytest.fixture
def draft(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeDraftLlm]:
    d = FakeDraftLlm()
    monkeypatch.setattr(branch_task, "get_llm", lambda: d)
    monkeypatch.setattr(task_overlap, "get_llm", lambda: d)
    yield d


def _unclear_check(db: Session, fake: FakeGitHub, lh: dict) -> str:
    """同步一次：BRANCH 沒有對應任務，AI（branch_match）判斷 unclear；回傳檢查紀錄 id"""
    res = client.post("/api/github/sync", headers=lh)
    assert res.status_code == 200, res.json()
    rows = _checks(db)
    assert [(r.branch, r.status) for r in rows] == [(BRANCH, "unclear")]
    return str(rows[0].id)


def _sprint_id(lh: dict) -> int:
    return client.get("/api/sprints", headers=lh).json()[0]["id"]


def _create(check_id: str, headers: dict):
    return client.post(f"/api/github/branch-checks/{check_id}/create-task", headers=headers)


# ---------- B：依 branch 建立任務 ----------


def test_create_task_from_an_unclear_branch(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, _mh, pid, leader, _member, code, _other = _setup(db, fake)
    check_id = _unclear_check(db, fake, lh)
    before = _count(db, TaskRow)

    res = _create(check_id, lh)
    assert res.status_code == 200, res.json()
    body = res.json()
    assert set(body) == {"task", "check", "overlaps", "usedFallback", "suggestedPrerequisites"}
    task = body["task"]
    assert (task["title"], task["state"], task["assigneeId"], task["epic"], task["story"]) == (
        "登入頁面",
        "TODO",
        leader,
        "延伸任務",
        "由 branch 建立",
    )
    assert (task["branch"], task["storyPoints"], task["acceptanceCriteria"]) == (
        BRANCH,
        2,
        ["可以登入", "登入失敗有提示"],
    )
    assert body["usedFallback"] is False and body["overlaps"] == []
    assert (body["check"]["status"], body["check"]["matchedTaskId"]) == ("task_created", task["id"])
    assert _count(db, TaskRow) == before + 1
    assert "<branch>" in draft.users[0] and BRANCH in draft.users[0] and "<sprint_tasks>" in draft.users[0]

    # 資料庫：任務記錄了這個 branch、檢查紀錄指向新任務
    db.expire_all()
    row = db.scalar(select(TaskRow).where(TaskRow.code == task["id"]))
    check = db.scalar(select(GithubBranchCheck))
    assert row is not None and check is not None
    assert row.branch == BRANCH and check.matched_task_id == row.id and check.status == "task_created"

    # 下次同步：branch 對應到新任務（沒有改 branch 名稱），有 commit → In Progress，不再產生新的檢查
    result = _sync(db, pid)
    assert result.new_branches == [] and _count(db, GithubBranchCheck) == 1
    assert _state(db, task["id"]) == "IN_PROGRESS"
    assert _get(lh, task["id"])["branch"] == BRANCH


def test_create_task_falls_back_when_the_ai_fails(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, _mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    check_id = _unclear_check(db, fake, lh)
    draft.error = RuntimeError("AI 掛了")
    res = _create(check_id, lh)
    assert res.status_code == 200, res.json()
    body = res.json()
    assert body["usedFallback"] is True
    task = body["task"]
    assert task["title"] == "登入頁面"  # 沒有 PR：取最新 commit「feat: 登入頁面」去掉前綴
    assert task["acceptanceCriteria"][0] == "成果與會議決議一致" and len(task["acceptanceCriteria"]) == 3
    assert "預設條件" in body["check"]["reason"]


def test_overlaps_notify_the_owners_and_never_edit_their_tasks(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, mh, _pid, _leader, member, code, other = _setup(db, fake)
    check_id = _unclear_check(db, fake, lh)  # 同步會依 GitHub 重新計算狀態，所以在同步之後才記錄「修改前」
    other_before = _get(mh, other)
    draft.task = draft.task.model_copy(
        update={"overlaps": [LlmOverlapFinding(task_id=other, relation="conflict", reason="改同一個登入頁")]}
    )
    res = _create(check_id, lh)
    assert res.status_code == 200, res.json()
    body = res.json()
    assert [(o["taskId"], o["relation"], o["assigneeId"]) for o in body["overlaps"]] == [(other, "conflict", member)]
    assert body["check"]["conflictTaskIds"] == [other]
    notes = db.scalars(
        select(Notification).where(Notification.recipient_member_id == uuid.UUID(member), Notification.type == "info")
    ).all()
    assert any(other in n.text and "衝突" in n.text for n in notes)
    assert _get(mh, other) == other_before  # 別人的任務完全沒有被修改


def test_member_cannot_create_a_task_for_someone_elses_branch(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)  # branch 作者是 octocat（Leader）
    check_id = _unclear_check(db, fake, lh)
    before = _count(db, TaskRow)
    res = _create(check_id, mh)
    assert res.status_code == 403, res.json()
    assert _count(db, TaskRow) == before and _checks(db)[0].status == "unclear" and draft.calls == 0


def test_member_can_create_a_task_for_their_own_branch(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, mh, _pid, _leader, member, _code, _other = _setup(db, fake, author="hubot")
    check_id = _unclear_check(db, fake, lh)
    res = _create(check_id, mh)
    assert res.status_code == 200, res.json()
    assert res.json()["task"]["assigneeId"] == member


def test_unknown_author_gets_assigned_to_the_caller(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, mh, _pid, _leader, member, _code, _other = _setup(db, fake, author="nobody")
    check_id = _unclear_check(db, fake, lh)
    res = _create(check_id, mh)
    assert res.status_code == 200, res.json()
    assert res.json()["task"]["assigneeId"] == member


@pytest.mark.parametrize(
    "status", ["pending", "linked", "criteria_added", "conflict", "needs_attention", "failed", "task_created"]
)
def test_other_statuses_cannot_create_a_task(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm, status: str
) -> None:
    lh, _mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    check_id = _unclear_check(db, fake, lh)
    db.execute(update(GithubBranchCheck).values(status=status))
    db.commit()
    before = _count(db, TaskRow)
    res = _create(check_id, lh)
    assert res.status_code == 409 and res.json()["code"] == "INVALID_STATE"
    assert _count(db, TaskRow) == before


def test_recheck_does_not_undo_a_created_task(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, mh, *_ = _setup(db, fake)
    check_id = _unclear_check(db, fake, lh)
    code = _create(check_id, lh).json()["task"]["id"]
    calls = llm.calls
    res = client.post(f"/api/github/branch-checks/{check_id}/recheck", headers=mh)
    assert res.status_code == 200, res.json()
    assert (res.json()["status"], res.json()["matchedTaskId"]) == ("task_created", code)
    assert llm.calls == calls  # 沒有再問 AI


def test_cannot_create_twice(db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm) -> None:
    lh, *_ = _setup(db, fake)
    check_id = _unclear_check(db, fake, lh)
    assert _create(check_id, lh).status_code == 200
    assert _create(check_id, lh).status_code == 409


def test_no_active_sprint_is_a_conflict(db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm) -> None:
    lh, *_ = _setup(db, fake)
    check_id = _unclear_check(db, fake, lh)
    db.execute(update(SprintRow).values(status="planning"))
    db.commit()
    res = _create(check_id, lh)
    assert res.status_code == 409 and res.json()["code"] == "NO_ACTIVE_SPRINT"


def test_unknown_or_malformed_check_id_is_404(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, *_ = _setup(db, fake)
    assert _create(str(uuid.uuid4()), lh).status_code == 404
    assert _create("not-a-uuid", lh).status_code == 404


def test_demo_account_cannot_create_from_a_branch() -> None:
    res = client.post(f"/api/github/branch-checks/{uuid.uuid4()}/create-task", headers={"X-Demo-User": "m1"})
    assert res.status_code == 400


def test_requires_login() -> None:
    assert client.post(f"/api/github/branch-checks/{uuid.uuid4()}/create-task").status_code in (401, 403)
    assert client.post("/api/sprints/1/tasks/check", json={}).status_code in (401, 403, 422)


# ---------- A：新增任務時填實際的 branch ----------


def _add(headers: dict, sprint_id: int, **over):
    body = {"title": "補上登入頁", "domain": "FE", "storyPoints": 2, **over}
    return client.post(f"/api/sprints/{sprint_id}/tasks", headers=headers, json=body)


def test_add_task_with_a_custom_branch_is_tracked_by_sync(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    lh, mh, pid, _leader, member, _code, _other = _setup(db, fake)
    sprint = _sprint_id(lh)
    res = _add(mh, sprint, branch=BRANCH)
    assert res.status_code == 200, res.json()
    task = res.json()
    assert task["branch"] == BRANCH and task["assigneeId"] == member

    # 這個 branch 已經有任務記錄：同步不會把它當成沒有對應任務的 branch，commit 也算在這個任務上
    result = _sync(db, pid)
    assert result.new_branches == [] and _count(db, GithubBranchCheck) == 0
    assert _state(db, task["id"]) == "IN_PROGRESS"


def test_add_task_branch_validation_over_the_api(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    lh, mh, _pid, _leader, _member, code, _other = _setup(db, fake)
    sprint = _sprint_id(lh)
    before = _count(db, TaskRow)
    assert _add(mh, sprint, branch="feat/has space").status_code == 422
    assert _add(mh, sprint, branch="main").status_code == 422  # 專案的預設 branch
    assert _add(mh, sprint, branch=_get(lh, code)["branch"]).status_code == 409  # 已經有任務使用
    assert _count(db, TaskRow) == before
    assert _add(mh, sprint, branch="  ", title="任務一").status_code == 200  # 空白視為沒填，自動產生
    assert _add(mh, sprint, branch="feat/ok", title="任務二").status_code == 200
    again = _add(mh, sprint, branch="feat/ok", title="任務三")
    assert (again.status_code, again.json()["code"]) == (409, "CONFLICT")  # 第二次同一個名稱


# ---------- C：新增前的重複檢查 ----------


def test_check_new_task_over_the_api(db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm) -> None:
    lh, mh, _pid, _leader, member, code, other = _setup(db, fake)
    sprint = _sprint_id(lh)
    draft.overlap = LlmOverlap(
        summary=f"可能和 {other} 重複",
        findings=[
            LlmOverlapFinding(task_id=other, relation="duplicate", reason="標題一樣"),
            LlmOverlapFinding(task_id="S-999", relation="overlap", reason="不存在"),
        ],
        suggested_prerequisites=[],
    )
    before = _count(db, TaskRow)
    notes = _count(db, Notification)
    res = client.post(
        f"/api/sprints/{sprint}/tasks/check",
        headers=mh,  # 任何成員都可以
        json={"title": "實作登入", "domain": "BE", "storyPoints": 2, "acceptanceCriteria": ["可以登入"]},
    )
    assert res.status_code == 200, res.json()
    body = res.json()
    assert set(body) == {"checked", "summary", "findings", "suggestedPrerequisites", "suggestedCriteria", "branchNote"}
    assert body["checked"] is True and body["summary"] == f"可能和 {other} 重複"
    assert [(f["taskId"], f["relation"], f["assigneeId"]) for f in body["findings"]] == [(other, "duplicate", member)]
    assert set(body["findings"][0]) == {"taskId", "title", "assigneeId", "relation", "reason"}
    assert _count(db, TaskRow) == before and _count(db, Notification) == notes  # 什麼都沒有新增或通知
    assert draft.calls == 1 and "實作登入" in draft.users[0]


def test_check_new_task_is_unchecked_when_the_ai_fails(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, mh, *_ = _setup(db, fake)
    draft.error = ApiError("AI 掛了", status=503, code="AI_UNAVAILABLE")
    res = client.post(
        f"/api/sprints/{_sprint_id(lh)}/tasks/check",
        headers=mh,
        json={"title": "新任務", "domain": "FE", "storyPoints": 1},
    )
    assert res.status_code == 200, res.json()
    assert res.json()["checked"] is False and res.json()["findings"] == []


def test_check_new_task_validates_input(db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm) -> None:
    lh, mh, *_ = _setup(db, fake)
    url = f"/api/sprints/{_sprint_id(lh)}/tasks/check"
    assert client.post(url, headers=mh, json={"title": " ", "domain": "FE", "storyPoints": 1}).status_code == 422
    bad = {"title": "x", "domain": "FE", "storyPoints": 1, "branch": "feat/a b"}
    assert client.post(url, headers=mh, json=bad).status_code == 422
    assert draft.calls == 0


def test_check_new_task_for_demo_account_is_unchecked() -> None:
    res = client.post(
        "/api/sprints/2/tasks/check",
        headers={"X-Demo-User": "m2"},
        json={"title": "x", "domain": "FE", "storyPoints": 1},
    )
    assert res.status_code == 200 and res.json()["checked"] is False
