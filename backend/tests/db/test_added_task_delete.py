# ruff: noqa: F811
"""新增的任務（手動新增、依 branch 建立）可以由負責人或 Leader 自己刪除（資料庫、API）。

規則：epic 是 手動任務／延伸任務 的任務，負責人或 Leader 可以刪除；狀態是已指派、待辦、進行中、審查中，
Sprint 進行中也可以；已完成的不能刪；其他成員 403。其他任務維持原本的規則（Leader、Sprint 啟動前）。
"""

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import GithubBranchCheck, GithubCommit, GithubPullRequest, TaskDependency
from app.models import Task as TaskRow
from tests.auth_helpers import use_fake_supabase
from tests.db.helpers import force_state
from tests.db.test_branch_check_db import BRANCH, FakeBranchLlm, _checks, fake, llm  # noqa: F401
from tests.db.test_branch_task_db import FakeDraftLlm, draft  # noqa: F401
from tests.db.test_github_sync import FakeGitHub, _count, _pr, _sync
from tests.db.test_journey import Team, client, post
from tests.db.test_new_task_lifecycle import _task_with_prerequisite, add, dependencies, tasks_by_id


@pytest.fixture(autouse=True)
def fake_supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def codes(db: Session) -> set[str]:
    db.expire_all()
    return set(db.scalars(select(TaskRow.code)))


def delete(headers: dict, code: str):
    return client.delete(f"/api/tasks/{code}", headers=headers)


def active_team() -> tuple[Team, str]:
    """Sprint 1 已啟動，有一個規劃出來的任務 X（不是新增的）"""
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    x = team.task("X 規劃出來的任務", team.hubot_id, 3)
    post(team.lead, "/api/tasks/drafts/approve")
    post(team.bot, f"/api/tasks/{x}/accept")
    assert post(team.lead, "/api/sprints/1/start").status_code == 200
    return team, x


# ---------- 權限 ----------


def test_the_assignee_deletes_their_own_added_task_in_an_active_sprint(db: Session) -> None:
    team, x = active_team()
    mine = add(team.bot, title="我自己新增的").json()
    assert (mine["state"], mine["epic"], mine["added"]) == ("TODO", "手動任務", True)
    assert delete(team.bot, mine["id"]).status_code == 204
    assert codes(db) == {x}
    # 自己刪的不會收到通知
    assert all(mine["id"] not in n["text"] for n in client.get("/api/notifications", headers=team.bot).json())


def test_a_leader_can_delete_a_members_added_task_and_the_member_is_told(db: Session) -> None:
    team, x = active_team()
    mine = add(team.bot, title="成員新增的").json()
    assert delete(team.lead, mine["id"]).status_code == 204
    assert codes(db) == {x}
    notes = client.get("/api/notifications", headers=team.bot).json()
    assert any(f"刪除了新增的任務 {mine['id']}" in n["text"] for n in notes)
    assert all(n["taskId"] != mine["id"] for n in notes)


def test_another_member_cannot_delete_a_task_assigned_to_someone_else(db: Session) -> None:
    team, x = active_team()
    leads = add(team.lead, title="Leader 自己的").json()  # 負責人是 Leader
    res = delete(team.bot, leads["id"])  # Hubot 既不是負責人也不是 Leader
    assert (res.status_code, res.json()["code"]) == (403, "FORBIDDEN")
    assert codes(db) == {x, leads["id"]}
    assert delete(team.lead, leads["id"]).status_code == 204


def test_other_tasks_keep_the_old_rules(db: Session) -> None:
    """規劃出來的任務（不是新增的）：成員不能刪（403）；Leader 在 Sprint 啟動後也不能刪（409，要改為延後）"""
    team, x = active_team()
    forbidden = delete(team.bot, x)
    assert (forbidden.status_code, forbidden.json()["code"]) == (403, "FORBIDDEN")
    started = delete(team.lead, x)
    assert (started.status_code, started.json()["code"]) == (409, "INVALID_STATE")
    assert codes(db) == {x}


def test_a_leader_added_planning_draft_is_still_removed_by_the_leader_before_the_sprint_starts(db: Session) -> None:
    """規劃時 Leader 手動新增的草稿（epic 也是 手動任務）：還沒指派成員，維持原本的做法（Leader、規劃中）"""
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    draft_code = team.task("規劃草稿", team.hubot_id, 3)
    assert tasks_by_id(team.lead)[draft_code]["epic"] == "手動任務"
    assert tasks_by_id(team.lead)[draft_code]["added"] is False  # 規劃草稿不算新增的任務
    assert delete(team.bot, draft_code).status_code in (403, 409)  # 成員不能刪（還不是他確認過的任務）
    assert delete(team.lead, draft_code).status_code == 204
    assert codes(db) == set()


# ---------- 狀態與 Sprint ----------


def test_added_task_in_a_planning_sprint_can_be_deleted_by_its_assignee(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    mine = add(team.bot, title="規劃中新增的").json()
    assert mine["state"] == "ASSIGNED"
    assert delete(team.bot, mine["id"]).status_code == 204
    assert codes(db) == set()


@pytest.mark.parametrize("state", ["IN_PROGRESS", "IN_REVIEW"])
def test_started_and_in_review_added_tasks_can_be_deleted(db: Session, state: str) -> None:
    team, _x = active_team()
    mine = add(team.bot, title="做到一半的").json()
    force_state(db, mine["id"], state)  # GitHub 同步的結果
    assert delete(team.bot, mine["id"]).status_code == 204
    assert mine["id"] not in codes(db)


def test_a_done_added_task_cannot_be_deleted(db: Session) -> None:
    team, _x = active_team()
    mine = add(team.bot, title="已經完成的").json()
    force_state(db, mine["id"], "DONE", merged=True)
    for headers in (team.bot, team.lead):
        res = delete(headers, mine["id"])
        assert (res.status_code, res.json()["code"]) == (409, "INVALID_STATE")
    assert mine["id"] in codes(db)


def test_added_task_in_a_closed_sprint_cannot_be_deleted(db: Session) -> None:
    team, _x = active_team()
    mine = add(team.bot, title="沒做完的").json()
    assert post(team.lead, "/api/sprints/1/end").status_code == 200
    res = delete(team.bot, mine["id"])
    assert (res.status_code, res.json()["code"]) == (409, "INVALID_STATE")
    assert mine["id"] in codes(db)


def test_deleting_an_unknown_task_is_404(db: Session) -> None:
    team, _x = active_team()
    assert delete(team.bot, "S-999").status_code == 404


# ---------- 刪除之後系統仍然正常 ----------


def test_deleting_an_added_task_removes_the_dependencies_pointing_at_it(db: Session) -> None:
    team, _x = active_team()
    a = add(team.bot, title="A 登入頁").json()
    b = add(team.lead, title="B 登入驗證", assigneeId=team.hubot_id, dependsOn=[a["id"]]).json()
    assert [(d["taskId"], d["dependsOnId"]) for d in dependencies(team.lead)] == [(b["id"], a["id"])]

    assert delete(team.bot, a["id"]).status_code == 204
    assert tasks_by_id(team.lead)[b["id"]]["dependsOn"] == []  # 別的任務沒有指向已刪除任務的相依
    assert dependencies(team.lead) == []
    assert _count(db, TaskDependency) == 0
    # 被刪的任務自己的相依一起消失
    c = add(team.bot, title="C 臨時修 bug", dependsOn=[b["id"]]).json()
    assert _count(db, TaskDependency) == 1
    assert delete(team.bot, c["id"]).status_code == 204
    assert _count(db, TaskDependency) == 0


def test_burndown_and_sprint_summaries_still_work_after_a_delete(db: Session) -> None:
    team, _x = active_team()
    mine = add(team.bot, title="新增後又刪除").json()
    assert delete(team.bot, mine["id"]).status_code == 204
    burn = client.get("/api/sprints/1/burndown", headers=team.bot)
    assert burn.status_code == 200 and len(burn.json()) == 10
    assert client.get("/api/sprints", headers=team.lead).status_code == 200
    assert client.get("/api/tasks", headers=team.lead).status_code == 200
    # 同一個標題可以再新增（編號會重用，但不會壞）
    again = add(team.bot, title="新增後又刪除")
    assert again.status_code in (200, 409)  # 15 秒內同名會被防重複送出擋下，這裡兩者都合理


def test_deleting_a_branch_task_resets_its_check_and_keeps_github_data(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    """依 branch 建立的任務在 Sprint 進行中被刪除：檢查紀錄重設、之後可以重新檢查；PR 資料保留（task_id 變空）；
    webhook 或同步在 branch 之後又有動靜也不會出錯"""
    lh, _mh, pid, leader, _member, _code, _other, check_id, body = _task_with_prerequisite(db, fake, draft)
    new = body["task"]["id"]
    assert body["task"]["assigneeId"] == leader  # branch 作者是 Leader
    assert (body["task"]["epic"], body["task"]["added"]) == ("延伸任務", True)
    fake.prs = [_pr(40, BRANCH)]
    _sync(db, pid)  # commit 與 PR 記在這個任務上
    assert _count(db, GithubCommit, GithubCommit.task_code == new) == 1
    pr_row = db.scalar(select(GithubPullRequest).where(GithubPullRequest.number == 40))
    assert pr_row is not None and pr_row.task_id is not None

    assert delete(lh, new).status_code == 204  # Sprint 1 進行中，負責人（Leader）自己刪除
    assert new not in codes(db)
    db.expire_all()
    row = db.get(GithubBranchCheck, uuid.UUID(check_id))
    assert row is not None and row.matched_task_id is None
    pr_row = db.scalar(select(GithubPullRequest).where(GithubPullRequest.number == 40))
    assert pr_row is not None and pr_row.task_id is None  # PR 的資料還在

    result = _sync(db, pid)  # branch 又出現在同步裡：不會出錯，重新變成待檢查
    assert BRANCH in result.new_branches
    assert [c.status for c in _checks(db) if c.branch == BRANCH] == ["pending"]
    assert _sync(db, pid).new_branches == []  # 不會一直重複登記
