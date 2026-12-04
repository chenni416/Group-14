"""驗收條件的勾選與 AI 判斷：負責人與審查者都能勾（開發中就可以），其他人與錯誤狀態會被擋下"""

from types import SimpleNamespace

import pytest

from app.core.errors import ApiError
from app.repo.seed import build_seed
from app.schemas.acceptance import AcceptanceCheck, AcceptanceItem, AcceptanceItemState
from app.services import acceptance_ticks


@pytest.fixture
def setup():
    store = build_seed()
    task = next(t for t in store.tasks.values() if len(t.acceptance_criteria) >= 2)
    members = {m.id: m for m in store.members}
    task.assignee_id = "m2"
    task.state = "IN_REVIEW"
    task.policy = task.policy.model_copy(update={"mode": "leader"})
    task.reviewer_id = "m1"
    return store, task, members


def test_assignee_can_tick_and_untick(setup) -> None:
    store, task, members = setup
    acceptance_ticks.set_tick(store, members["m2"], task.id, 0, True)
    assert task.acceptance_items[0].checked and task.acceptance_items[0].by_id == "m2"
    assert len(task.acceptance_items) == len(task.acceptance_criteria)
    acceptance_ticks.set_tick(store, members["m2"], task.id, 0, False)
    assert task.acceptance_items[0] == AcceptanceItemState()


def test_can_tick_while_in_progress_without_delivery(setup) -> None:
    """階段 2：開發中、還沒送審也能勾，不必等到有交付資料"""
    store, task, members = setup
    task.state = "IN_PROGRESS"
    task.delivery = None
    acceptance_ticks.set_tick(store, members["m2"], task.id, 1, True)
    assert task.acceptance_items[1].checked


def test_reviewer_can_tick(setup) -> None:
    store, task, members = setup
    acceptance_ticks.set_tick(store, members["m1"], task.id, 1, True)
    assert task.acceptance_items[1].by_id == "m1"


def test_other_member_cannot_tick(setup) -> None:
    store, task, members = setup
    with pytest.raises(ApiError) as e:
        acceptance_ticks.set_tick(store, members["m3"], task.id, 0, True)
    assert e.value.status == 403


def test_invalid_index_and_states(setup) -> None:
    store, task, members = setup
    with pytest.raises(ApiError) as e:
        acceptance_ticks.set_tick(store, members["m2"], task.id, 99, True)
    assert e.value.status == 404
    for state in ("TODO", "DONE", "ASSIGNED"):
        task.state = state
        with pytest.raises(ApiError) as e:
            acceptance_ticks.set_tick(store, members["m2"], task.id, 0, True)
        assert e.value.code == "INVALID_STATE"


def _check(task, verdicts) -> AcceptanceCheck:
    return AcceptanceCheck(
        task_id=task.id,
        items=[
            AcceptanceItem(ac=ac, ai=v, evidence=f"理由{i}", reviewer=None, note="")
            for i, (ac, v) in enumerate(zip(task.acceptance_criteria, verdicts, strict=False))
        ],
        deliverables_complete=True,
        missing_deliverables=[],
        goal_match=[],
        tests="none",
        test_summary="",
        unfinished=[],
        questions=[],
        changed_files=[],
        summary="",
    )


def test_ai_check_is_recorded_without_touching_ticks(setup) -> None:
    store, task, members = setup
    acceptance_ticks.set_tick(store, members["m2"], task.id, 0, True)
    task.pr = SimpleNamespace(head_sha="abc123")  # 只需要 head_sha
    acceptance_ticks.record_ai_check(task, _check(task, ["met", "mismatch"]))
    first, second = task.acceptance_items[0], task.acceptance_items[1]
    assert first.checked and first.ai == "met" and first.ai_reason == "理由0" and first.ai_commit == "abc123"
    assert not second.checked and second.ai == "mismatch" and second.ai_at
