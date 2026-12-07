"""S-251：Sprint Goal 未填寫時由 AI 產生（用假的 LLM，不呼叫 API）

驗收條件：
1. AI 產生的 Sprint Goal 直接成為 Sprint 的 goal
2. 只在 Sprint Goal 未填寫時產生，已填寫的不被覆蓋
3. AI 呼叫失敗時 Sprint Goal 保持空白並回傳錯誤
另外：輸入太少（Task 少於 2 張）時不呼叫 AI，避免產生空泛的句子
"""

import pytest
from fastapi.testclient import TestClient

from app.ai import schemas as s
from app.ai.llm import get_llm
from app.core.errors import ApiError
from app.main import app
from app.services.sprint_goal import clean_goal
from tests.test_ai_services import FakeLlm

LEADER = {"X-Demo-User": "m1"}
MEMBER = {"X-Demo-User": "m4"}
URL = "/api/sprints/2/goal/generate"  # 種子資料的 Sprint 2（進行中，已有任務）


class FailingLlm:
    """模擬 AI 呼叫失敗"""

    def __init__(self) -> None:
        self.calls = 0

    def generate_json(self, *, system: str, user: str, schema):
        self.calls += 1
        raise ApiError("AI 服務回應逾時，請重試", status=504, code="AI_TIMEOUT")

    def generate_text(self, *, system: str, user: str) -> str:
        raise AssertionError("不應呼叫 generate_text")


@pytest.fixture
def client():
    yield TestClient(app, headers=LEADER)
    app.dependency_overrides.pop(get_llm, None)


def use(fake):
    app.dependency_overrides[get_llm] = lambda: fake
    return fake


@pytest.fixture
def blank_goal(store):
    store.sprints[2].goal = ""
    return store


def test_generates_goal_and_writes_it_back(client, blank_goal):
    fake = use(FakeLlm(s.LlmSprintGoal(goal="「讓 Leader 能用 AI 拆解任務並取得指派推薦。」")))
    res = client.post(URL)
    assert res.status_code == 200, res.text
    assert res.json()["goal"] == "讓 Leader 能用 AI 拆解任務並取得指派推薦"
    assert blank_goal.sprints[2].goal == "讓 Leader 能用 AI 拆解任務並取得指派推薦"
    # 之後讀 Sprint 列表也看得到（看板與 Sprint 總覽顯示的就是這個欄位）
    listed = {sp["id"]: sp for sp in client.get("/api/sprints").json()}
    assert listed[2]["goal"] == "讓 Leader 能用 AI 拆解任務並取得指派推薦"
    # 輸入包含本輪的 Story 與 Task，以及專案目標
    (_schema, system, user) = fake.calls[0]
    assert "<stories_and_tasks>" in user and "Story：" in user
    assert "<project_goal>" in user
    assert "50 字以內" in system


def test_does_not_overwrite_existing_goal(client, store):
    original = store.sprints[2].goal
    assert original
    fake = use(FakeLlm(s.LlmSprintGoal(goal="不應該寫進去")))
    res = client.post(URL)
    assert res.status_code == 409
    assert res.json()["code"] == "GOAL_ALREADY_SET"
    assert store.sprints[2].goal == original
    assert fake.calls == []


def test_ai_failure_keeps_goal_blank_and_returns_error(client, blank_goal):
    failing = use(FailingLlm())
    res = client.post(URL)
    assert res.status_code == 504
    assert res.json()["code"] == "AI_TIMEOUT"
    assert blank_goal.sprints[2].goal == ""
    assert failing.calls == 1


def test_bad_output_keeps_goal_blank(client, blank_goal):
    use(FakeLlm(s.LlmSprintGoal(goal="   「」  ")))
    res = client.post(URL)
    assert res.status_code == 502
    assert res.json()["code"] == "AI_BAD_OUTPUT"
    assert blank_goal.sprints[2].goal == ""


def test_too_few_tasks_does_not_call_ai(client, blank_goal):
    keep = next(t.id for t in blank_goal.sprint_tasks(2))
    for tid in [t.id for t in blank_goal.sprint_tasks(2) if t.id != keep]:
        del blank_goal.tasks[tid]
    fake = use(FakeLlm(s.LlmSprintGoal(goal="不應該呼叫")))
    res = client.post(URL)
    assert res.status_code == 422
    assert res.json()["code"] == "AI_INSUFFICIENT_INPUT"
    assert blank_goal.sprints[2].goal == ""
    assert fake.calls == []


def test_only_leader_can_generate(blank_goal):
    use(FakeLlm(s.LlmSprintGoal(goal="讓成員能接受任務")))
    try:
        res = TestClient(app, headers=MEMBER).post(URL)
    finally:
        app.dependency_overrides.pop(get_llm, None)
    assert res.status_code == 403
    assert blank_goal.sprints[2].goal == ""


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Sprint Goal：讓成員能接受任務。", "讓成員能接受任務"),
        ("「上線通知中心」", "上線通知中心"),
        ("讓 Leader\n能審核", "讓 Leader 能審核"),
    ],
)
def test_clean_goal(raw, expected):
    assert clean_goal(raw) == expected
