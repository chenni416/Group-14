"""階段 1：合併就完成的任務補審查（E1）、CI 沒過時送審通知（E2）"""

import pytest

from app.core.errors import ApiError
from app.repo.seed import build_seed
from app.schemas.task import RetroactiveReviewBody
from app.services import task_lifecycle


@pytest.fixture
def merged():
    store = build_seed()
    task = next(t for t in store.tasks.values() if t.acceptance_criteria)
    members = {m.id: m for m in store.members}
    leader = next(m for m in store.members if m.role == "Leader")
    task.assignee_id = next(m.id for m in store.members if m.id != leader.id)
    task.state = "DONE"
    task.completion_source = "github_merge"
    return store, task, leader, members


def test_leader_can_review_afterwards(merged) -> None:
    store, task, leader, _ = merged
    out = task_lifecycle.retroactive_review(store, leader, task.id, RetroactiveReviewBody(note="對照 PR 看過，符合"))
    assert out.completion_source == "review" and out.state == "DONE"
    rec = [r for r in store.records if r.task_id == task.id][-1]
    assert (
        rec.decision == "approved" and rec.reviewer_id == leader.id and len(rec.items) == len(task.acceptance_criteria)
    )
    assert any(n.to_id == task.assignee_id and "補上" in n.text for n in store.notifications)


def test_only_leader_and_not_own_task(merged) -> None:
    store, task, leader, members = merged
    with pytest.raises(ApiError) as e:
        task_lifecycle.retroactive_review(store, members[task.assignee_id], task.id, RetroactiveReviewBody(note="x"))
    assert e.value.status == 403
    task.assignee_id = leader.id
    with pytest.raises(ApiError) as e:
        task_lifecycle.retroactive_review(store, leader, task.id, RetroactiveReviewBody(note="x"))
    assert e.value.status == 403


def test_needs_note_and_unreviewed_task(merged) -> None:
    store, task, leader, _ = merged
    with pytest.raises(ApiError) as e:
        task_lifecycle.retroactive_review(store, leader, task.id, RetroactiveReviewBody(note="  "))
    assert e.value.status == 422
    task.completion_source = "review"
    with pytest.raises(ApiError) as e:
        task_lifecycle.retroactive_review(store, leader, task.id, RetroactiveReviewBody(note="ok"))
    assert e.value.code == "INVALID_STATE"


def test_send_to_review_mentions_failed_ci() -> None:
    store = build_seed()
    leader = next(m for m in store.members if m.role == "Leader")
    task = next(t for t in store.tasks.values() if t.state == "TODO")
    task.assignee_id = next(m.id for m in store.members if m.id != leader.id)
    task.policy = task.policy.model_copy(update={"mode": "leader"})
    task_lifecycle.send_to_review(store, task, extra="，CI 未通過")
    assert any("CI 未通過" in n.text for n in store.notifications if n.to_id == leader.id and n.type == "review")
