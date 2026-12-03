"""驗收條件的修改：Leader 直接改、其他人只能建議、護欄、通知、只重置被改的那一條"""

import pytest

from app.core.errors import ApiError
from app.repo.seed import build_seed
from app.schemas.acceptance import AcceptanceItemState
from app.schemas.criteria import CriteriaChangeInput, DecideCriteriaChangeInput
from app.services import criteria_change


@pytest.fixture
def setup():
    store = build_seed()
    task = next(t for t in store.tasks.values() if len(t.acceptance_criteria) >= 2)
    task.acceptance_criteria = ["條件甲", "條件乙", "條件丙"]
    task.assignee_id = "m2"
    task.state = "IN_PROGRESS"
    task.acceptance_items = [
        AcceptanceItemState(checked=True, by_id="m2"),
        AcceptanceItemState(checked=True, by_id="m2", ai="met", ai_reason="x"),
        AcceptanceItemState(ai="unclear"),
    ]
    members = {m.id: m for m in store.members}
    leader = next(m for m in store.members if m.role == "Leader")
    return store, task, members, leader


def body(op="replace", position=1, text="新的條件乙", reason="實作時發現原本寫錯了") -> CriteriaChangeInput:
    return CriteriaChangeInput(op=op, position=position, text=text, reason=reason)


def test_leader_replace_applies_and_resets_only_that_item(setup) -> None:
    store, task, _, leader = setup
    change = criteria_change.propose(store, leader, task.id, body())
    assert (change.kind, change.status, change.revision) == ("edit", "applied", 1)
    assert task.acceptance_criteria == ["條件甲", "新的條件乙", "條件丙"]
    assert task.acceptance_items[0].checked  # 沒被改的條件，勾選保留
    assert task.acceptance_items[1] == AcceptanceItemState()  # 被改的那條重置（勾選與 AI 判斷）
    assert task.acceptance_items[2].ai == "unclear"
    assert any(n.to_id == "m2" and "驗收條件已修改" in n.text and "實作時發現" in n.text for n in store.notifications)
    second = criteria_change.propose(store, leader, task.id, body(position=0, text="新的條件甲"))
    assert second.revision == 2


def test_leader_add_and_remove(setup) -> None:
    store, task, _, leader = setup
    criteria_change.propose(store, leader, task.id, body(op="add", position=None, text="條件丁"))
    assert task.acceptance_criteria[-1] == "條件丁" and len(task.acceptance_items) == 4
    criteria_change.propose(store, leader, task.id, body(op="remove", position=0, text=""))
    assert task.acceptance_criteria == ["條件乙", "條件丙", "條件丁"]
    assert task.acceptance_items[0].ai == "met"  # 原本的第 2 條往前移，狀態跟著走


def test_guards(setup) -> None:
    store, task, _, leader = setup
    for bad, status in [
        (body(reason=" "), 422),  # 一定要寫原因
        (body(text="條"), 422),  # 太短
        (body(text="條件甲"), 422),  # 和別條重複
        (body(position=9), 404),
        (body(op="add", position=None, text=""), 422),
    ]:
        with pytest.raises(ApiError) as e:
            criteria_change.propose(store, leader, task.id, bad)
        assert e.value.status == status
    task.acceptance_criteria = ["只剩一條"]
    with pytest.raises(ApiError) as e:
        criteria_change.propose(store, leader, task.id, body(op="remove", position=0, text=""))
    assert "至少要保留" in e.value.message
    for state in ("DONE", "DEFERRED", "AI_DRAFT", "PENDING_MEMBER"):
        task.state = state
        with pytest.raises(ApiError) as e:
            criteria_change.propose(store, leader, task.id, body(position=0))
        assert e.value.code == "INVALID_STATE"


def test_member_can_only_suggest(setup) -> None:
    store, task, members, leader = setup
    change = criteria_change.propose(store, members["m2"], task.id, body())
    assert (change.kind, change.status, change.revision) == ("suggestion", "pending", None)
    assert task.acceptance_criteria[1] == "條件乙"  # 還沒有生效
    assert any(n.to_id == leader.id and "建議修改驗收條件" in n.text for n in store.notifications)
    with pytest.raises(ApiError) as e:  # 和這個任務無關的成員
        criteria_change.propose(store, members["m3"], task.id, body())
    assert e.value.status == 403


def test_pending_suggestions_are_limited(setup) -> None:
    store, task, members, _ = setup
    for i in range(3):
        criteria_change.propose(store, members["m2"], task.id, body(position=i, text=f"新的條件{i}"))
    with pytest.raises(ApiError) as e:
        criteria_change.propose(store, members["m2"], task.id, body(op="add", position=None, text="又一個"))
    assert e.value.status == 409


def test_leader_accepts_and_requester_is_notified(setup) -> None:
    store, task, members, leader = setup
    change = criteria_change.propose(store, members["m2"], task.id, body())
    done = criteria_change.decide(store, leader, task.id, change.id, DecideCriteriaChangeInput(accept=True))
    assert done.status == "applied" and done.revision == 1 and done.decided_by == leader.id
    assert task.acceptance_criteria[1] == "新的條件乙" and task.acceptance_items[1] == AcceptanceItemState()
    assert any(n.to_id == "m2" and "驗收條件已修改" in n.text for n in store.notifications)
    with pytest.raises(ApiError) as e:  # 不能重複處理
        criteria_change.decide(store, leader, task.id, change.id, DecideCriteriaChangeInput(accept=False))
    assert e.value.status == 409


def test_leader_declines_with_note(setup) -> None:
    store, task, members, leader = setup
    change = criteria_change.propose(store, members["m2"], task.id, body())
    done = criteria_change.decide(
        store, leader, task.id, change.id, DecideCriteriaChangeInput(accept=False, note="這條要維持")
    )
    assert done.status == "declined" and done.revision is None
    assert task.acceptance_criteria[1] == "條件乙"
    assert any(n.to_id == "m2" and "沒有採用" in n.text and "這條要維持" in n.text for n in store.notifications)


def test_only_leader_decides_and_stale_suggestion_is_rejected(setup) -> None:
    store, task, members, leader = setup
    change = criteria_change.propose(store, members["m2"], task.id, body())
    with pytest.raises(ApiError) as e:
        criteria_change.decide(store, members["m2"], task.id, change.id, DecideCriteriaChangeInput(accept=True))
    assert e.value.status == 403
    # Leader 在這之間先直接改了同一條：舊的建議不能再套用到新的內容上
    criteria_change.propose(store, leader, task.id, body(text="Leader 的版本", reason="先改了"))
    with pytest.raises(ApiError) as e:
        criteria_change.decide(store, leader, task.id, change.id, DecideCriteriaChangeInput(accept=True))
    assert e.value.status == 409 and "被改過" in e.value.message


def test_review_approvals_are_cleared_when_criteria_change(setup) -> None:
    store, task, _, leader = setup
    task.state = "IN_REVIEW"
    task.approvals = ["m3"]
    criteria_change.propose(store, leader, task.id, body())
    assert task.approvals == []


def test_history_lists_newest_first(setup) -> None:
    store, task, members, leader = setup
    criteria_change.propose(store, leader, task.id, body(position=0, text="新甲"))
    criteria_change.propose(store, members["m2"], task.id, body(position=2, text="新丙"))
    history = criteria_change.list_changes(store, task.id)
    assert [c.status for c in history] == ["pending", "applied"]
