# ruff: noqa: F811
"""新增任務時填了 branch：依 branch 實際做的事整理驗收條件（資料庫、API；GitHub 與 AI 都用假的）

- `POST /sprints/{id}/tasks/check`：填了 branch、讀得到 commit 時，AI 一次呼叫就同時回傳重複檢查與驗收條件；
  不新增任何東西；讀不到（沒有 commit、GitHub 上找不到、專案沒連結）、AI 失敗、次數用完都不是錯誤
- `POST /sprints/{id}/tasks`：使用者收下的條件放進 `acceptanceCriteria`，並用 `aiAddedCriteria` 標示「AI 新增」，
  標示存進資料庫（task_acceptance_items.ai_added），`GET /tasks` 回傳 `aiAddedCriteria`
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.integrations.github import client as gh
from app.main import app
from app.models import Project as ProjectRow
from app.models import Task as TaskRow
from app.models import TaskAcceptanceItem
from app.services import ai_limits, new_task_branch
from tests.db.test_branch_check_db import BRANCH, FakeBranchLlm, _setup, fake, llm  # noqa: F401
from tests.db.test_branch_task_db import FakeDraftLlm, _sprint_id, draft  # noqa: F401
from tests.db.test_github_sync import FakeGitHub, _count

client = TestClient(app)

NEW_BRANCH = "feat/login-flow"  # 沒有任何任務使用、名稱也不像任務編號


@pytest.fixture
def compare_calls(monkeypatch: pytest.MonkeyPatch, fake: FakeGitHub) -> Iterator[list[str]]:
    """記錄讀了哪些 branch（讀 GitHub 的次數）"""
    calls: list[str] = []
    original = gh.branch_compare

    def counting(token: str, repo: str, base: str, head: str):
        calls.append(head)
        return original(token, repo, base, head)

    monkeypatch.setattr(gh, "branch_compare", counting)
    yield calls


def check(headers: dict, sprint: int, **over):
    body = {"title": "補上登入流程的錯誤訊息", "domain": "FE", "storyPoints": 2, "branch": NEW_BRANCH, **over}
    return client.post(f"/api/sprints/{sprint}/tasks/check", headers=headers, json=body)


def add(headers: dict, sprint: int, **over):
    body = {"title": "補上登入流程的錯誤訊息", "domain": "FE", "storyPoints": 2, **over}
    return client.post(f"/api/sprints/{sprint}/tasks", headers=headers, json=body)


# ---------- 新增前檢查：依 branch 整理條件 ----------


def test_check_with_a_branch_returns_criteria_and_creates_nothing(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm, compare_calls: list[str]
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    sprint = _sprint_id(lh)
    fake.branches[NEW_BRANCH] = fake.branches[BRANCH]
    draft.overlap = draft.overlap.model_copy(update={"suggested_criteria": ["登入失敗時顯示錯誤訊息", "  "]})
    before = _count(db, TaskRow)

    res = check(mh, sprint, acceptanceCriteria=["我自己寫的條件"])

    assert res.status_code == 200, res.json()
    out = res.json()
    assert out["checked"] is True and out["suggestedCriteria"] == ["登入失敗時顯示錯誤訊息"]
    assert out["branchNote"] == ""
    assert compare_calls == [NEW_BRANCH]  # 讀了一次 GitHub
    assert draft.calls == 1  # 同一次 AI 呼叫同時做重複檢查與整理條件
    user = draft.users[0]
    assert "<branch>" in user and "frontend/src/Login.tsx" in user and "feat: 登入頁面" in user
    assert "我自己寫的條件" in user and "<sprint_tasks>" in user
    assert _count(db, TaskRow) == before  # 只是檢查，沒有新增、也沒有修改任務
    assert db.scalars(select(TaskAcceptanceItem)).all() == []


def test_check_without_a_branch_does_not_read_github(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm, compare_calls: list[str]
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    out = check(mh, _sprint_id(lh), branch=None).json()
    assert out["checked"] is True and out["suggestedCriteria"] == [] and out["branchNote"] == ""
    assert compare_calls == [] and "<branch>" not in draft.users[0]


def test_ai_criteria_are_ignored_when_the_branch_could_not_be_read(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm, compare_calls: list[str]
) -> None:
    """branch 還沒有 commit：沒有 `<branch>`，AI 就算回了條件也不採用，說明原因"""
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    draft.overlap = draft.overlap.model_copy(update={"suggested_criteria": ["編造的條件"]})
    out = check(mh, _sprint_id(lh)).json()  # NEW_BRANCH 在 fake 裡沒有 commit
    assert compare_calls == [NEW_BRANCH]
    assert out["checked"] is True and out["suggestedCriteria"] == []
    assert out["branchNote"] == new_task_branch.NO_COMMITS_NOTE
    assert "<branch>" not in draft.users[0]


def test_branch_not_found_on_github_is_a_note_not_an_error(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)

    def not_found(*_a, **_k):
        raise ApiError("GitHub 上找不到", status=404, code="GITHUB_NOT_FOUND")

    monkeypatch.setattr(gh, "branch_compare", not_found)
    res = check(mh, _sprint_id(lh))
    assert res.status_code == 200
    assert res.json()["suggestedCriteria"] == [] and res.json()["branchNote"] == new_task_branch.NOT_FOUND_NOTE
    assert res.json()["checked"] is True  # 重複檢查照常進行


def test_github_read_failure_is_a_note_not_an_error(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)

    def broken(*_a, **_k):
        raise RuntimeError("GitHub 掛了")

    monkeypatch.setattr(gh, "branch_compare", broken)
    res = check(mh, _sprint_id(lh))
    assert res.status_code == 200 and res.json()["branchNote"] == new_task_branch.READ_FAILED_NOTE


def test_unlinked_project_gets_a_note_and_never_reads_github(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm, compare_calls: list[str]
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    db.execute(update(ProjectRow).values(git_integration=False))
    db.commit()
    res = check(mh, _sprint_id(lh))
    assert res.status_code == 200
    assert res.json()["suggestedCriteria"] == [] and res.json()["branchNote"] == new_task_branch.NOT_LINKED_NOTE
    assert compare_calls == []


def test_ai_failure_still_lets_the_user_add(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    sprint = _sprint_id(lh)
    fake.branches[NEW_BRANCH] = fake.branches[BRANCH]
    draft.error = RuntimeError("AI 掛了")
    out = check(mh, sprint).json()
    assert out["checked"] is False and out["suggestedCriteria"] == []
    assert "沒有依 branch 整理驗收條件" in out["branchNote"]
    assert add(mh, sprint, branch=NEW_BRANCH).status_code == 200


def test_rate_limit_skips_the_github_read_and_the_ai_but_not_adding(
    db: Session,
    fake: FakeGitHub,
    llm: FakeBranchLlm,
    draft: FakeDraftLlm,
    compare_calls: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    sprint = _sprint_id(lh)
    fake.branches[NEW_BRANCH] = fake.branches[BRANCH]
    monkeypatch.setattr(ai_limits.ai_limiter, "limit", 0)
    res = check(mh, sprint)
    assert res.status_code == 200  # 不是錯誤
    out = res.json()
    assert out["checked"] is False and "每分鐘最多 10 次" in out["summary"]
    assert out["suggestedCriteria"] == [] and out["branchNote"] == new_task_branch.LIMIT_NOTE
    assert compare_calls == [] and draft.calls == 0  # 沒有讀 GitHub、沒有呼叫 AI
    assert add(mh, sprint, branch=NEW_BRANCH).status_code == 200


def test_invalid_branch_is_rejected_by_the_check_without_using_the_quota(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm, compare_calls: list[str]
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    res = check(mh, _sprint_id(lh), branch="feat/a b")
    assert res.status_code == 422
    assert compare_calls == [] and draft.calls == 0


# ---------- 新增：收下 AI 整理的條件 ----------


def test_add_persists_the_ai_added_marks(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    sprint = _sprint_id(lh)
    res = add(
        mh,
        sprint,
        branch=NEW_BRANCH,
        acceptanceCriteria=["我自己寫的條件", "登入失敗時顯示錯誤訊息", "登入成功後導向首頁"],
        aiAddedCriteria=["登入失敗時顯示錯誤訊息", "登入成功後導向首頁"],
    )
    assert res.status_code == 200, res.json()
    task = res.json()
    assert task["acceptanceCriteria"] == ["我自己寫的條件", "登入失敗時顯示錯誤訊息", "登入成功後導向首頁"]
    assert task["aiAddedCriteria"] == ["登入失敗時顯示錯誤訊息", "登入成功後導向首頁"]
    assert task["branch"] == NEW_BRANCH

    # 存進資料庫：重新載入還在（GET /tasks），資料列的 ai_added 是 true
    listed = {t["id"]: t for t in client.get("/api/tasks", headers=mh).json()}[task["id"]]
    assert listed["aiAddedCriteria"] == ["登入失敗時顯示錯誤訊息", "登入成功後導向首頁"]
    db.expire_all()
    row = db.scalar(select(TaskRow).where(TaskRow.code == task["id"]))
    assert row is not None
    marks = {
        r.position: r.ai_added
        for r in db.scalars(select(TaskAcceptanceItem).where(TaskAcceptanceItem.task_id == row.id))
    }
    assert marks == {1: True, 2: True}  # 自己寫的那一條沒有資料列（沒有標示、也沒有 AI 判斷）
    # 標示不等於 AI 已經檢查過：沒有判斷結果
    assert all(i["ai"] is None for i in listed["acceptanceItems"] if i)


def test_add_rejects_ai_added_text_that_is_not_a_criterion_and_creates_nothing(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    before = _count(db, TaskRow)
    res = add(mh, _sprint_id(lh), acceptanceCriteria=["條件甲"], aiAddedCriteria=["不在裡面的條件"])
    assert res.status_code == 422 and res.json()["code"] == "VALIDATION_ERROR"
    assert _count(db, TaskRow) == before


def test_add_without_ai_added_marks_nothing_and_keeps_the_default_criteria(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    task = add(mh, _sprint_id(lh)).json()
    assert task["aiAddedCriteria"] == [] and task["acceptanceCriteria"][0] == "成果與會議決議一致"
    assert db.scalars(select(TaskAcceptanceItem)).all() == []


def test_adding_with_ai_added_criteria_keeps_the_task_in_the_sprint_flow(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    """標示「AI 新增」的任務，之後修改驗收條件、GitHub 同步與一般任務一樣"""
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    sprint = _sprint_id(lh)
    fake.branches[NEW_BRANCH] = fake.branches[BRANCH]
    task = add(
        mh,
        sprint,
        branch=NEW_BRANCH,
        acceptanceCriteria=["登入失敗時顯示錯誤訊息"],
        aiAddedCriteria=["登入失敗時顯示錯誤訊息"],
    ).json()
    # 成員直接改這一條：標示仍然留著（記錄的是這一條曾經由 AI 新增），其他條件不受影響
    changed = client.post(
        f"/api/tasks/{task['id']}/criteria/changes",
        headers=mh,
        json={"op": "add", "text": "另一條由成員新增的條件"},
    )
    assert changed.status_code == 200, changed.json()
    after = {t["id"]: t for t in client.get("/api/tasks", headers=mh).json()}[task["id"]]
    assert after["aiAddedCriteria"] == ["登入失敗時顯示錯誤訊息"]
    assert client.post("/api/github/sync", headers=lh).status_code == 200  # 同步照常進行
