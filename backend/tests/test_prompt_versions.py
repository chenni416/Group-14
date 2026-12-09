"""Living Prompt：依選擇的驗收條件產生、記住產生時的進度、舊格式的版本仍可讀取"""

import pytest

from app.core.errors import ApiError
from app.repo.memory import PromptVersion
from app.repo.seed import build_seed
from app.schemas.acceptance import AcceptanceItemState
from app.services import task_flow


@pytest.fixture
def setup():
    store = build_seed()
    task = next(t for t in store.tasks.values() if len(t.acceptance_criteria) >= 2)
    task.acceptance_criteria = ["條件甲", "條件乙", "條件丙"]
    task.assignee_id = "m2"
    members = {m.id: m for m in store.members}
    return store, task, members["m2"], members["m3"]


def test_first_version_lists_every_criterion(setup) -> None:
    store, task, owner, _ = setup
    state = task_flow.get_prompt(store, task.id, owner)
    assert len(state.versions) == 1 and state.meta[0].scope is None
    assert "驗收條件：" in state.versions[0] and "3. 條件丙" in state.versions[0]


def test_first_line_names_the_branch(setup) -> None:
    """第一版 Prompt 的開頭寫明 branch 名稱與任務（不只有任務編號）；沒有 branch 時維持原本的開頭"""
    store, task, owner, _ = setup
    task.branch = "feat/S221-planning-split"
    first = task_flow.get_prompt(store, task.id, owner).versions[0][0]
    assert first == f"你正在 branch「feat/S221-planning-split」上協助完成任務 {task.id}：{task.title}"

    task.branch = ""
    assert task_flow.get_prompt(store, task.id, owner).versions[0][0] == f"你正在協助完成任務 {task.id}：{task.title}"


def test_generate_for_selected_criteria_remembers_progress(setup) -> None:
    store, task, owner, _ = setup
    task.acceptance_items = [AcceptanceItemState(ai="met"), AcceptanceItemState(ai="unclear"), AcceptanceItemState()]
    state = task_flow.generate_prompt(store, task.id, [1, 2], owner)
    lines = state.versions[1]
    assert state.current == 1 and state.meta[1].scope == [1, 2] and state.meta[1].done == [0]
    assert "這次要完成的驗收條件：" in lines
    assert "2. 條件乙" in lines and "3. 條件丙" in lines and "1. 條件甲" not in lines  # 編號維持原本的條件編號
    assert "已經完成、不用再做：第 1 條" in lines


def test_selecting_everything_is_the_same_as_no_scope(setup) -> None:
    store, task, owner, _ = setup
    state = task_flow.generate_prompt(store, task.id, [2, 0, 1], owner)
    assert state.meta[1].scope is None and "驗收條件：" in state.versions[1]


def test_generate_keeps_clarifications_and_drops_reverted_versions(setup) -> None:
    store, task, owner, _ = setup
    thread = store.thread(task.id)
    thread.clarifications = [
        PromptVersion(),
        PromptVersion(additions=["用 HMAC"]),
        PromptVersion(additions=["用 HMAC", "舊的"]),
    ]
    thread.cursor = 1  # 使用者還原到第 2 版之後再產生：第 3 版被捨棄
    state = task_flow.generate_prompt(store, task.id, [0], owner)
    assert len(state.versions) == 3 and state.current == 2
    assert "- 用 HMAC" in state.versions[2] and "- 舊的" not in state.versions[2]


def test_validation_and_permission(setup) -> None:
    store, task, owner, other = setup
    for bad in ([], [5], [-1]):
        with pytest.raises(ApiError) as e:
            task_flow.generate_prompt(store, task.id, bad, owner)
        assert e.value.status == 422
    with pytest.raises(ApiError) as e:
        task_flow.generate_prompt(store, task.id, [0], other)
    assert e.value.status == 403


def test_version_json_is_backward_compatible() -> None:
    assert PromptVersion.from_json(["舊的釐清"]) == PromptVersion(additions=["舊的釐清"])
    assert PromptVersion(additions=["舊的釐清"]).to_json() == ["舊的釐清"]  # 沒有範圍與進度時維持舊格式
    new = PromptVersion(additions=["a"], scope=[1], done=[0])
    assert PromptVersion.from_json(new.to_json()) == new
