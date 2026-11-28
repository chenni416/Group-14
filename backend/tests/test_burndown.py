"""燃盡圖的計算（services/burndown.py，純函式，不需要資料庫）與示範身分的端點。

資料庫版（完成時間真的記錄下來、端點讀回）見 tests/db/test_burndown.py。
"""

from datetime import date

from fastapi.testclient import TestClient

from app.main import app
from app.services import burndown
from app.services.burndown import Item, compute

MON, FRI = date(2026, 12, 7), date(2026, 12, 18)  # 兩週，10 個工作日
LEADER = {"X-Demo-User": "m1"}

client = TestClient(app)


def item(points: int, completed: date | None = None, *, done: bool | None = None) -> Item:
    return Item(points=points, done=completed is not None if done is None else done, completed=completed)


def lines(points) -> tuple[list[str], list[float], list[float | None]]:
    return [p.label for p in points], [p.ideal for p in points], [p.actual for p in points]


def test_active_sprint_counts_what_was_done_up_to_each_day() -> None:
    items = [item(5, date(2026, 12, 8)), item(3, date(2026, 12, 10)), item(2)]
    labels, ideal, actual = lines(compute(MON, FRI, "active", items, today=date(2026, 12, 10)))
    assert labels == ["12/07", "12/08", "12/09", "12/10", "12/11", "12/14", "12/15", "12/16", "12/17", "12/18"]
    assert ideal == [10.0, 8.9, 7.8, 6.7, 5.6, 4.4, 3.3, 2.2, 1.1, 0.0]
    assert actual == [10.0, 5.0, 5.0, 2.0, None, None, None, None, None, None]  # 還沒到的日子是 null


def test_weekends_are_skipped() -> None:
    labels, ideal, _ = lines(compute(date(2026, 12, 11), date(2026, 12, 14), "active", [item(4)], date(2026, 12, 11)))
    assert labels == ["12/11", "12/14"]  # 星期五、星期一
    assert ideal == [4.0, 0.0]


def test_a_sprint_without_workdays_uses_every_day() -> None:
    labels, _, _ = lines(compute(date(2026, 12, 12), date(2026, 12, 13), "active", [], date(2026, 12, 12)))
    assert labels == ["12/12", "12/13"]


def test_planning_sprint_has_no_actual_line() -> None:
    _, ideal, actual = lines(compute(MON, FRI, "planning", [item(3, done=False)], today=date(2026, 12, 1)))
    assert actual == [None] * 10
    assert ideal[0] == 3.0


def test_closed_sprint_shows_every_day_to_the_end() -> None:
    items = [item(5, date(2026, 12, 9)), item(3)]  # 沒做完的 3 點
    _, _, actual = lines(compute(MON, FRI, "closed", items, today=date(2027, 1, 20)))
    assert actual == [8.0, 8.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0]


def test_done_before_the_sprint_starts_counts_from_the_first_day() -> None:
    _, _, actual = lines(compute(MON, FRI, "active", [item(5, date(2026, 12, 1)), item(5)], date(2026, 12, 8)))
    assert actual[:3] == [5.0, 5.0, None]


def test_done_without_a_completion_time_only_counts_on_the_last_day() -> None:
    items = [item(4, done=True), item(2, done=False)]  # 不知道什麼時候完成
    _, _, actual = lines(compute(MON, FRI, "active", items, today=date(2026, 12, 9)))
    assert actual == [6.0, 6.0, 2.0] + [None] * 7


def test_today_before_the_start_still_shows_the_first_point() -> None:
    _, _, actual = lines(compute(MON, FRI, "active", [item(3, done=False)], today=date(2026, 12, 1)))
    assert actual == [3.0] + [None] * 9


def test_no_tasks_is_all_zero() -> None:
    _, ideal, actual = lines(compute(MON, FRI, "active", [], today=date(2026, 12, 18)))
    assert set(ideal) == {0.0}
    assert set(actual) == {0.0}


def test_single_day_sprint() -> None:
    (point,) = compute(MON, MON, "active", [item(3, done=False)], today=MON)
    assert (point.label, point.ideal, point.actual) == ("12/07", 3.0, 3.0)


def test_demo_member_gets_the_burndown_of_the_fake_data(monkeypatch) -> None:
    monkeypatch.setattr(burndown, "local_today", lambda: date(2026, 11, 3))
    res = client.get("/api/sprints/2/burndown", headers=LEADER)
    assert res.status_code == 200, res.json()
    points = res.json()
    assert [p["label"] for p in points][:3] == ["10/27", "10/28", "10/29"]
    assert len(points) == 9  # 2026-10-27 ～ 11-07：10/31 是星期六，共 9 個工作日
    shown = [p["actual"] for p in points if p["actual"] is not None]
    assert len(shown) == 6  # 到 11/03 為止
    assert points[0]["ideal"] == points[0]["actual"]  # 第一天什麼都還沒完成（示範資料沒有完成時間）
    assert client.get("/api/sprints/99/burndown", headers=LEADER).status_code == 404
