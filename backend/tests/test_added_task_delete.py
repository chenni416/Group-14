"""新增的任務可以由負責人或 Leader 刪除（示範資料，記憶體）：權限、狀態、標示 `added`、通知、舊規則不變"""

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
LEADER = {"X-Demo-User": "m1"}
BOT = {"X-Demo-User": "m4"}  # 一般成員
OTHER = {"X-Demo-User": "m2"}  # 另一位成員


def tasks(headers: dict) -> dict[str, dict]:
    return {t["id"]: t for t in client.get("/api/tasks", headers=headers).json()}


def add(headers: dict, sprint_id: int = 2, **over):
    body = {"title": "示範新增的任務", "domain": "FE", "storyPoints": 2, **over}
    return client.post(f"/api/sprints/{sprint_id}/tasks", headers=headers, json=body)


def test_added_flag_marks_only_added_tasks() -> None:
    mine = add(BOT).json()
    assert mine["added"] is True and mine["epic"] == "手動任務"
    listed = tasks(LEADER)
    assert listed[mine["id"]]["added"] is True
    # 種子資料裡規劃出來的任務不是新增的
    assert all(t["added"] is False for tid, t in listed.items() if tid != mine["id"])
    # 規劃時 Leader 手動新增的草稿（POST /tasks）也不算
    draft = client.post(
        "/api/tasks",
        headers=LEADER,
        json={
            "title": "規劃草稿",
            "domain": "BE",
            "storyPoints": 2,
            "storyPointsReason": "",
            "assigneeId": "m2",
            "acceptanceCriteria": [],
            "policy": {"mode": "pool", "targets": [], "rule": "any"},
            "source": "",
        },
    ).json()
    assert draft["epic"] == "手動任務" and draft["added"] is False


def test_assignee_and_leader_can_delete_but_another_member_cannot() -> None:
    mine = add(BOT).json()
    assert mine["state"] == "TODO"  # 示範資料的 Sprint 2 進行中
    other = client.delete(f"/api/tasks/{mine['id']}", headers=OTHER)
    assert (other.status_code, other.json()["code"]) == (403, "FORBIDDEN")
    assert client.delete(f"/api/tasks/{mine['id']}", headers=BOT).status_code == 204
    assert mine["id"] not in tasks(LEADER)

    again = add(BOT, title="另一個").json()
    assert client.delete(f"/api/tasks/{again['id']}", headers=LEADER).status_code == 204
    notes = client.get("/api/notifications", headers=BOT).json()
    assert any(f"刪除了新增的任務 {again['id']}" in n["text"] for n in notes)


def test_added_task_that_is_done_or_in_a_closed_sprint_cannot_be_deleted() -> None:
    mine = add(BOT).json()
    from app.repo import get_store

    store = app.dependency_overrides[get_store]()
    store.tasks[mine["id"]].state = "DONE"
    done = client.delete(f"/api/tasks/{mine['id']}", headers=BOT)
    assert (done.status_code, done.json()["code"]) == (409, "INVALID_STATE")

    store.tasks[mine["id"]].state = "TODO"
    store.sprints[store.tasks[mine["id"]].sprint_id].status = "closed"
    closed = client.delete(f"/api/tasks/{mine['id']}", headers=BOT)
    assert (closed.status_code, closed.json()["code"]) == (409, "INVALID_STATE")
    assert mine["id"] in tasks(LEADER)


@pytest.mark.parametrize(("headers", "status"), [(BOT, 403), (LEADER, 409)])
def test_a_started_planned_task_keeps_the_old_rule(headers: dict, status: int) -> None:
    """規劃出來的進行中任務（不是新增的）：成員不能刪（403）；Leader 也只能延後（409）"""
    started = next(t for t in tasks(LEADER).values() if t["state"] in ("IN_PROGRESS", "TODO") and not t["added"])
    res = client.delete(f"/api/tasks/{started['id']}", headers=headers)
    assert res.status_code == status
    assert started["id"] in tasks(LEADER)
