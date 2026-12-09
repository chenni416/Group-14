"""任務狀態由 GitHub 的事實決定（github_sync.derive_state，純函式，不碰資料庫）"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.services.github_sync import derive_state, reopening_pr


def pr(**over):
    base = {
        "number": 7,
        "state": "open",
        "draft": False,
        "base_branch": "main",
        "review_state": "none",
        "completed_task": False,
    }
    return SimpleNamespace(**{**base, **over})


@pytest.mark.parametrize(
    ("prs", "has_commits", "expected"),
    [
        ([], False, "TODO"),
        ([], True, "IN_PROGRESS"),
        ([pr(draft=True)], False, "IN_PROGRESS"),
        ([pr()], False, "IN_REVIEW"),
        ([pr()], True, "IN_REVIEW"),
        ([pr(review_state="approved")], True, "IN_REVIEW"),
        ([pr(review_state="commented")], True, "IN_REVIEW"),
        ([pr(review_state="changes_requested")], True, "IN_PROGRESS"),
        ([pr(state="closed")], True, "IN_PROGRESS"),
        ([pr(state="merged")], True, "DONE"),
        ([pr(state="merged", base_branch="dev")], True, "IN_PROGRESS"),
        ([pr(state="merged", completed_task=True)], True, "IN_PROGRESS"),
        ([pr(state="closed"), pr(number=8)], True, "IN_REVIEW"),
        ([pr(number=8), pr(state="merged")], True, "DONE"),
    ],
)
def test_derive_state(prs, has_commits, expected) -> None:
    assert derive_state(prs, "main", has_commits=has_commits)[0] == expected


def test_reason_names_the_pr() -> None:
    state, reason = derive_state([pr(number=33)], "main", has_commits=True)
    assert state == "IN_REVIEW" and "#33" in reason


DONE_AT = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def dated(opened_days: float, **over):
    """相對於完成時間（DONE_AT）的第幾天開啟的 PR"""
    return pr(**{"merged_at": None, "opened_at": DONE_AT + timedelta(days=opened_days), **over})


def test_reopen_when_a_new_pr_is_opened_after_completion() -> None:
    new = dated(1, number=9)
    assert reopening_pr([dated(-2, number=7, state="merged", merged_at=DONE_AT), new], DONE_AT) is new


@pytest.mark.parametrize(
    ("prs", "why"),
    [
        ([dated(-1, number=8)], "完成前就已經開著的 PR 不算新的"),
        ([dated(1, draft=True)], "草稿 PR 還沒要審查"),
        ([dated(1, state="closed")], "新 PR 被關閉沒合併"),
        ([dated(1, state="merged", merged_at=DONE_AT + timedelta(days=2))], "新 PR 已經合併"),
        ([], "沒有任何 PR"),
    ],
)
def test_no_reopen(prs, why) -> None:
    assert reopening_pr(prs, DONE_AT) is None, why


def test_reopen_uses_last_merge_time_when_completed_at_is_unknown() -> None:
    merged = dated(-2, number=7, state="merged", merged_at=DONE_AT)
    assert reopening_pr([merged, dated(1, number=9)], None).number == 9
    assert reopening_pr([merged, dated(-1, number=8)], None) is None
    assert reopening_pr([dated(1)], None) is None  # 沒有完成時間、也沒有合併紀錄：不退回
