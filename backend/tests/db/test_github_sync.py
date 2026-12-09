"""同步 GitHub 的 branch、commit、PR，並依結果決定任務狀態（app/services/github_sync.py）。

GitHub API 以假資料取代（monkeypatch app.integrations.github.client），不會連到 GitHub。
"""

import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError
from app.integrations.github import client as gh
from app.main import app
from app.models import GithubCommit, GithubInstallation, GithubPullRequest, Notification, Project, ProjectMember
from app.models import Task as TaskRow
from app.repo import db_store
from app.services import github_sync
from tests.auth_helpers import bearer, make_token, use_fake_supabase

client = TestClient(app)

LEADER = make_token()
MEMBER = make_token(sub="5f0c6a8e-1d2b-4c3a-9e8f-000000000999", github_id=2002, login="hubot")
REPO_ID = 11
T0 = datetime.now(UTC) - timedelta(days=3)


def _commit(sha: str, at: datetime) -> gh.Commit:
    return gh.Commit(
        sha=sha,
        message=f"feat: {sha}",
        author_name="Amy",
        author_login="amy",
        author_github_id=42,
        url=f"https://github.com/octocat/Taskline/commit/{sha}",
        committed_at=at,
    )


def _pr(number: int, branch: str, **over: object) -> gh.PullRequest:
    pr = gh.PullRequest(
        github_id=9000 + number,
        number=number,
        title=f"PR {number}",
        body="實作登入",
        url=f"https://github.com/octocat/Taskline/pull/{number}",
        author_login="amy",
        author_github_id=42,
        head_branch=branch,
        base_branch="main",
        head_sha="h1",
        state="open",
        draft=False,
        requested_reviewers=[],
        opened_at=T0,
        merged_at=None,
        closed_at=None,
        merge_commit_sha=None,
        updated_at=T0,
    )
    return replace(pr, **over)  # type: ignore[arg-type]


class FakeGitHub:
    def __init__(self) -> None:
        self.branches: dict[str, list[gh.Commit]] = {}
        self.prs: list[gh.PullRequest] = []
        self.checks = "passed"
        self.review = "none"
        self.compare_calls: list[str] = []
        self.detail_calls: list[int] = []

    def installation_token(self, _installation_id: int) -> str:
        return "ghs_test"

    def list_branches(self, _token: str, _repo: str) -> list[gh.Branch]:
        branches = [gh.Branch(name="main", sha="m0")]
        return branches + [gh.Branch(name=n, sha=c[0].sha if c else "m0") for n, c in self.branches.items()]

    def branch_commits(self, _token: str, _repo: str, base: str, head: str) -> list[gh.Commit]:
        assert base == "main"
        self.compare_calls.append(head)
        return self.branches[head]

    def list_pull_requests(self, _token: str, _repo: str) -> list[gh.PullRequest]:
        return self.prs

    def pull_request_detail(self, _token: str, _repo: str, pr: gh.PullRequest) -> gh.PullRequestDetail:
        self.detail_calls.append(pr.number)
        return gh.PullRequestDetail(
            additions=12,
            deletions=3,
            changed_files=["backend/app/auth.py"],
            merged_by_login="bob" if pr.state == "merged" else None,
            merged_by_github_id=2002 if pr.state == "merged" else None,
            review_state=self.review,
            checks_state=self.checks,
        )


@pytest.fixture(autouse=True)
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGitHub]:
    use_fake_supabase(monkeypatch)
    fake = FakeGitHub()
    for name in ("installation_token", "list_branches", "branch_commits", "list_pull_requests", "pull_request_detail"):
        monkeypatch.setattr(gh, name, getattr(fake, name))
    yield fake
    get_settings.cache_clear()


# ---------- 準備資料 ----------


def _linked_project(db: Session) -> tuple[dict[str, str], dict[str, str], uuid.UUID, str, str]:
    """已連結 repo 的專案、Sprint 1 與第二位成員；回傳（Leader 標頭, 成員標頭, 專案 id, Leader id, 成員 id）"""
    pid = client.post("/api/projects", headers=bearer(LEADER), json={"name": "Taskline", "prefix": "TL"}).json()["id"]
    project = db.get(Project, uuid.UUID(pid))
    assert project is not None
    project.git_integration = True
    project.github_link_status = "linked"
    project.github_repo_id = REPO_ID
    project.github_repo_full_name = "octocat/Taskline"
    project.github_default_branch = "main"
    db.add(
        GithubInstallation(
            installation_id=777,
            account_id=1001,
            account_login="octocat",
            account_type="User",
            repository_selection="selected",
        )
    )
    db.flush()
    project.github_installation_id = 777
    member_id = client.get("/api/me", headers=bearer(MEMBER)).json()["id"]
    db.add(
        ProjectMember(project_id=project.id, member_id=uuid.UUID(member_id), role="Member", joined_at=datetime.now(UTC))
    )
    db.commit()
    lh = {**bearer(LEADER), "X-Project-Id": pid}
    mh = {**bearer(MEMBER), "X-Project-Id": pid}
    leader_id = client.get("/api/me", headers=lh).json()["id"]
    res = client.post(
        "/api/sprints",
        headers=lh,
        json={
            "name": "Sprint 1",
            "startDate": "2026-12-01",
            "endDate": "2026-12-14",
            "goal": "完成登入",
            "capacity": {leader_id: 20, member_id: 20},
            "minutes": "討論登入。",
            "docs": [],
        },
    )
    assert res.status_code == 200, res.json()
    return lh, mh, project.id, leader_id, member_id


def _task(db: Session, h: dict[str, str], assignee: str, *, state: str = "TODO", policy: dict | None = None) -> str:
    """建立任務並直接設定狀態（略過派工與 Sprint 啟動），回傳任務編號"""
    body = {
        "title": "實作登入",
        "domain": "BE",
        "storyPoints": 3,
        "storyPointsReason": "",
        "assigneeId": assignee,
        "acceptanceCriteria": ["可以用 GitHub 登入"],
        "policy": policy or {"mode": "pool", "targets": [], "rule": "any"},
        "source": "",
    }
    res = client.post("/api/tasks", headers=h, json=body)
    assert res.status_code == 200, res.json()
    code = res.json()["id"]
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    assert row is not None
    row.state = state
    row.deliverables = ["登入 API"]
    db.commit()
    return code


def _branch(code: str) -> str:
    return f"feat/S{code.removeprefix('S-')}-login"


def _sync(db: Session, project_id: uuid.UUID) -> github_sync.SyncResult:
    """和 POST /github/sync 相同：載入專案資料、同步、寫回"""
    store, snap = db_store.load(db, project_id, lock=True)
    result = github_sync.sync_project(db, store, project_id)
    db_store.save(db, store, snap)
    db.commit()
    return result


def _state(db: Session, code: str) -> str:
    return db.scalar(select(TaskRow.state).where(TaskRow.code == code))  # type: ignore[return-value]


def _get(h: dict[str, str], code: str) -> dict:
    return next(t for t in client.get("/api/tasks", headers=h).json() if t["id"] == code)


def _count(db: Session, model, *where) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where)) or 0


# ---------- commit ----------


def test_commit_on_branch_moves_todo_to_in_progress(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader)
    fake.branches[_branch(code)] = [_commit("c2", T0 + timedelta(hours=1)), _commit("c1", T0)]
    fake.branches["docs/readme"] = [_commit("d1", T0)]  # 不符合命名規則：略過

    result = _sync(db, pid)
    assert _state(db, code) == "IN_PROGRESS"
    assert [(t.task_id, t.from_state, t.to_state) for t in result.transitions] == [(code, "TODO", "IN_PROGRESS")]
    assert (result.branches, result.commits) == (1, 2)
    rows = db.scalars(select(GithubCommit).order_by(GithubCommit.committed_at)).all()
    assert [r.sha for r in rows] == ["c1", "c2"]
    assert all(r.task_code == code and r.branch == _branch(code) and r.task_id is not None for r in rows)
    assert db.get(Project, pid).github_last_synced_at is not None  # type: ignore[union-attr]

    # 再同步一次：branch 沒有變動，不再呼叫 compare，結果相同
    again = _sync(db, pid)
    assert fake.compare_calls == [_branch(code)]
    assert (again.commits, again.transitions) == (0, [])
    assert _count(db, GithubCommit) == 2


def test_force_push_removes_commits_no_longer_on_branch(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader, state="IN_PROGRESS")
    fake.branches[_branch(code)] = [_commit("c2", T0 + timedelta(hours=1)), _commit("c1", T0)]
    _sync(db, pid)
    fake.branches[_branch(code)] = [_commit("c3", T0 + timedelta(hours=2)), _commit("c1", T0)]
    _sync(db, pid)
    assert sorted(db.scalars(select(GithubCommit.sha))) == ["c1", "c3"]


def test_planning_and_deferred_tasks_are_not_moved(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, pid, leader, _member = _linked_project(db)
    assigned = _task(db, lh, leader, state="ASSIGNED")
    deferred = _task(db, lh, leader, state="DEFERRED")
    for code in (assigned, deferred):
        fake.branches[_branch(code)] = [_commit(f"c-{code}", T0)]
    result = _sync(db, pid)
    assert (_state(db, assigned), _state(db, deferred)) == ("ASSIGNED", "DEFERRED")
    assert result.transitions == []
    assert _count(db, GithubCommit) == 2  # commit 仍然記錄


# ---------- PR ----------


def test_open_pr_fills_delivery_and_moves_to_in_review(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, pid, leader, member = _linked_project(db)
    code = _task(db, lh, leader)
    fake.branches[_branch(code)] = [_commit("c1", T0)]
    fake.prs = [_pr(33, _branch(code)), _pr(34, "docs/readme")]

    result = _sync(db, pid)
    assert [(t.from_state, t.to_state) for t in result.transitions] == [("TODO", "IN_REVIEW")]
    assert result.pull_requests == 1
    assert fake.detail_calls == [33]  # 沒有對應到任務的 PR 不讀取細節
    assert _count(db, GithubPullRequest) == 2

    task = _get(lh, code)
    assert task["state"] == "IN_REVIEW"
    assert task["delivery"]["prUrl"] == "https://github.com/octocat/Taskline/pull/33"
    assert task["delivery"]["auto"] is True
    assert task["delivery"]["testNote"] == "CI 通過"
    assert task["delivery"]["deliverables"] == [{"text": "登入 API", "provided": False}]
    pr = task["pr"]
    assert (pr["number"], pr["status"], pr["tests"], pr["changedFiles"], pr["summary"]) == (
        33,
        "open",
        "passed",
        ["backend/app/auth.py"],
        "實作登入",
    )
    assert (pr["additions"], pr["deletions"], pr["headBranch"]) == (12, 3, _branch(code))
    # 審查在 GitHub 上進行：不再通知其他成員來看板審查；負責人收到狀態移動的通知
    assert _count(db, Notification, Notification.recipient_member_id == uuid.UUID(member)) == 0
    assert (
        _count(db, Notification, Notification.recipient_member_id == uuid.UUID(leader), Notification.type == "info")
        == 1
    )

    # 再同步一次：PR 沒有更新，不重新讀取細節，也不重複送審
    again = _sync(db, pid)
    assert (fake.detail_calls, again.transitions) == ([33], [])


def test_draft_pr_is_not_submitted(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader, state="IN_PROGRESS")
    fake.prs = [_pr(33, _branch(code), draft=True)]
    _sync(db, pid)
    assert _state(db, code) == "IN_PROGRESS"


def test_state_follows_github_in_both_directions(db: Session, fake: FakeGitHub) -> None:
    """GitHub 上要求修改 → 退回 In Progress；PR 關閉沒合併、branch 被清空 → 繼續往回"""
    lh, _mh, pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader)
    fake.branches[_branch(code)] = [_commit("c1", T0)]
    fake.prs = [_pr(33, _branch(code))]
    _sync(db, pid)
    assert _state(db, code) == "IN_REVIEW"

    # 審查者在 GitHub 上要求修改：退回 In Progress，負責人收到通知
    fake.review = "changes_requested"
    fake.prs = [_pr(33, _branch(code), updated_at=T0 + timedelta(minutes=5))]
    result = _sync(db, pid)
    assert [(t.from_state, t.to_state) for t in result.transitions] == [("IN_REVIEW", "IN_PROGRESS")]
    assert _state(db, code) == "IN_PROGRESS"
    assert _count(db, Notification, Notification.text.like("%被要求修改%")) == 1

    # 修改後審查者核准：回到 In Review
    fake.review = "approved"
    fake.prs = [_pr(33, _branch(code), head_sha="h2", updated_at=T0 + timedelta(minutes=9))]
    _sync(db, pid)
    assert _state(db, code) == "IN_REVIEW"

    # PR 被關閉（沒合併）：回到 In Progress（branch 上還有 commit）
    closed = T0 + timedelta(minutes=20)
    fake.prs = [_pr(33, _branch(code), state="closed", closed_at=closed, updated_at=closed)]
    _sync(db, pid)
    assert _state(db, code) == "IN_PROGRESS"

    # PR 和 commit 都不在了：回到 To Do
    fake.prs = []
    fake.branches.clear()
    db.execute(GithubCommit.__table__.delete())
    db.commit()
    _sync(db, pid)
    assert _state(db, code) == "TODO"


def test_status_buttons_are_gone(db: Session) -> None:
    """看板上沒有手動改狀態的 API：開始開發、送審、認領、核准、要求修改、補審查"""
    lh, _mh, _pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader, state="IN_REVIEW")
    for url in ("start", "review", "review/claim", "review/approve", "review/request-changes", "review/retroactive"):
        assert client.post(f"/api/tasks/{code}/{url}", headers=lh, json={}).status_code in (404, 405), url
    assert _state(db, code) == "IN_REVIEW"


def test_merged_pr_completes_task_once(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, pid, leader, member = _linked_project(db)
    code = _task(db, lh, leader, state="IN_REVIEW")
    merged_at = T0 + timedelta(days=1)
    fake.prs = [_pr(33, _branch(code), state="merged", merged_at=merged_at, closed_at=merged_at)]

    result = _sync(db, pid)
    assert [(t.from_state, t.to_state) for t in result.transitions] == [("IN_REVIEW", "DONE")]
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    pr = db.scalar(select(GithubPullRequest))
    assert row is not None and pr is not None
    assert (row.state, row.completion_source, row.completed_by_pull_request_id) == ("DONE", "github_merge", pr.id)
    assert row.completed_at == merged_at
    assert pr.completed_task and pr.merged_by_login == "bob"
    task = _get(lh, code)
    assert task["pr"]["status"] == "merged"
    assert task["delivery"]["prUrl"].endswith("/pull/33")

    # 負責人（Leader）收到一則完成通知（不再提醒 Leader 補審查）；重複同步不會再通知
    notices = Notification.type == "info", Notification.recipient_member_id == uuid.UUID(leader)
    assert _count(db, Notification, *notices) == 1
    _sync(db, pid)
    assert _count(db, Notification, *notices) == 1


def test_new_pr_after_completion_moves_task_back_to_in_review(db: Session, fake: FakeGitHub) -> None:
    """完成之後又開出新的 PR：退回 In Review、清掉完成紀錄；新 PR 合併後再完成一次，舊 PR 不會重複觸發"""
    lh, _mh, pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader, state="IN_REVIEW")
    merged_at = T0 + timedelta(days=1)
    old = _pr(33, _branch(code), state="merged", merged_at=merged_at, closed_at=merged_at)
    fake.prs = [old]
    _sync(db, pid)
    assert _state(db, code) == "DONE"

    # 完成之前就開著的 PR 不算：重複同步，仍然是 DONE
    _sync(db, pid)
    assert _state(db, code) == "DONE"

    # 完成之後開出新的 PR → 退回 In Review，完成紀錄清掉
    again = _pr(34, _branch(code), opened_at=merged_at + timedelta(days=1), updated_at=merged_at + timedelta(days=1))
    fake.prs = [old, again]
    result = _sync(db, pid)
    assert [(t.from_state, t.to_state) for t in result.transitions] == [("DONE", "IN_REVIEW")]
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    assert row is not None
    db.refresh(row)
    assert (row.state, row.completed_at, row.completion_source, row.completed_by_pull_request_id) == (
        "IN_REVIEW",
        None,
        None,
        None,
    )
    assert _get(lh, code)["state"] == "IN_REVIEW"
    notices = Notification.type == "info", Notification.recipient_member_id == uuid.UUID(leader)
    count = _count(db, Notification, *notices)
    _sync(db, pid)  # 重複同步不會再通知、狀態不變
    assert _state(db, code) == "IN_REVIEW" and _count(db, Notification, *notices) == count

    # 新 PR 合併 → 再次完成；第一個 PR 已處理過，不會重複觸發
    merged_again = merged_at + timedelta(days=2)
    fake.prs = [old, replace(again, state="merged", merged_at=merged_again, closed_at=merged_again)]
    result = _sync(db, pid)
    assert [(t.from_state, t.to_state) for t in result.transitions] == [("IN_REVIEW", "DONE")]
    db.refresh(row)
    assert (row.state, row.completion_source, row.completed_at) == ("DONE", "github_merge", merged_again)


def test_pr_merged_into_other_branch_does_not_complete(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader, state="IN_REVIEW")
    fake.prs = [_pr(33, _branch(code), state="merged", base_branch="dev", merged_at=T0, closed_at=T0)]
    _sync(db, pid)
    assert _state(db, code) == "IN_PROGRESS"  # 沒有合併到預設 branch：不算完成，也不算還在審查


def test_requires_linked_repo(db: Session) -> None:
    pid = client.post("/api/projects", headers=bearer(LEADER), json={"name": "Taskline", "prefix": "TL"}).json()["id"]
    store, _snap = db_store.load(db, uuid.UUID(pid))
    with pytest.raises(ApiError) as exc:
        github_sync.sync_project(db, store, uuid.UUID(pid))
    assert exc.value.code in ("GIT_INTEGRATION_OFF", "GITHUB_NOT_LINKED")


# ---------- API ----------


def test_sync_and_task_commits_api(db: Session, fake: FakeGitHub) -> None:
    lh, mh, pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader)
    fake.branches[_branch(code)] = [_commit("c2", T0 + timedelta(hours=1)), _commit("c1", T0)]

    # 一般成員也可以觸發同步
    res = client.post("/api/github/sync", headers=mh)
    assert res.status_code == 200, res.json()
    body = res.json()
    assert body["transitions"] == [
        {"taskId": code, "fromState": "TODO", "toState": "IN_PROGRESS", "reason": "branch 上有 commit"}
    ]
    assert (body["branches"], body["commits"], body["syncedAt"] != "") == (1, 2, True)
    assert _get(lh, code)["state"] == "IN_PROGRESS"

    res = client.get(f"/api/tasks/{code}/commits", headers=mh)
    assert res.status_code == 200, res.json()
    commits = res.json()
    assert [c["sha"] for c in commits["commits"]] == ["c2", "c1"]  # 新的在前
    assert commits["commits"][0]["authorLogin"] == "amy"
    assert commits["syncedAt"] == body["syncedAt"]
    assert client.get("/api/tasks/S-999/commits", headers=mh).status_code == 404


def test_sync_api_requires_linked_repo(db: Session) -> None:
    pid = client.post("/api/projects", headers=bearer(LEADER), json={"name": "Taskline", "prefix": "TL"}).json()["id"]
    res = client.post("/api/github/sync", headers={**bearer(LEADER), "X-Project-Id": pid})
    assert res.status_code == 422
    assert res.json()["code"] in ("GIT_INTEGRATION_OFF", "GITHUB_NOT_LINKED")


def test_sync_failure_writes_nothing(db: Session, fake: FakeGitHub, monkeypatch: pytest.MonkeyPatch) -> None:
    lh, _mh, pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader)
    fake.branches[_branch(code)] = [_commit("c1", T0)]

    def down(*_args: object) -> list:
        raise ApiError("暫時無法連線到 GitHub，請稍後再試", status=502, code="GITHUB_UNAVAILABLE")

    monkeypatch.setattr(gh, "list_pull_requests", down)
    res = client.post("/api/github/sync", headers=lh)
    assert (res.status_code, res.json()["code"]) == (502, "GITHUB_UNAVAILABLE")
    # 正式環境的 get_db 在請求結束時關閉 session，沒有 commit 的寫入一起丟棄；測試共用 session，手動 rollback
    db.rollback()
    assert _state(db, code) == "TODO"
    assert _count(db, GithubCommit) == 0


# ---------- 新 commit 後自動重新判定驗收條件（S112） ----------


class _AcceptanceLlm:
    def __init__(self) -> None:
        self.calls = 0

    def generate_json(self, *, system: str, user: str, schema):
        from app.ai import schemas as s

        self.calls += 1
        item = s.LlmAcItem(ac_index=0, verdict="met", evidence="auth.py 有登入", ref="backend/app/auth.py:1")
        return s.LlmAcceptance(items=[item], goal_match=[], summary="ok")

    def generate_text(self, *, system: str, user: str) -> str:
        return ""


def _auto_check_setup(
    db: Session, fake: FakeGitHub, monkeypatch: pytest.MonkeyPatch, *, checked_before: bool, at: datetime
):
    """PR 已送審（head h1）；可選擇先放一筆「之前請 AI 檢查過」的紀錄；然後 PR 出現新 commit（h2）"""
    from contextlib import contextmanager

    from app.models import TaskAcceptanceItem
    from app.services import auto_check

    lh, _mh, pid, leader, _member = _linked_project(db)
    code = _task(db, lh, leader, state="IN_PROGRESS")
    fake.branches[_branch(code)] = [_commit("c1", T0)]
    fake.prs = [_pr(1, _branch(code))]
    _sync(db, pid)
    if checked_before:
        row = db.scalar(select(TaskRow).where(TaskRow.code == code))
        db.add(
            TaskAcceptanceItem(
                task_id=row.id, position=0, ai_verdict="met", ai_reason="舊", ai_checked_at=at, ai_commit_sha="h1"
            )
        )
        db.commit()
    fake.prs = [_pr(1, _branch(code), head_sha="h2", updated_at=T0 + timedelta(hours=1))]
    monkeypatch.setattr(
        gh,
        "pull_request_files",
        lambda *_: [gh.PullRequestFile("backend/app/auth.py", "added", "@@ -0,0 +1,1 @@\n+def login(): ...")],
    )
    llm = _AcceptanceLlm()

    @contextmanager
    def same_session():
        yield db  # 測試的資料在同一個交易裡，背景工作要用同一個連線才看得到

    monkeypatch.setattr(auto_check, "get_llm", lambda: llm)
    monkeypatch.setattr(auto_check, "get_sessionmaker", lambda: same_session)
    return lh, code, llm


def test_new_commit_rechecks_tasks_that_were_checked_before(db: Session, fake: FakeGitHub, monkeypatch) -> None:
    from app.models import TaskAcceptanceItem

    lh, code, llm = _auto_check_setup(db, fake, monkeypatch, checked_before=True, at=T0)
    res = client.post("/api/github/sync", headers=lh)
    assert res.status_code == 200 and res.json()["newCommitTasks"] == [code]
    assert llm.calls == 1
    db.expire_all()
    item = db.scalars(select(TaskAcceptanceItem)).one()
    assert (item.ai_commit_sha, item.ai_ref, item.ai_prev_verdict) == ("h2", "backend/app/auth.py:1", "met")
    assert item.ai_reason == "auth.py 有登入"


def test_new_commit_does_not_check_tasks_nobody_asked_about(db: Session, fake: FakeGitHub, monkeypatch) -> None:
    lh, code, llm = _auto_check_setup(db, fake, monkeypatch, checked_before=False, at=T0)
    res = client.post("/api/github/sync", headers=lh)
    assert res.json()["newCommitTasks"] == [code]  # 偵測得到，但沒有人要求過 AI 檢查，就不花錢
    assert llm.calls == 0


def test_recent_check_is_not_repeated(db: Session, fake: FakeGitHub, monkeypatch) -> None:
    lh, _code, llm = _auto_check_setup(db, fake, monkeypatch, checked_before=True, at=datetime.now(UTC))
    client.post("/api/github/sync", headers=lh)
    assert llm.calls == 0  # 剛檢查過不到 2 分鐘


def test_ai_failure_does_not_break_sync(db: Session, fake: FakeGitHub, monkeypatch) -> None:
    lh, code, llm = _auto_check_setup(db, fake, monkeypatch, checked_before=True, at=T0)

    def boom(**_kwargs):
        raise ApiError("AI 服務暫時無法使用", status=502, code="AI_UNAVAILABLE")

    llm.generate_json = boom  # type: ignore[method-assign]
    res = client.post("/api/github/sync", headers=lh)
    assert res.status_code == 200 and res.json()["newCommitTasks"] == [code]
