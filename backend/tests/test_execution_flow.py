"""執行計畫的儲存、確認與勾選（用記憶體假資料，不需要資料庫）。

資料庫版（計畫寫進 execution_plans、重新載入還在）見 tests/db/test_execution_plan.py。
"""

from fastapi.testclient import TestClient

from app.main import app
from app.repo.memory import MemoryStore
from app.repo.seed import make_task
from app.schemas.collab import ExecutionPlan
from app.schemas.task import Task

LEADER = {"X-Demo-User": "m1"}
OWNER = {"X-Demo-User": "m3"}
PLANNING = 3

client = TestClient(app)

ITEMS = [
    {"id": "c1", "text": " 寫登入 API ", "done": False, "acIndex": 0, "dueAt": "2026-11-12"},
    {"id": "c2", "text": "補測試", "done": False, "acIndex": None, "dueAt": None},
]
CHECKPOINTS = [{"id": "k1", "title": " API 完成 ", "dueAt": "2026-11-14", "reachedAt": None}]
DEP_CHECKS = [{"id": "d1", "text": "資料表已建立", "met": False, "source": "S-101"}]
PLAN = {"checklist": ITEMS, "checkpoints": CHECKPOINTS, "depChecks": DEP_CHECKS}


def add(store: MemoryStore, id: str = "S-401", state: str = "ASSIGNED", assignee: str = "m3") -> Task:
    task = make_task(id, PLANNING, "登入功能", "BE", 3, assignee, state)
    store.tasks[id] = task  # 假資料的驗收條件有 2 條
    return task


def put(task_id: str, headers: dict, body: dict):
    return client.put(f"/api/tasks/{task_id}/execution-plan", headers=headers, json=body)


def post(url: str, headers: dict):
    return client.post(url, headers=headers)


# ---------- save ----------


def test_owner_saves_a_new_plan(store: MemoryStore) -> None:
    add(store)
    res = put("S-401", OWNER, PLAN)
    assert res.status_code == 200, res.json()
    plan = res.json()
    assert (plan["origin"], plan["edited"], plan["confirmedAt"]) == ("human", False, None)
    assert [c["text"] for c in plan["checklist"]] == ["寫登入 API", "補測試"]  # 前後空白去掉
    assert plan["checkpoints"][0]["title"] == "API 完成"
    assert client.get("/api/tasks/S-401/execution-plan", headers=OWNER).json() == plan


def test_saving_an_ai_plan_marks_it_edited(store: MemoryStore) -> None:
    add(store)
    store.plans["S-401"] = ExecutionPlan(
        task_id="S-401", checklist=[], checkpoints=[], dep_checks=[], origin="ai", edited=False, confirmed_at=None
    )
    assert put("S-401", OWNER, PLAN).json()["edited"] is True


def test_a_plan_can_only_be_created_after_the_task_is_accepted(store: MemoryStore) -> None:
    for state in ("PENDING_MEMBER", "DONE", "RETURNED"):
        add(store, state=state)
        res = put("S-401", OWNER, PLAN)
        assert res.status_code == 409, state
        assert res.json()["code"] == "INVALID_STATE"
    assert "S-401" not in store.plans


def test_save_validates_the_input(store: MemoryStore) -> None:
    add(store)
    cases = [
        ({"checklist": [{**ITEMS[0], "text": "  "}]}, "Checklist 項目不能是空白"),
        ({"checkpoints": [{**CHECKPOINTS[0], "title": ""}]}, "Checkpoint 需要名稱"),
        ({"depChecks": [{**DEP_CHECKS[0], "text": " "}]}, "前置條件不能是空白"),
        ({"checklist": [ITEMS[0], {**ITEMS[1], "id": "c1"}]}, "id 不能重複"),
        ({"checklist": [{**ITEMS[0], "acIndex": 2}]}, "驗收條件不存在"),
        ({"checklist": [{**ITEMS[0], "acIndex": -1}]}, "驗收條件不存在"),
    ]
    for patch, message in cases:
        res = put("S-401", OWNER, {**PLAN, **patch})
        assert res.status_code == 422, patch
        assert message in res.json()["message"]
    assert "S-401" not in store.plans


def test_only_the_assignee_can_change_the_plan(store: MemoryStore) -> None:
    add(store)
    put("S-401", OWNER, PLAN)
    assert put("S-401", LEADER, PLAN).status_code == 403  # Leader 也不行
    assert post("/api/tasks/S-401/execution-plan/confirm", LEADER).status_code == 403
    assert post("/api/tasks/S-401/execution-plan/items/c1/toggle", LEADER).status_code == 403
    assert post("/api/tasks/S-401/execution-plan/checkpoints/k1/toggle", LEADER).status_code == 403
    assert put("S-404", OWNER, PLAN).status_code == 404


# ---------- confirm ----------


def test_confirm_needs_a_checklist_item(store: MemoryStore) -> None:
    add(store)
    assert post("/api/tasks/S-401/execution-plan/confirm", OWNER).status_code == 422  # 還沒有計畫
    put("S-401", OWNER, {"checklist": [], "checkpoints": [], "depChecks": []})
    assert post("/api/tasks/S-401/execution-plan/confirm", OWNER).status_code == 422  # 計畫是空的


def test_confirmed_plan_can_still_be_edited(store: MemoryStore) -> None:
    add(store)
    put("S-401", OWNER, PLAN)
    confirmed = post("/api/tasks/S-401/execution-plan/confirm", OWNER)
    assert confirmed.status_code == 200, confirmed.json()
    at = confirmed.json()["confirmedAt"]
    assert at is not None
    edited = put("S-401", OWNER, {**PLAN, "checklist": [ITEMS[0]]})
    assert (len(edited.json()["checklist"]), edited.json()["confirmedAt"]) == (1, at)


# ---------- toggle ----------


def test_toggle_item_and_checkpoint_flip_both_ways(store: MemoryStore) -> None:
    add(store)
    put("S-401", OWNER, PLAN)
    url = "/api/tasks/S-401/execution-plan"
    assert post(f"{url}/items/c1/toggle", OWNER).json()["checklist"][0]["done"] is True
    assert post(f"{url}/items/c1/toggle", OWNER).json()["checklist"][0]["done"] is False

    reached = post(f"{url}/checkpoints/k1/toggle", OWNER).json()["checkpoints"][0]["reachedAt"]
    assert reached is not None
    assert post(f"{url}/checkpoints/k1/toggle", OWNER).json()["checkpoints"][0]["reachedAt"] is None


def test_toggle_unknown_item_checkpoint_or_plan(store: MemoryStore) -> None:
    add(store)
    url = "/api/tasks/S-401/execution-plan"
    assert post(f"{url}/items/c1/toggle", OWNER).status_code == 404  # 還沒有計畫
    put("S-401", OWNER, PLAN)
    assert post(f"{url}/items/nope/toggle", OWNER).status_code == 404
    assert post(f"{url}/checkpoints/nope/toggle", OWNER).status_code == 404
