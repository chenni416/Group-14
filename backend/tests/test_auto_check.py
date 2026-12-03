"""偵測到新 commit 後自動重新判定：哪些任務會被處理（不連資料庫、不呼叫模型）"""

from datetime import UTC, datetime, timedelta

import pytest

from app.repo.seed import build_seed
from app.schemas.acceptance import AcceptanceItemState
from app.schemas.task import PullRequest
from app.services.auto_check import MIN_INTERVAL, eligible

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


@pytest.fixture
def task():
    task = next(t for t in build_seed().tasks.values() if len(t.acceptance_criteria) >= 2)
    task.state = "IN_REVIEW"
    task.pr = PullRequest(number=1, status="open", head_sha="h2")
    # 之前有人請 AI 檢查過（針對舊的 commit h1），而且是 10 分鐘前
    task.acceptance_items = [
        AcceptanceItemState(ai="met", ai_reason="x", ai_commit="h1", ai_at=(NOW - timedelta(minutes=10)).isoformat())
    ]
    return task


def test_eligible_when_checked_before_and_new_commit(task) -> None:
    assert eligible(task, NOW)


def test_never_checked_tasks_are_skipped(task) -> None:
    task.acceptance_items = [AcceptanceItemState(checked=True)]  # 只有人工勾選，沒有人請 AI 檢查過
    assert not eligible(task, NOW)
    task.acceptance_items = []
    assert not eligible(task, NOW)


def test_already_up_to_date_is_skipped(task) -> None:
    task.acceptance_items = [task.acceptance_items[0].model_copy(update={"ai_commit": "h2"})]
    assert not eligible(task, NOW)


def test_too_soon_after_the_last_check_is_skipped(task) -> None:
    recent = (NOW - MIN_INTERVAL + timedelta(seconds=30)).isoformat()
    task.acceptance_items = [task.acceptance_items[0].model_copy(update={"ai_at": recent})]
    assert not eligible(task, NOW)
    old = (NOW - MIN_INTERVAL).isoformat()
    task.acceptance_items = [task.acceptance_items[0].model_copy(update={"ai_at": old})]
    assert eligible(task, NOW)


@pytest.mark.parametrize("state", ["TODO", "DONE", "ASSIGNED", "DEFERRED"])
def test_only_in_progress_or_in_review(task, state) -> None:
    task.state = state
    assert not eligible(task, NOW)


def test_no_pr_or_missing_task() -> None:
    assert not eligible(None, NOW)
    task = next(iter(build_seed().tasks.values()))
    task.state = "IN_PROGRESS"
    task.pr = None
    assert not eligible(task, NOW)
