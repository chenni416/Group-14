"""刪除任務與上輪任務「移除」的規則（記憶體版，不需要資料庫）"""

import pytest

from app.core.errors import ApiError
from app.repo.seed import build_seed, make_task
from app.schemas.task import SetCarryInput, TaskDependency
from app.services import task_edit_flow, task_lifecycle, task_negotiation


@pytest.fixture
def store():
    return build_seed()


def leader(store):
    return next(m for m in store.members if m.role == "Leader")


def planned(store, code: str, state: str, assignee: str, depends_on: list[str] | None = None):
    task = make_task(code, store.planning_sprint_id, f"規劃任務 {code}", "BE", 3, assignee, state)
    task.depends_on = [TaskDependency(id=d, reason="") for d in depends_on or []]
    store.tasks[code] = task
    return task


def test_delete_planned_task_drops_dependencies_and_notifies_assignee(store) -> None:
    me = leader(store)
    planned(store, "S-301", "PENDING_MEMBER", "m2")
    after = planned(store, "S-302", "ASSIGNED", "m3", depends_on=["S-301"])
    store.notify("m2", "invite", "S-301", me.id, "預估 3 點，請確認是否接受")

    task_edit_flow.remove_task(store, me, "S-301")

    assert "S-301" not in store.tasks
    assert after.depends_on == []
    assert all(n.task_id != "S-301" for n in store.notifications)
    assert store.notifications[0].to_id == "m2"
    assert "Leader 刪除了任務 S-301" in store.notifications[0].text


def test_cannot_delete_task_of_running_sprint(store) -> None:
    started = next(t for t in store.tasks.values() if t.sprint_id == store.active_sprint_id)
    with pytest.raises(ApiError) as err:
        task_edit_flow.remove_task(store, leader(store), started.id)
    assert err.value.code == "INVALID_STATE"
    assert started.id in store.tasks


def test_carry_remove_needs_carry_false_and_can_be_changed_back(store) -> None:
    task = store.carry_tasks(store.planning_sprint_id)[0]
    with pytest.raises(ApiError):
        task_edit_flow.apply_carry(store, task, SetCarryInput(carry=True, remove=True))
    task_edit_flow.apply_carry(store, task, SetCarryInput(carry=False, remove=True))
    assert (task.carry, task.carry_remove) == (False, True)
    assert "決定不再進行" in task_edit_flow.carry_invite_text(task)
    task_edit_flow.apply_carry(store, task, SetCarryInput(carry=True))
    assert (task.carry, task.carry_remove) == (True, False)


def test_member_confirms_removal(store) -> None:
    task = store.carry_tasks(store.planning_sprint_id)[0]
    task_edit_flow.apply_carry(store, task, SetCarryInput(carry=False, remove=True))
    task.carry_status = "pending"
    owner = next(m for m in store.members if m.id == task.assignee_id)
    task_lifecycle.accept(store, owner, task.id)
    assert task.carry_status == "accepted"
    assert any(n.text.endswith("已確認移除") for n in store.notifications)


def test_resend_after_switching_from_defer_to_remove(store) -> None:
    task = store.carry_tasks(store.planning_sprint_id)[0]
    task_edit_flow.apply_carry(store, task, SetCarryInput(carry=False))
    task.carry_status = "returned"
    task_negotiation.resend_carry(store, leader(store), task.id, SetCarryInput(carry=False, remove=True))
    assert (task.carry_remove, task.carry_status) == (True, "pending")
