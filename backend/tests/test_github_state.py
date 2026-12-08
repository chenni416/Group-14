"""任務狀態由 GitHub 的事實決定（github_sync.derive_state，純函式，不碰資料庫）"""

from types import SimpleNamespace

import pytest

from app.services.github_sync import derive_state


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
