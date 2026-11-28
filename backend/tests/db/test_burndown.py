"""燃盡圖（services/burndown.py）：任務完成的那一刻記錄 completed_at，端點依它算出每天的剩餘點數。

計算規則本身（週末、planning／closed、沒有完成時間…）由 tests/test_burndown.py 驗證；這裡驗證資料庫的接線。
"""

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import Task as TaskRow
from app.services import burndown
from tests.auth_helpers import use_fake_supabase
from tests.db.test_journey import DELIVERY, LEADER_POLICY, Team, post

client = TestClient(app)


@pytest.fixture(autouse=True)
def fake_supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def today_is(monkeypatch: pytest.MonkeyPatch, day: date) -> None:
    monkeypatch.setattr(burndown, "local_today", lambda: day)


def started_team() -> tuple[Team, str, str]:
    """Sprint 1（2026-12-01 ～ 12-14）已啟動：任務 A 3 點（Hubot）、任務 B 2 點（Leader）"""
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    a = team.task("登入 API", team.hubot_id, 3, LEADER_POLICY)
    b = team.task("文件", team.lead_id, 2, LEADER_POLICY)
    post(team.lead, "/api/tasks/drafts/approve")
    post(team.bot, f"/api/tasks/{a}/accept")
    post(team.lead, f"/api/tasks/{b}/accept")
    assert post(team.lead, "/api/sprints/1/start").status_code == 200
    return team, a, b


def finish(team: Team, task: str) -> None:
    """成員做完並送審，Leader 審查通過"""
    assert post(team.bot, f"/api/tasks/{task}/start").status_code == 200
    assert post(team.bot, f"/api/tasks/{task}/review", DELIVERY).status_code == 200
    assert post(team.lead, f"/api/tasks/{task}/review/approve", {}).status_code == 200


def row(db: Session, code: str) -> TaskRow:
    db.expire_all()
    return db.scalars(select(TaskRow).where(TaskRow.code == code)).one()


def actual(team: Team) -> list[float | None]:
    res = client.get("/api/sprints/1/burndown", headers=team.bot)
    assert res.status_code == 200, res.json()
    return [p["actual"] for p in res.json()]


def test_completion_time_is_recorded_when_the_review_passes(db: Session) -> None:
    team, a, b = started_team()
    assert (row(db, a).completed_at, row(db, a).completion_source) == (None, None)
    before = datetime.now(UTC)
    finish(team, a)
    done = row(db, a)
    assert done.completion_source == "review"
    assert done.completed_at is not None and before <= done.completed_at <= datetime.now(UTC)
    assert row(db, b).completed_at is None  # 其他任務不受影響


def test_burndown_follows_the_completion_day(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    team, a, b = started_team()
    finish(team, a)
    db.execute(update(TaskRow).where(TaskRow.code == a).values(completed_at=datetime(2026, 12, 3, 2, 0, tzinfo=UTC)))
    db.flush()
    today_is(monkeypatch, date(2026, 12, 8))

    res = client.get("/api/sprints/1/burndown", headers=team.bot)
    points = res.json()
    assert [p["label"] for p in points] == [
        "12/01", "12/02", "12/03", "12/04", "12/07", "12/08", "12/09", "12/10", "12/11", "12/14",
    ]  # fmt: skip
    assert (points[0]["ideal"], points[-1]["ideal"]) == (5.0, 0.0)  # 總共 5 點
    assert [p["actual"] for p in points] == [5.0, 5.0, 2.0, 2.0, 2.0, 2.0, None, None, None, None]


def test_completion_time_is_converted_to_local_dates(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    team, a, b = started_team()
    finish(team, a)
    today_is(monkeypatch, date(2026, 12, 8))
    # UTC 12/03 17:30 = 台灣 12/04 01:30：算在 12/04，不是 12/03
    db.execute(update(TaskRow).where(TaskRow.code == a).values(completed_at=datetime(2026, 12, 3, 17, 30, tzinfo=UTC)))
    db.flush()
    assert actual(team)[:5] == [5.0, 5.0, 5.0, 2.0, 2.0]


def test_done_task_without_a_completion_time_falls_back_to_its_last_update(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    team, a, b = started_team()
    finish(team, a)
    today_is(monkeypatch, date(2026, 12, 8))
    # 這個欄位上線前就完成的任務：沒有完成時間，用最後修改時間
    db.execute(
        update(TaskRow)
        .where(TaskRow.code == a)
        .values(completed_at=None, completion_source=None, updated_at=datetime(2026, 12, 7, 3, 0, tzinfo=UTC))
    )
    db.flush()
    assert actual(team)[:6] == [5.0, 5.0, 5.0, 5.0, 2.0, 2.0]


def test_planning_sprint_has_no_actual_and_unknown_sprint_is_404(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    assert actual(team) == [None] * 10
    assert client.get("/api/sprints/9/burndown", headers=team.bot).status_code == 404


def test_burndown_is_isolated_between_projects(db: Session) -> None:
    team, a, b = started_team()
    other_id = client.post("/api/projects", headers=team.lead, json={"name": "Other", "prefix": "ot"}).json()["id"]
    other = {**team.lead, "X-Project-Id": other_id}
    assert client.get("/api/sprints/1/burndown", headers=other).status_code == 404  # 另一個專案沒有 Sprint 1
