"""驗收條件的修改：每位成員都能直接改、護欄、通知、只重置被改的那一條、修改紀錄"""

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
        AcceptanceItemState(ai="met", ai_reason="y"),
        AcceptanceItemState(ai="met", ai_reason="x"),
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
    assert task.acceptance_items[0].ai == "met"  # 沒被改的條件，AI 判斷保留
    assert task.acceptance_items[1] == AcceptanceItemState()  # 被改的那條重置（AI 判斷）
    assert task.acceptance_items[2].ai == "unclear"
    assert any(n.to_id == "m2" and "修改了驗收條件" in n.text and "實作時發現" in n.text for n in store.notifications)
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


def test_any_member_edits_directly_without_leader_approval(setup) -> None:
    store, task, members, leader = setup
    # 負責人
    change = criteria_change.propose(store, members["m2"], task.id, body())
    assert (change.kind, change.status, change.revision, change.requested_by) == ("edit", "applied", 1, "m2")
    assert task.acceptance_criteria[1] == "新的條件乙"  # 立刻生效
    # 和這個任務無關的成員也可以改
    other = next(m for m in store.members if m.id not in ("m2", leader.id))
    again = criteria_change.propose(store, other, task.id, body(position=0, text="別人改的條件甲", reason=""))
    assert (again.status, again.revision, again.requested_by) == ("applied", 2, other.id)
    assert task.acceptance_criteria[0] == "別人改的條件甲"


def test_reason_is_optional_but_recorded(setup) -> None:
    store, task, members, _ = setup
    change = criteria_change.propose(store, members["m2"], task.id, body(reason=""))
    assert change.reason == "" and change.status == "applied"
    with_reason = criteria_change.propose(store, members["m2"], task.id, body(position=0, text="甲二", reason="換說法"))
    assert with_reason.reason == "換說法"


def test_assignee_and_leaders_are_notified_but_not_the_editor(setup) -> None:
    store, task, members, leader = setup
    other = next(m for m in store.members if m.id not in ("m2", leader.id))
    criteria_change.propose(store, other, task.id, body(reason="想改"))
    to = {n.to_id for n in store.notifications if "修改了驗收條件" in n.text}
    assert "m2" in to and leader.id in to and other.id not in to


def test_legacy_pending_suggestion_can_still_be_decided_by_any_member(setup) -> None:
    store, task, members, leader = setup
    from app.schemas.criteria import CriteriaChange

    legacy = CriteriaChange(
        id="legacy-1",
        task_id=task.id,
        kind="suggestion",
        op="replace",
        position=1,
        old_text="條件乙",
        new_text="舊版建議的內容",
        reason="舊版",
        status="pending",
        requested_by="m2",
        created_at="2026-12-01T00:00:00+00:00",
    )
    store.criteria_changes.append(legacy)
    done = criteria_change.decide(store, members["m2"], task.id, legacy.id, DecideCriteriaChangeInput(accept=True))
    assert done.status == "applied" and task.acceptance_criteria[1] == "舊版建議的內容"
    with pytest.raises(ApiError) as e:  # 不能重複處理
        criteria_change.decide(store, leader, task.id, legacy.id, DecideCriteriaChangeInput(accept=False))
    assert e.value.status == 409


def test_legacy_stale_suggestion_is_rejected(setup) -> None:
    store, task, members, leader = setup
    from app.schemas.criteria import CriteriaChange

    legacy = CriteriaChange(
        id="legacy-2",
        task_id=task.id,
        kind="suggestion",
        op="replace",
        position=1,
        old_text="條件乙",
        new_text="舊版建議",
        reason="舊版",
        status="pending",
        requested_by="m2",
        created_at="2026-12-01T00:00:00+00:00",
    )
    store.criteria_changes.append(legacy)
    criteria_change.propose(store, leader, task.id, body(text="之後直接改的版本"))  # 同一條先被改過
    with pytest.raises(ApiError) as e:
        criteria_change.decide(store, leader, task.id, legacy.id, DecideCriteriaChangeInput(accept=True))
    assert e.value.status == 409 and "被改過" in e.value.message


def test_history_lists_newest_first_with_author(setup) -> None:
    store, task, members, leader = setup
    criteria_change.propose(store, leader, task.id, body(position=0, text="新甲"))
    criteria_change.propose(store, members["m2"], task.id, body(position=2, text="新丙"))
    history = criteria_change.list_changes(store, task.id)
    assert [(c.requested_by, c.status, c.revision) for c in history] == [
        ("m2", "applied", 2),
        (leader.id, "applied", 1),
    ]
    assert [c.old_text for c in history] == ["條件丙", "條件甲"]  # 保留修改前的內容，可以追溯
