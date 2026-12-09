"""驗收條件的 AI 判斷：結果記錄檢查時間與 PR 的 commit；沒有人工勾選"""

from types import SimpleNamespace

import pytest

from app.repo.seed import build_seed
from app.schemas.acceptance import AcceptanceCheck, AcceptanceItem, AcceptanceItemState
from app.services import acceptance_state


@pytest.fixture
def task():
    store = build_seed()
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


def test_item_state_has_no_tick_fields() -> None:
    assert set(AcceptanceItemState.model_fields) == {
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
