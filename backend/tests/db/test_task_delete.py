"""刪除任務：Sprint 啟動前 Leader 可以刪除本輪任務；上輪未完成的任務可以決定「移除」，啟動 Sprint 時刪除"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Notification as NotificationRow
from app.models import Task as TaskRow

# fake_supabase 是 test_journey 的 autouse fixture：import 進來這個檔案的測試才會用假的登入
from tests.db.test_journey import Team, client, fake_supabase, post  # noqa: F401


def codes(db: Session) -> set[str]:
    db.expire_all()
    return set(db.scalars(select(TaskRow.code)))


def test_leader_deletes_sent_task_before_start_and_member_is_told(db: Session) -> None:
    team = Team()
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    keep = team.task("要留下的", team.hubot_id, 2)
    drop = team.task("不小心建立的", team.hubot_id, 3)
    post(team.lead, "/api/tasks/drafts/approve")
    post(team.bot, f"/api/tasks/{drop}/accept")  # 成員已接受也能刪

    assert client.delete(f"/api/tasks/{drop}", headers=team.bot).status_code == 403  # 只有 Leader
    assert client.delete(f"/api/tasks/{drop}", headers=team.lead).status_code == 204
    assert codes(db) == {keep}
    notes = client.get("/api/notifications", headers=team.bot).json()
    assert any(f"Leader 刪除了任務 {drop}" in n["text"] for n in notes)
    assert all(n["taskId"] != drop for n in notes)  # 原本的派工通知跟著任務刪除


def test_started_task_cannot_be_deleted(db: Session) -> None:
    team = Team()
    s1 = team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    x = team.task("已開始", team.hubot_id, 2)
    post(team.lead, "/api/tasks/drafts/approve")
    post(team.bot, f"/api/tasks/{x}/accept")
    post(team.lead, f"/api/sprints/{s1['id']}/start")

    res = client.delete(f"/api/tasks/{x}", headers=team.lead)
    assert (res.status_code, res.json()["code"]) == (409, "INVALID_STATE")
    assert codes(db) == {x}


def test_carry_remove_deletes_task_when_next_sprint_starts(db: Session) -> None:
    team = Team()
    s1 = team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    x = team.task("不再需要的", team.hubot_id, 2)
    post(team.lead, "/api/tasks/drafts/approve")
    post(team.bot, f"/api/tasks/{x}/accept")
    post(team.lead, f"/api/sprints/{s1['id']}/start")
    post(team.lead, f"/api/sprints/{s1['id']}/end")
    team.sprint("Sprint 2", "2026-12-15", "2026-12-28")

    # 移除時 carry 必須是 false
    bad = client.put(f"/api/tasks/{x}/carry", headers=team.lead, json={"carry": True, "remove": True})
    assert bad.status_code == 400
    res = client.put(f"/api/tasks/{x}/carry", headers=team.lead, json={"carry": False, "remove": True})
    assert res.status_code == 200, res.json()
    assert (res.json()["carry"], res.json()["carryRemove"]) == (False, True)
    assert x in codes(db)  # 啟動前還在，可以改回帶入或延後

    y = team.task("新的", team.hubot_id, 2)
    post(team.lead, "/api/tasks/drafts/approve")
    post(team.bot, f"/api/tasks/{y}/accept")
    started = post(team.lead, "/api/sprints/2/start")
    assert started.json() == {"carriedOver": 0, "deferred": 0, "removed": 1}
    assert codes(db) == {y}
    # 這個流程沒有請成員確認，所以不會有「決定不再進行」的通知留下
    assert db.scalar(select(NotificationRow).where(NotificationRow.text.contains("決定不再進行"))) is None


def test_changing_carry_back_clears_remove(db: Session) -> None:
    team = Team()
    s1 = team.sprint("Sprint 1", "2026-12-01", "2026-12-14")
    x = team.task("先選移除再改回", team.hubot_id, 2)
    post(team.lead, "/api/tasks/drafts/approve")
    post(team.bot, f"/api/tasks/{x}/accept")
    post(team.lead, f"/api/sprints/{s1['id']}/start")
    post(team.lead, f"/api/sprints/{s1['id']}/end")
    team.sprint("Sprint 2", "2026-12-15", "2026-12-28")
    client.put(f"/api/tasks/{x}/carry", headers=team.lead, json={"carry": False, "remove": True})
    res = client.put(f"/api/tasks/{x}/carry", headers=team.lead, json={"carry": False})
    assert (res.json()["carry"], res.json()["carryRemove"]) == (False, False)
