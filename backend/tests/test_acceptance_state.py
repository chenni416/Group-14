"""驗收條件的勾選與 AI 判斷：AI 結果記錄檢查時間與 PR 的 commit；成員勾選記錄誰、何時，兩者互不影響"""

from types import SimpleNamespace

import pytest

from app.core.errors import ApiError
from app.repo.seed import build_seed
from app.schemas.acceptance import AcceptanceCheck, AcceptanceItem, AcceptanceItemState
from app.services import acceptance_state


@pytest.fixture
def store():
    return build_seed()


@pytest.fixture
def task(store):
    return next(t for t in store.tasks.values() if len(t.acceptance_criteria) >= 2)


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


def test_item_state_fields() -> None:
    assert set(AcceptanceItemState.model_fields) == {
        "checked",
        "by_id",
        "at",
        "ai",
        "ai_reason",
        "ai_at",
        "ai_commit",
        "ai_ref",
        "ai_prev",
        "ai_added",
    }


def test_normalized_items_matches_criteria_length(task) -> None:
    task.acceptance_items = []
    assert len(acceptance_state.normalized_items(task)) == len(task.acceptance_criteria)
    task.acceptance_items = [AcceptanceItemState() for _ in range(len(task.acceptance_criteria) + 3)]
    assert len(acceptance_state.normalized_items(task)) == len(task.acceptance_criteria)


def test_ai_check_records_time_commit_and_previous(task) -> None:
    task.pr = SimpleNamespace(head_sha="abc123")  # 只需要 head_sha
    acceptance_state.record_ai_check(task, _check(task, ["met", "mismatch"]))
    first, second = task.acceptance_items[0], task.acceptance_items[1]
    assert first.ai == "met" and first.ai_reason == "理由0" and first.ai_commit == "abc123" and first.ai_at
    assert second.ai == "mismatch" and second.ai_prev is None
    acceptance_state.record_ai_check(task, _check(task, ["mismatch", "mismatch"]), commit="def456")
    assert task.acceptance_items[0].ai_prev == "met" and task.acceptance_items[0].ai_commit == "def456"


def test_any_member_can_tick_and_untick(store, task) -> None:
    """任何專案成員都可以勾；記錄最後是誰、何時勾的，取消勾選時清掉"""
    member = next(m for m in store.members if m.id != task.assignee_id)
    acceptance_state.set_tick(store, member, task.id, 1, True)
    item = task.acceptance_items[1]
    assert item.checked and item.by_id == member.id and item.at
    assert len(task.acceptance_items) == len(task.acceptance_criteria)
    assert not task.acceptance_items[0].checked

    acceptance_state.set_tick(store, member, task.id, 1, False)
    item = task.acceptance_items[1]
    assert not item.checked and item.by_id is None and item.at is None


def test_tick_out_of_range_is_404(store, task) -> None:
    with pytest.raises(ApiError) as e:
        acceptance_state.set_tick(store, store.members[0], task.id, len(task.acceptance_criteria), True)
    assert e.value.status == 404


def test_ai_check_keeps_ticks_and_ticks_keep_ai(store, task) -> None:
    """AI 重新檢查不動勾選；勾選也不動 AI 的判斷"""
    me = store.members[0]
    acceptance_state.set_tick(store, me, task.id, 0, True)
    acceptance_state.record_ai_check(task, _check(task, ["unclear", "met"]))
    assert task.acceptance_items[0].checked and task.acceptance_items[0].ai == "unclear"
    acceptance_state.set_tick(store, me, task.id, 1, True)
    assert task.acceptance_items[1].ai == "met"
