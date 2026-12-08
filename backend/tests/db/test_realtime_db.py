"""S-242：即時更新讀取資料庫的摘要（GitHub 登入的成員）：通知、任務、Sprint 的變動都要看得到"""

import uuid
from collections.abc import Iterator
from contextlib import nullcontext

import pytest
from sqlalchemy.orm import Session

from app.api.deps import get_session_factory
from app.main import app
from app.services import realtime

# fake_supabase 是 test_journey 的 autouse fixture：import 進來這個檔案的測試才會用假的登入
from tests.db.test_journey import Team, client, fake_supabase, post  # noqa: F401


@pytest.fixture(autouse=True)
def same_session(db: Session) -> Iterator[None]:
    # 串流每次檢查會開新的 session；測試改用包在交易裡的 session，才看得到測試寫入的資料
    app.dependency_overrides[get_session_factory] = lambda: lambda: nullcontext(db)
    yield
    app.dependency_overrides.pop(get_session_factory, None)


def snapshot(db: Session, team: Team) -> realtime.Snapshot:
    pid = uuid.UUID(team.lead["X-Project-Id"])
    return realtime.db_snapshot(uuid.UUID(team.hubot_id), pid, lambda: nullcontext(db))


def test_snapshot_changes_with_tasks_sprints_and_notifications(db: Session) -> None:
    team = Team()
    start = snapshot(db, team)

    s1 = team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    with_sprint = snapshot(db, team)
    assert with_sprint.project != start.project  # 新的 Sprint

    x = team.task("新任務", team.hubot_id, 2)
    with_task = snapshot(db, team)
    assert with_task.project != with_sprint.project  # 新的任務

    post(team.lead, "/api/tasks/drafts/approve")
    sent = snapshot(db, team)
    assert sent.notifications.pending > with_task.notifications.pending  # 派工通知
    assert sent.project != with_task.project  # 任務狀態改成待確認

    post(team.bot, f"/api/tasks/{x}/accept")
    post(team.lead, f"/api/sprints/{s1['id']}/start")
    started = snapshot(db, team)
    assert started.project != sent.project
    assert snapshot(db, team) == started  # 沒有變動就相同，不會重複推送


def test_stream_endpoint_reads_database(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(realtime, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(realtime, "MAX_SECONDS", 0.05)
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    team.task("新任務", team.hubot_id, 2)
    post(team.lead, "/api/tasks/drafts/approve")

    res = client.get("/api/realtime", headers=team.bot)
    assert res.status_code == 200
    assert "event: notifications" in res.text
    assert "event: project" in res.text
    # 專案代碼無效時不報錯，只推送通知
    res = client.get("/api/realtime", headers={**team.bot, "X-Project-Id": str(uuid.uuid4())})
    assert res.status_code == 200
    assert "event: project" not in res.text
    # 串流結束後，其他請求仍正常（登入驗證用的 session 有正確歸還）
    assert client.get("/api/notifications", headers=team.bot).status_code == 200
