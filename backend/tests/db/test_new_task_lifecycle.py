# ruff: noqa: F811
"""新增任務（手動新增、依 branch 建立、自訂 branch、指定前置任務）之後，Sprint 的整個流程仍然正常（資料庫、API）：

- 重複送出、同時新增、AI 頻率限制
- 規劃中新增 → 啟動 Sprint → 進行中新增 → 結束 Sprint → 上輪未完成任務的帶入、延後、移除 → 下一個 Sprint
- 前置任務（依賴與平行）：新增時指定、AI 建議、被刪除的任務不留下殘餘
- GitHub 同步：任務記錄的 branch、依 commit 與 PR 推導狀態
- 刪除依 branch 建立的任務之後，那個 branch 可以重新被檢查
"""

import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.ai.schemas import LlmBranchTask, LlmOverlap, LlmPrerequisite
from app.core.config import get_settings
from app.db.session import get_db
from app.main import app
from app.models import Base, GithubBranchCheck, GithubCommit, TaskDependency
from app.models import Task as TaskRow
from app.services import ai_limits, github_sync
from tests.auth_helpers import use_fake_supabase
from tests.db.helpers import force_state
from tests.db.test_branch_check_db import BRANCH, FakeBranchLlm, _checks, _setup, fake, llm  # noqa: F401
from tests.db.test_branch_task_db import FakeDraftLlm, _create, _sprint_id, _unclear_check, draft  # noqa: F401
from tests.db.test_github_sync import FakeGitHub, _count, _get, _pr, _state, _sync
from tests.db.test_journey import Team, post

client = TestClient(app)


@pytest.fixture(autouse=True)
def fake_supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def add(headers: dict, sprint_id: int = 1, **over):
    body = {"title": "補上錯誤訊息", "domain": "FE", "storyPoints": 2, **over}
    return client.post(f"/api/sprints/{sprint_id}/tasks", headers=headers, json=body)


def tasks_by_id(headers: dict) -> dict[str, dict]:
    return {t["id"]: t for t in client.get("/api/tasks", headers=headers).json()}


def dependencies(headers: dict, sprint_id: int = 1) -> list[dict]:
    res = client.get(f"/api/sprints/{sprint_id}/dependencies", headers=headers)
    assert res.status_code == 200, res.json()
    return res.json()


def age_tasks(db: Session, seconds: int = 20) -> None:
    """資料庫的 now() 在整個測試交易裡不變；把任務的建立時間往前調，模擬時間過去"""
    db.execute(update(TaskRow).values(created_at=func.now() - timedelta(seconds=seconds)))
    db.flush()


# ---------- 重複送出 ----------


def test_double_submit_creates_one_task_and_other_titles_are_fine(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    first = add(team.bot, title="修登入 bug")
    assert first.status_code == 200, first.json()
    again = add(team.bot, title="  修登入 BUG ")  # 連點、重試：標題相同（空白與大小寫不算）
    assert (again.status_code, again.json()["code"]) == (409, "DUPLICATE_TASK")
    assert first.json()["id"] in again.json()["message"]
    assert _count(db, TaskRow) == 1

    assert add(team.bot, title="修註冊 bug").status_code == 200  # 標題不同
    # Leader 把同一件事分給兩個人：負責人不同，不算重複
    assert add(team.lead, title="修登入 bug", assigneeId=team.lead_id).status_code == 200
    assert _count(db, TaskRow) == 3


def test_same_title_is_allowed_again_after_the_window(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    assert add(team.bot, title="寫文件").status_code == 200
    assert add(team.bot, title="寫文件").status_code == 409
    age_tasks(db, 20)  # 超過 15 秒
    assert add(team.bot, title="寫文件").status_code == 200
    assert _count(db, TaskRow) == 2


def test_a_rejected_duplicate_does_not_use_up_a_task_code(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    assert add(team.bot, title="A").json()["id"] == "S-101"
    assert add(team.bot, title="A").status_code == 409
    assert add(team.bot, title="B").json()["id"] == "S-102"  # 沒有跳號


@pytest.fixture
def committed(db_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """真的交易（每個請求自己的 session、會 commit），用來測同時送出；結束時清空所有資料表"""
    from sqlalchemy.orm import Session as S

    def override() -> Iterator[Session]:
        with S(db_engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_db] = override
    monkeypatch.setattr("app.services.branch_check.get_sessionmaker", lambda: lambda: S(db_engine))
    yield
    app.dependency_overrides.pop(get_db, None)
    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with db_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


def test_simultaneous_adds_get_distinct_codes(committed: None) -> None:
    """同一個專案同時新增任務：寫入的請求依序處理（專案鎖），編號不會重複、也不會有人失敗"""
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")

    def one(i: int):
        return TestClient(app).post(
            "/api/sprints/1/tasks",
            headers=team.lead,
            json={"title": f"同時新增 {i}", "domain": "BE", "storyPoints": 2},
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, range(4)))
    assert [r.status_code for r in results] == [200] * 4, [r.json() for r in results]
    assert sorted(r.json()["id"] for r in results) == ["S-101", "S-102", "S-103", "S-104"]


def test_simultaneous_identical_adds_create_only_one(committed: None) -> None:
    """連點兩下（兩個請求幾乎同時到）：只會有一個成功，另一個 409"""
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")

    def one(_: int):
        return TestClient(app).post(
            "/api/sprints/1/tasks", headers=team.lead, json={"title": "只該有一個", "domain": "BE", "storyPoints": 2}
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(one, range(2)))
    assert sorted(r.status_code for r in results) == [200, 409], [r.json() for r in results]
    assert [r.json()["code"] for r in results if r.status_code == 409] == ["DUPLICATE_TASK"]
    with_session = tasks_by_id(team.lead)
    assert list(with_session) == ["S-101"]


# ---------- 規劃中新增 → 啟動 → 進行中新增 → 結束 → 下一個 Sprint ----------


def test_added_tasks_go_through_the_whole_sprint_lifecycle(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")

    # 規劃中：手動新增（A）、Leader 加給 Hubot 並指定前置任務 A（B）、一般規劃出來的任務 X
    a = add(team.bot, title="A 登入頁").json()
    b = add(team.lead, title="B 登入驗證", assigneeId=team.hubot_id, dependsOn=[a["id"]]).json()
    assert (a["state"], b["state"]) == ("ASSIGNED", "ASSIGNED")
    assert [(d["id"], d["reason"]) for d in b["dependsOn"]] == [(a["id"], "新增任務時指定")]
    x = team.task("X 規劃出來的任務", team.hubot_id, 3)
    assert post(team.lead, "/api/tasks/drafts/approve").json() == {"count": 1}
    assert post(team.bot, f"/api/tasks/{x}/accept").status_code == 200

    # 依賴與平行：新增時指定的前置任務也在，風險是「進行中」（前置任務還沒完成）
    assert [(d["taskId"], d["dependsOnId"], d["scope"], d["risk"]) for d in dependencies(team.lead)] == [
        (b["id"], a["id"], "same", "mid")
    ]

    # 全部都已接受，可以啟動；新增的任務和規劃出來的任務一起變成 To Do
    started = post(team.lead, "/api/sprints/1/start")
    assert (started.status_code, started.json()) == (200, {"carriedOver": 0, "deferred": 0, "removed": 0})
    assert {team.state(t) for t in (a["id"], b["id"], x)} == {"TODO"}

    # 進行中新增（C）：直接 To Do；可以依賴還沒完成的任務；不能依賴已完成或不存在的
    c = add(team.bot, title="C 臨時修 bug", dependsOn=[b["id"]])
    assert (c.status_code, c.json()["state"]) == (200, "TODO")
    force_state(db, a["id"], "DONE", merged=True)  # GitHub 同步的結果：A 的 PR 合併
    finished = add(team.bot, title="D 不能依賴已完成的", dependsOn=[a["id"]])
    assert (finished.status_code, finished.json()["code"]) == (422, "VALIDATION_ERROR")
    missing = add(team.bot, title="E 找不到前置", dependsOn=["S-999"])
    assert (missing.status_code, missing.json()["code"]) == (404, "NOT_FOUND")
    assert _count(db, TaskRow) == 4
    assert {(d["taskId"], d["dependsOnId"], d["risk"]) for d in dependencies(team.lead)} == {
        (b["id"], a["id"], "ok"),  # A 完成了：這條相依沒有風險
        (c.json()["id"], b["id"], "mid"),
    }
    force_state(db, x, "DONE", merged=True)

    # 燃盡圖：進行中新增的任務不會讓端點壞掉
    burn = client.get("/api/sprints/1/burndown", headers=team.bot)
    assert burn.status_code == 200 and len(burn.json()) == 10

    # 結束 Sprint 1：B、C 沒做完
    ended = post(team.lead, "/api/sprints/1/end")
    assert ended.json() == {"unfinished": 2}
    closed = client.get("/api/sprints", headers=team.lead).json()[0]
    assert (closed["status"], closed["summary"]) == ("closed", {"total": 9, "done": 5, "tasks": 4})

    # Sprint 2：B 帶入（改由 Leader 做）、C 決定不再進行（移除）；Sprint 2 自己也新增一個任務
    defaults = client.get("/api/sprints/defaults", headers=team.lead).json()
    team.sprint("Sprint 2", defaults["startDate"], defaults["endDate"])
    kept = client.put(
        f"/api/tasks/{b['id']}/carry",
        headers=team.lead,
        json={"carry": True, "assigneeId": team.lead_id, "points": 1},
    )
    dropped = client.put(f"/api/tasks/{c.json()['id']}/carry", headers=team.lead, json={"carry": False, "remove": True})
    assert (kept.status_code, dropped.status_code) == (200, 200), (kept.json(), dropped.json())
    assert add(team.bot, 2, title="F 下一輪的任務", dependsOn=[b["id"]]).status_code == 200  # 依賴上一輪帶入的任務

    result = post(team.lead, "/api/sprints/2/start")
    assert (result.status_code, result.json()) == (200, {"carriedOver": 1, "deferred": 0, "removed": 1}), result.json()
    final = tasks_by_id(team.lead)
    assert c.json()["id"] not in final  # 被移除的任務已經刪除
    assert (final[b["id"]]["sprintId"], final[b["id"]]["state"]) == (2, "TODO")
    assert [d["id"] for d in final[b["id"]]["dependsOn"]] == [a["id"]]  # B 依賴上一輪已完成的 A
    f_id = next(t for t in final if final[t]["title"] == "F 下一輪的任務")
    assert [d["id"] for d in final[f_id]["dependsOn"]] == [b["id"]]
    # C 被刪除之後，指向它的相依一起清掉；Sprint 2 的相依都讀得出來
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(TaskDependency)) == 2
    assert {(d["taskId"], d["dependsOnId"], d["scope"]) for d in dependencies(team.lead, 2)} == {
        (b["id"], a["id"], "prev"),
        (f_id, b["id"], "same"),
    }


def test_deleting_a_planning_task_removes_the_dependencies_pointing_at_it(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    a = add(team.bot, title="A").json()["id"]
    b = add(team.bot, title="B", dependsOn=[a]).json()["id"]
    plain = add(team.bot, title="沒有前置任務的").json()["id"]
    assert len(dependencies(team.lead)) == 1
    assert client.delete(f"/api/tasks/{a}", headers=team.lead).status_code == 204
    assert dependencies(team.lead) == []  # 沒有殘留、也不會因為前置任務不存在而壞掉
    assert tasks_by_id(team.lead)[b]["dependsOn"] == []
    assert plain in tasks_by_id(team.lead)
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(TaskDependency)) == 0


# ---------- 自訂 branch、前置任務的驗證（API） ----------


def test_look_alike_branch_and_depends_on_validation_over_the_api(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    first = add(team.bot, title="第一個", branch="feat/login-page").json()
    assert first["branch"] == "feat/login-page"
    code_digits = first["id"].removeprefix("S-")
    res = add(team.bot, title="第二個", branch=f"feat/S{code_digits}-other")  # 看起來是第一個任務的 branch
    assert (res.status_code, res.json()["code"]) == (422, "VALIDATION_ERROR")
    assert f"S-{code_digits}" in res.json()["message"]
    assert add(team.bot, title="第三個", dependsOn=["S-1", "S-2", "S-3", "S-4", "S-5", "S-6"]).status_code == 422
    assert add(team.bot, title="第四個", dependsOn=[first["id"], first["id"]]).status_code == 422
    assert _count(db, TaskRow) == 1  # 失敗的都沒有新增


# ---------- AI 頻率限制 ----------


def test_check_endpoint_reports_unchecked_when_the_limit_is_reached(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    sprint = _sprint_id(lh)
    monkeypatch.setattr(ai_limits.ai_limiter, "limit", 2)
    body = {"title": "實作登入", "domain": "BE", "storyPoints": 2}
    first = [client.post(f"/api/sprints/{sprint}/tasks/check", headers=mh, json=body).json() for _ in range(2)]
    assert [r["checked"] for r in first] == [True, True] and draft.calls == 2
    limited = client.post(f"/api/sprints/{sprint}/tasks/check", headers=mh, json=body)
    assert limited.status_code == 200  # 不是錯誤
    assert limited.json()["checked"] is False and "每分鐘最多 10 次" in limited.json()["summary"]
    assert draft.calls == 2  # 沒有再呼叫 AI
    # 別的成員有自己的額度；而且被限制時，新增任務照常進行
    assert client.post(f"/api/sprints/{sprint}/tasks/check", headers=lh, json=body).json()["checked"] is True
    assert add(mh, sprint, title="照樣可以新增").status_code == 200


def test_create_from_branch_uses_the_fallback_draft_when_the_limit_is_reached(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    check_id = _unclear_check(db, fake, lh)
    monkeypatch.setattr(ai_limits.ai_limiter, "limit", 0)
    res = _create(check_id, lh)
    assert res.status_code == 200, res.json()
    body = res.json()
    assert body["usedFallback"] is True and draft.calls == 0  # 沒有呼叫 AI
    assert body["suggestedPrerequisites"] == []
    assert body["task"]["title"] == "登入頁面"  # 沒有 PR：第一個 commit 的標題去掉 feat: 前綴
    assert "每分鐘最多 10 次" in body["check"]["reason"] and body["check"]["status"] == "task_created"


def test_recheck_returns_429_when_the_limit_is_reached_but_not_for_created_tasks(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    lh, mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    check_id = _unclear_check(db, fake, lh)
    calls = llm.calls
    monkeypatch.setattr(ai_limits.ai_limiter, "limit", 0)
    res = client.post(f"/api/github/branch-checks/{check_id}/recheck", headers=lh)
    assert (res.status_code, res.json()["code"]) == (429, "AI_RATE_LIMITED")
    assert "每分鐘最多 10 次" in res.json()["message"] and llm.calls == calls
    # 已經建立任務的 branch 不會再呼叫 AI，所以不算次數、也不會被擋
    assert _create(check_id, lh).status_code == 200
    again = client.post(f"/api/github/branch-checks/{check_id}/recheck", headers=lh)
    assert again.status_code == 200 and again.json()["status"] == "task_created"


# ---------- 依 branch 建立的任務：前置任務、GitHub 同步、刪除 ----------


def _task_with_prerequisite(db: Session, fake: FakeGitHub, draft: FakeDraftLlm):
    lh, mh, pid, leader, member, code, other = _setup(db, fake)
    check_id = _unclear_check(db, fake, lh)
    draft.task = LlmBranchTask(
        title="登入頁面",
        description="讓使用者可以登入。",
        criteria=["可以登入", "登入失敗有提示"],
        overlaps=[],
        suggested_prerequisites=[
            LlmPrerequisite(task_id=other, reason="要先有登入 API"),
            LlmPrerequisite(task_id="S-999", reason="編造的"),
            LlmPrerequisite(task_id=other, reason="重複的"),
        ],
    )
    res = _create(check_id, lh)
    assert res.status_code == 200, res.json()
    return lh, mh, pid, leader, member, code, other, check_id, res.json()


def test_ai_suggested_prerequisites_are_saved_on_the_new_task_only(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, _mh, _pid, _leader, _member, code, other, _check_id, body = _task_with_prerequisite(db, fake, draft)
    assert [(p["taskId"], p["reason"]) for p in body["suggestedPrerequisites"]] == [(other, "要先有登入 API")]
    new = body["task"]
    assert [(d["id"], d["reason"]) for d in new["dependsOn"]] == [(other, "AI 建議")]
    assert (new["epic"], new["state"], new["branch"]) == ("延伸任務", "TODO", BRANCH)
    # 別人的任務沒有被改：沒有依賴、狀態不變
    assert _get(lh, other)["dependsOn"] == [] and _get(lh, code)["dependsOn"] == []
    assert [(d["taskId"], d["dependsOnId"], d["risk"]) for d in dependencies(lh, _sprint_id(lh))] == [
        (new["id"], other, "mid")
    ]


def test_branch_task_is_tracked_by_sync_and_follows_the_pull_request(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, _mh, pid, _leader, _member, _code, _other, _check_id, body = _task_with_prerequisite(db, fake, draft)
    new = body["task"]["id"]
    result = _sync(db, pid)  # 任務記錄了 branch：同步用它對應，不再當成沒有對應任務的 branch
    assert result.new_branches == [] and _state(db, new) == "IN_PROGRESS"
    assert db.scalar(select(GithubCommit.task_code).where(GithubCommit.branch == BRANCH)) == new
    fake.prs = [_pr(40, BRANCH)]
    _sync(db, pid)
    assert _state(db, new) == "IN_REVIEW"
    fake.prs = [
        _pr(40, BRANCH, state="merged", merged_at=_pr(40, BRANCH).opened_at, closed_at=_pr(40, BRANCH).opened_at)
    ]
    _sync(db, pid)
    assert _state(db, new) == "DONE"


# ---------- 新增任務填了 branch：立刻依 GitHub 現在的狀況同步 ----------


def test_adding_a_task_with_an_existing_branch_syncs_its_state_right_away(db: Session, fake: FakeGitHub) -> None:
    """branch 早就有 commit（GitHub 不會再送事件）：新增完成後立刻同步，任務依 commit 變成 In Progress"""
    lh, _mh, _pid, _leader, _member, _code, _other = _setup(db, fake)  # fake.branches[BRANCH] 已經有 commit
    res = add(lh, _sprint_id(lh), branch=BRANCH)
    assert res.status_code == 200, res.json()
    new = res.json()["id"]
    assert _state(db, new) == "IN_PROGRESS"  # 不用等下一次 push
    assert db.scalar(select(GithubCommit.task_code).where(GithubCommit.branch == BRANCH)) == new
    assert _count(db, GithubBranchCheck) == 0  # 任務記錄了 branch，不會被當成沒有對應任務的 branch


def test_adding_a_task_whose_branch_already_has_an_open_pr_goes_to_in_review(db: Session, fake: FakeGitHub) -> None:
    lh, _mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    fake.prs = [_pr(41, BRANCH)]
    new = add(lh, _sprint_id(lh), branch=BRANCH).json()["id"]
    assert _state(db, new) == "IN_REVIEW"


def test_adding_without_a_branch_does_not_sync(db: Session, fake: FakeGitHub, monkeypatch: pytest.MonkeyPatch) -> None:
    """沒填 branch 時 branch 是系統產生的名稱、通常還不存在，不需要同步（省下對 GitHub 的呼叫）"""
    lh, _mh, _pid, _leader, _member, _code, _other = _setup(db, fake)
    calls: list[object] = []
    monkeypatch.setattr("app.services.github_webhook.sync_now", lambda project_id: calls.append(project_id))
    assert add(lh, _sprint_id(lh)).status_code == 200
    assert calls == []


def test_a_failing_sync_after_adding_never_undoes_the_new_task(
    db: Session, fake: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    lh, _mh, _pid, _leader, _member, _code, _other = _setup(db, fake)

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("GitHub 暫時有問題")

    monkeypatch.setattr(github_sync.client, "list_branches", boom)
    res = add(lh, _sprint_id(lh), branch=BRANCH)
    assert res.status_code == 200, res.json()
    new = res.json()["id"]
    assert tasks_by_id(lh)[new]["branch"] == BRANCH and _state(db, new) == "TODO"  # 新增成功，只是這次沒有同步到


@pytest.mark.skipif(not hasattr(github_sync, "reopening_pr"), reason="需要「完成之後開新的 PR 退回 In Review」（#92）")
def test_done_branch_task_goes_back_to_in_review_on_a_new_pr(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, _mh, pid, _leader, _member, _code, _other, _check_id, body = _task_with_prerequisite(db, fake, draft)
    new = body["task"]["id"]
    opened = _pr(40, BRANCH).opened_at
    merged = _pr(40, BRANCH, state="merged", merged_at=opened, closed_at=opened)
    fake.prs = [merged]
    _sync(db, pid)
    assert _state(db, new) == "DONE"
    again = _pr(41, BRANCH, opened_at=opened + timedelta(days=1), updated_at=opened + timedelta(days=1))
    fake.prs = [merged, again]
    _sync(db, pid)
    assert _state(db, new) == "IN_REVIEW"


def test_deleting_a_branch_task_lets_its_branch_be_checked_again(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, mh, pid, leader, member, code, other, check_id, body = _task_with_prerequisite(db, fake, draft)
    new = body["task"]["id"]
    _sync(db, pid)  # 同步一次：commit 記在這個任務上
    assert _count(db, GithubCommit, GithubCommit.task_code == new) == 1

    # 結束 Sprint 1，Sprint 2 規劃：依 branch 建立的任務決定不再進行（移除）
    assert post(lh, "/api/sprints/1/end").status_code == 200
    defaults = client.get("/api/sprints/defaults", headers=lh).json()
    created = client.post(
        "/api/sprints",
        headers=lh,
        json={
            "name": "Sprint 2",
            "startDate": defaults["startDate"],
            "endDate": defaults["endDate"],
            "goal": "目標",
            "capacity": {leader: 20, member: 20},
            "minutes": "",
            "docs": [],
        },
    )
    assert created.status_code == 200, created.json()
    assert client.put(f"/api/tasks/{new}/carry", headers=lh, json={"carry": False, "remove": True}).status_code == 200
    assert add(mh, 2, title="下一輪的任務").status_code == 200
    started = post(lh, "/api/sprints/2/start")
    assert started.status_code == 200 and started.json()["removed"] == 1, started.json()

    # 任務刪掉了：沒有殘留的相依、commit；檢查紀錄不再指向它（ON DELETE SET NULL）
    db.expire_all()
    assert new not in tasks_by_id(lh)
    assert db.scalar(select(func.count()).select_from(TaskDependency)) == 0  # 它的前置任務（new → other）一起清掉
    assert _count(db, GithubCommit, GithubCommit.task_code == new) == 0  # commit 隨任務刪除
    row = db.get(GithubBranchCheck, uuid.UUID(check_id))
    assert row is not None and row.matched_task_id is None and row.status == "task_created"

    # 下次同步：branch 又沒有任何任務對得上了 → 重設為待檢查（不會永遠停在「已建立任務」），AI 再檢查一次
    synced = client.post("/api/github/sync", headers=lh)
    assert synced.status_code == 200, synced.json()
    assert BRANCH in synced.json()["newBranches"]
    db.expire_all()
    row = db.get(GithubBranchCheck, uuid.UUID(check_id))
    assert row is not None and row.status == "unclear" and row.matched_task_id is None
    # 可以再依這個 branch 建立任務
    again = _create(check_id, lh)
    assert again.status_code == 200, again.json()
    assert again.json()["task"]["branch"] == BRANCH and again.json()["task"]["id"] != new
    assert _checks(db)[0].status == "task_created"


def test_a_check_that_still_has_its_task_is_not_reset(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, _mh, pid, *_rest = _task_with_prerequisite(db, fake, draft)
    before = llm.calls
    _sync(db, pid)
    _sync(db, pid)
    assert [r.status for r in _checks(db)] == ["task_created"] and llm.calls == before


def test_overlap_check_with_prerequisites_over_the_api(
    db: Session, fake: FakeGitHub, llm: FakeBranchLlm, draft: FakeDraftLlm
) -> None:
    lh, mh, _pid, _leader, member, code, other = _setup(db, fake)
    sprint = _sprint_id(lh)
    draft.overlap = LlmOverlap(
        summary="新任務要等 API",
        findings=[],
        suggested_prerequisites=[
            LlmPrerequisite(task_id=other, reason="要先有登入 API"),
            LlmPrerequisite(task_id="S-999", reason="編造的"),
            LlmPrerequisite(task_id=code, reason="使用者已經選了"),
        ],
    )
    res = client.post(
        f"/api/sprints/{sprint}/tasks/check",
        headers=mh,
        json={"title": "串登入", "domain": "BE", "storyPoints": 2, "dependsOn": [code]},
    )
    assert res.status_code == 200, res.json()
    out = res.json()
    assert _count(db, TaskRow) == 2  # 只是檢查，沒有新增
    assert [(p["taskId"], p["state"], p["assigneeId"]) for p in out["suggestedPrerequisites"]] == [
        (other, "IN_PROGRESS", member)
    ]
    assert "前置：（無）" in draft.users[-1] and f"已指定的前置任務：{code}" in draft.users[-1]
