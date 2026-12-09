"""新 branch 的 AI 檢查（同步發現 → 背景請 AI 檢查 → 依規則套用），GitHub 與 AI 都用假的。

重點：只自動檢查一次、不改 GitHub 上的 branch 名稱（任務記錄 branch 後照常追蹤）、
只改作者自己的任務、AI 失敗時重試有上限。
"""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai.schemas import LlmBranchMatch
from app.core.config import get_settings
from app.core.errors import ApiError
from app.integrations.github import client as gh
from app.main import app
from app.models import GithubBranchCheck, GithubCommit, TaskAcceptanceItem
from app.models import Sprint as SprintRow
from app.models import Task as TaskRow
from app.services import branch_check
from tests.auth_helpers import use_fake_supabase
from tests.db.test_github_sync import T0, FakeGitHub, _commit, _count, _get, _linked_project, _pr, _state, _sync, _task

client = TestClient(app)

BRANCH = "feat/login-page"
"""成員自己開的 branch：名稱不符合 feat/S221-xxx"""


class FakeBranchLlm:
    def __init__(self) -> None:
        self.calls = 0
        self.users: list[str] = []
        self.result = LlmBranchMatch(
            verdict="unclear", task_id=None, new_criteria=[], conflict_task_ids=[], reason="看不出來"
        )
        self.error: Exception | None = None

    def generate_json(self, *, system: str, user: str, schema: type) -> LlmBranchMatch:
        self.calls += 1
        self.users.append(user)
        if self.error is not None:
            raise self.error
        return self.result

    def generate_text(self, *, system: str, user: str) -> str:
        return ""


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGitHub]:
    use_fake_supabase(monkeypatch)
    fake = FakeGitHub()
    for name in ("installation_token", "list_branches", "branch_commits", "list_pull_requests", "pull_request_detail"):
        monkeypatch.setattr(gh, name, getattr(fake, name))
    monkeypatch.setattr(
        gh,
        "branch_compare",
        lambda _t, _r, base, head: (fake.branches.get(head, []), ["frontend/src/Login.tsx", "backend/app/auth.py"]),
    )
    yield fake
    get_settings.cache_clear()


@pytest.fixture
def llm(monkeypatch: pytest.MonkeyPatch) -> FakeBranchLlm:
    llm = FakeBranchLlm()
    monkeypatch.setattr(branch_check, "get_llm", lambda: llm)
    return llm


def _activate_sprint(db: Session) -> None:
    db.execute(update(SprintRow).values(status="active"))
    db.commit()


def _login_commit(sha: str, author: str = "octocat"):  # octocat：Leader 的 GitHub 帳號
    import dataclasses

    return dataclasses.replace(_commit(sha, T0), author_login=author, message="feat: 登入頁面")


def _setup(db: Session, fake: FakeGitHub, *, author: str = "octocat"):
    """Sprint 進行中；Leader 與成員各有一個進行中的任務；有一個 Leader 開的新 branch（名稱對不上任務）"""
    lh, mh, pid, leader, member = _linked_project(db)
    code = _task(db, lh, leader, state="IN_PROGRESS")  # 建立任務要在 Sprint 規劃中；之後才啟動 Sprint
    other = _task(db, lh, member, state="IN_PROGRESS")  # 成員的任務
    _activate_sprint(db)
    fake.branches[BRANCH] = [_login_commit("n1", author)]
    return lh, mh, pid, leader, member, code, other


def _checks(db: Session) -> list[GithubBranchCheck]:
    db.expire_all()
    return list(db.scalars(select(GithubBranchCheck).order_by(GithubBranchCheck.created_at)))


# ---------- 發現 ----------


def test_sync_records_each_unmapped_branch_once(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    _lh, _mh, pid, *_ = _setup(db, fake)
    fake.branches["dependabot/npm/x"] = [_login_commit("d1")]  # 機器人的 branch 不檢查
    first = _sync(db, pid)
    assert first.new_branches == [BRANCH]
    row = _checks(db)[0]
    assert (row.branch, row.status, row.head_sha) == (BRANCH, "pending", "n1")
    second = _sync(db, pid)
    assert second.new_branches == []
    assert _count(db, GithubBranchCheck) == 1


def test_branches_whose_last_pr_is_merged_are_not_recorded(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    """第一次同步時 repo 裡一堆已經完成（PR 已合併）的舊 branch：不記錄、不請 AI 檢查；還開著 PR 的 branch 照常記錄"""
    from dataclasses import replace

    _lh, _mh, pid, *_ = _setup(db, fake)
    merged_at = T0
    fake.branches["feat/old-login"] = [_login_commit("o1")]
    fake.branches["feat/still-open"] = [_login_commit("p1")]
    fake.prs = [
        replace(_pr(50, "feat/old-login"), state="merged", merged_at=merged_at, closed_at=merged_at),
        _pr(51, "feat/still-open"),
    ]
    result = _sync(db, pid)
    assert sorted(result.new_branches) == sorted([BRANCH, "feat/still-open"])
    assert {r.branch for r in _checks(db)} == {BRANCH, "feat/still-open"}
    # 之後再同步也不會補記
    assert _sync(db, pid).new_branches == []
    assert "feat/old-login" not in {r.branch for r in _checks(db)}


def test_mapped_branches_and_default_branch_are_not_recorded(db: Session, fake: FakeGitHub) -> None:
    _lh, _mh, pid, _leader, _member, code, _other = _setup(db, fake)
    fake.branches.pop(BRANCH)
    fake.branches[f"feat/S{code.removeprefix('S-')}-login"] = [_login_commit("c1")]
    _sync(db, pid)
    assert _count(db, GithubBranchCheck) == 0


# ---------- 任務記錄的 branch：不改名稱也追蹤得到 ----------


def test_task_with_an_explicit_branch_is_tracked(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader, state="TODO")
    db.execute(update(TaskRow).where(TaskRow.code == code).values(branch=BRANCH))
    db.commit()
    fake.branches[BRANCH] = [_login_commit("n1")]
    result = _sync(db, pid)
    assert _state(db, code) == "IN_PROGRESS"  # 有 commit → 進行中，和 feat/S221-xxx 的 branch 一樣
    assert result.new_branches == []
    assert db.scalar(select(GithubCommit.task_code).where(GithubCommit.branch == BRANCH)) == code


def test_explicit_branch_takes_priority_over_the_name_pattern(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, pid, leader, _member = _linked_project(db)
    a = _task(db, lh, leader, state="TODO")
    b = _task(db, lh, leader, state="TODO")
    # b 的 branch 名稱長得像 a 的格式，但 b 明確記錄了這個 branch
    odd = f"feat/S{a.removeprefix('S-')}-something"
    db.execute(update(TaskRow).where(TaskRow.code == b).values(branch=odd))
    db.commit()
    fake.branches[odd] = [_login_commit("n1")]
    _sync(db, pid)
    assert (_state(db, a), _state(db, b)) == ("TODO", "IN_PROGRESS")


# ---------- AI 檢查 ----------


def test_same_as_own_task_links_the_branch_and_it_is_tracked_afterwards(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm
) -> None:
    lh, _mh, pid, leader, _member, code, _other = _setup(db, fake)
    llm.result = LlmBranchMatch(
        verdict="same_as_task", task_id=code, new_criteria=[], conflict_task_ids=[], reason="登入頁面就是這個任務"
    )
    res = client.post("/api/github/sync", headers=lh)
    assert res.status_code == 200 and res.json()["newBranches"] == [BRANCH]
    assert llm.calls == 1
    row = _checks(db)[0]
    assert (row.status, row.ai_verdict, row.attempts) == ("linked", "same_as_task", 0)
    assert row.author_login == "octocat" and str(row.author_member_id) == leader
    assert db.scalar(select(TaskRow.branch).where(TaskRow.code == code)) == BRANCH
    # prompt 裡有 branch、commit 與作者自己的任務，沒有別的 branch 的內容
    assert BRANCH in llm.users[0] and "feat: 登入頁面" in llm.users[0] and code in llm.users[0]

    # 再同步：這個 branch 現在對應到任務了，commit 照常記錄，不會再檢查一次
    client.post("/api/github/sync", headers=lh)
    assert llm.calls == 1 and _count(db, GithubBranchCheck) == 1
    assert _state(db, code) == "IN_PROGRESS"


def test_new_scope_adds_a_flagged_criterion_to_the_authors_task(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm
) -> None:
    lh, _mh, pid, _leader, _member, code, _other = _setup(db, fake)
    llm.result = LlmBranchMatch(
        verdict="new_scope", task_id=code, new_criteria=["支援忘記密碼"], conflict_task_ids=[], reason="任務沒提到"
    )
    client.post("/api/github/sync", headers=lh)
    row = _checks(db)[0]
    assert (row.status, row.added_criteria) == ("criteria_added", ["支援忘記密碼"])
    task = _get(lh, code)
    assert task["acceptanceCriteria"][-1] == "支援忘記密碼"
    assert task["aiAddedCriteria"] == ["支援忘記密碼"]  # 畫面據此標示「AI 新增」
    # 存在資料庫、重新載入後仍然標示；修改紀錄看得到來源
    stored = db.scalars(select(TaskAcceptanceItem).where(TaskAcceptanceItem.ai_added.is_(True))).all()
    assert len(stored) == 1 and stored[0].position == len(task["acceptanceCriteria"]) - 1
    history = client.get(f"/api/tasks/{code}/criteria/changes", headers=lh).json()
    assert history[0]["newText"] == "支援忘記密碼" and history[0]["reason"].startswith("[AI 分支檢查]")


def test_someone_elses_task_is_never_modified(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    lh, _mh, pid, leader, member, code, other = _setup(db, fake)  # other：成員的任務，作者是 Leader
    before = db.scalar(select(TaskRow.branch).where(TaskRow.code == other))
    llm.result = LlmBranchMatch(
        verdict="same_as_task", task_id=other, new_criteria=[], conflict_task_ids=[], reason="像是他的工作"
    )
    client.post("/api/github/sync", headers=lh)
    row = _checks(db)[0]
    assert (row.status, row.ai_verdict) == ("needs_attention", "same_as_task")
    assert db.scalar(select(TaskRow.branch).where(TaskRow.code == other)) == before
    notes = client.get("/api/notifications", headers=_member_headers(lh)).json()
    assert any(n["taskId"] == other for n in notes)  # 負責人收到通知


def _member_headers(leader_headers: dict[str, str]) -> dict[str, str]:
    from tests.auth_helpers import bearer
    from tests.db.test_github_sync import MEMBER

    return {**bearer(MEMBER), "X-Project-Id": leader_headers["X-Project-Id"]}


def test_conflict_only_warns(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    lh, _mh, pid, leader, member, code, other = _setup(db, fake)
    llm.result = LlmBranchMatch(
        verdict="conflict", task_id=None, new_criteria=[], conflict_task_ids=[other], reason="同一個登入頁"
    )
    client.post("/api/github/sync", headers=lh)
    row = _checks(db)[0]
    assert (row.status, row.conflict_task_ids) == ("conflict", [other])


def test_unknown_author_changes_nothing(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    lh, _mh, pid, _leader, _member, code, _other = _setup(db, fake, author="stranger")
    llm.result = LlmBranchMatch(
        verdict="new_scope", task_id=code, new_criteria=["新條件"], conflict_task_ids=[], reason="新範圍"
    )
    client.post("/api/github/sync", headers=lh)
    row = _checks(db)[0]
    assert (row.status, row.author_member_id) == ("unassigned", None)
    assert _get(lh, code)["aiAddedCriteria"] == []


def test_branch_without_commits_waits_and_does_not_call_ai(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    lh, _mh, pid, *_ = _setup(db, fake)
    fake.branches[BRANCH] = []  # 剛開的 branch，還沒有自己的 commit
    client.post("/api/github/sync", headers=lh)
    row = _checks(db)[0]
    assert (row.status, llm.calls) == ("pending", 0)
    assert row.checked_at is not None  # 記下檢查過的時間，輪到其他 branch


def test_old_branch_is_skipped_without_calling_ai(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    import dataclasses
    from datetime import timedelta

    lh, _mh, pid, *_ = _setup(db, fake)
    fake.branches[BRANCH] = [dataclasses.replace(_login_commit("old"), committed_at=T0 - timedelta(days=60))]
    client.post("/api/github/sync", headers=lh)
    row = _checks(db)[0]
    assert (row.status, llm.calls) == ("unclear", 0) and "30" in row.reason


def test_at_most_three_branches_per_run(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    lh, _mh, pid, *_ = _setup(db, fake)
    for i in range(5):
        fake.branches[f"feat/extra-{i}"] = [_login_commit(f"e{i}")]
    client.post("/api/github/sync", headers=lh)
    assert llm.calls == 3
    assert sorted(r.status for r in _checks(db)).count("pending") == 3  # 6 個 branch，3 個檢查完，3 個等下一次
    client.post("/api/github/sync", headers=lh)
    assert llm.calls == 6


# ---------- 失敗與重試 ----------


def test_ai_failure_is_recorded_and_retried_with_a_cap(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    lh, _mh, pid, *_ = _setup(db, fake)
    llm.error = ApiError("AI 服務暫時無法使用", status=502, code="AI_UNAVAILABLE")
    res = client.post("/api/github/sync", headers=lh)
    assert res.status_code == 200  # 失敗不影響同步
    row = _checks(db)[0]
    assert (row.status, row.attempts) == ("failed", 1) and "暫時無法使用" in row.reason
    for _ in range(5):
        client.post("/api/github/sync", headers=lh)
    assert _checks(db)[0].attempts == branch_check.MAX_ATTEMPTS  # 到上限就不再自動重試
    assert llm.calls == branch_check.MAX_ATTEMPTS


def test_without_an_llm_the_branch_stays_pending(
    db: Session, fake: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_key() -> None:
        raise ApiError("AI 沒有設定", status=503, code="AI_NOT_CONFIGURED")

    monkeypatch.setattr(branch_check, "get_llm", no_key)
    lh, _mh, pid, *_ = _setup(db, fake)
    assert client.post("/api/github/sync", headers=lh).status_code == 200
    assert _checks(db)[0].status == "pending"


# ---------- API ----------


def test_list_and_recheck_api(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    lh, mh, pid, _leader, _member, code, _other = _setup(db, fake)
    client.post("/api/github/sync", headers=lh)  # unclear
    listed = client.get("/api/github/branch-checks", headers=mh).json()  # 任何成員都能看
    assert len(listed) == 1
    item = listed[0]
    assert set(item) == {
        "id", "branch", "branchUrl", "authorLogin", "authorMemberId", "prNumber", "prTitle", "status",
        "matchedTaskId", "addedCriteria", "conflictTaskIds", "reason", "checkedAt", "createdAt",
    }  # fmt: skip
    assert item["branch"] == BRANCH and item["branchUrl"] == f"https://github.com/octocat/Taskline/tree/{BRANCH}"
    assert item["status"] == "unclear" and item["checkedAt"] is not None

    llm.result = LlmBranchMatch(
        verdict="same_as_task", task_id=code, new_criteria=[], conflict_task_ids=[], reason="就是這個任務"
    )
    # 任何成員都能重新檢查；規則照舊：只改作者（octocat，對應 Leader）自己的任務
    res = client.post(f"/api/github/branch-checks/{item['id']}/recheck", headers=mh)
    assert res.status_code == 200, res.json()
    body = res.json()
    assert (body["status"], body["matchedTaskId"]) == ("linked", code)
    assert llm.calls == 2


def test_recheck_unknown_or_foreign_id_is_404(db: Session, fake: FakeGitHub, llm: FakeBranchLlm) -> None:
    lh, *_ = _setup(db, fake)
    assert client.post(f"/api/github/branch-checks/{uuid.uuid4()}/recheck", headers=lh).status_code == 404
    assert client.post("/api/github/branch-checks/not-a-uuid/recheck", headers=lh).status_code == 404


def test_requires_login() -> None:
    assert client.get("/api/github/branch-checks").status_code in (401, 403)
