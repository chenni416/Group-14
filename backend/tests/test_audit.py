"""AI 稽核紀錄：每次呼叫模型都要留下提示詞、token、原始回傳、程式的修正與回給前端的內容"""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.ai import audit, schemas
from app.ai.llm import AnthropicLlm, get_llm
from app.main import app

LEADER = {"X-Demo-User": "m1"}  # main 的登入驗證不再預設身分，測試以開發用假登入的 Leader 呼叫
MINUTES = "討論對話功能\n需要保留對話紀錄\n\n手機版也要能用"


def _stub_anthropic(parsed: schemas.LlmStoryDraft) -> SimpleNamespace:
    """像真的 Anthropic SDK 一樣回傳 content（原始 JSON）、usage、stop_reason 與 model"""

    def create(**_kwargs):
        return SimpleNamespace(
            model="claude-opus-5-5",
            usage=SimpleNamespace(
                input_tokens=100, output_tokens=45, cache_creation_input_tokens=0, cache_read_input_tokens=20
            ),
            stop_reason="end_turn",
            stop_details=None,
            content=[SimpleNamespace(type="text", text=parsed.model_dump_json())],
        )

    return SimpleNamespace(messages=SimpleNamespace(create=create))


def _story(**over) -> schemas.LlmStory:
    base = dict(
        title="任務內 AI 對話",
        user_story="身為成員，我想要在任務內提問，以便釐清規格。",
        story_points=5,
        scope=["對話 API"],
        rationale="同一個使用情境",
        source_lines=[1, 2],
        depends_on=[],
        clarify=[],
    )
    return schemas.LlmStory(**{**base, **over})


@pytest.fixture
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "ai-calls.jsonl"
    monkeypatch.setattr(audit, "_log_path", lambda: path)
    yield path
    app.dependency_overrides.clear()


def _records(path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_one_record_per_request_with_everything(log_file) -> None:
    draft = schemas.LlmStoryDraft(stories=[_story(source_lines=[2, 99])])  # 99 是編造的行號
    llm = AnthropicLlm(_stub_anthropic(draft), "claude-opus-5-5", effort="medium")
    app.dependency_overrides[get_llm] = lambda: llm

    res = TestClient(app, headers=LEADER).post("/api/planning/drafts", json={"goal": "上線對話", "minutes": MINUTES})

    assert res.status_code == 200
    (rec,) = _records(log_file)
    # 請求
    assert rec["request"]["method"] == "POST" and rec["request"]["path"] == "/api/planning/drafts"
    assert rec["request"]["body"] == {"goal": "上線對話", "minutes": MINUTES}
    # 模型呼叫：提示詞、模型、token（輸入 = 一般輸入 + 快取讀取）、原始回傳
    (call,) = rec["llm_calls"]
    assert call["model"] == "claude-opus-5-5" and call["effort"] == "medium"
    assert call["schema"] == "LlmStoryDraft"
    assert "<meeting_minutes>" in call["user_message"] and call["system_prompt"]
    assert (call["prompt_tokens"], call["completion_tokens"], call["total_tokens"]) == (120, 45, 165)
    assert json.loads(call["raw_output"])["stories"][0]["title"] == "任務內 AI 對話"
    assert rec["totals"] == {"calls": 1, "prompt_tokens": 120, "completion_tokens": 45, "total_tokens": 165}
    # 程式的修正
    (adj,) = rec["adjustments"]
    assert adj["kind"] == "drop_source_lines" and adj["dropped"] == [99] and adj["after_call"] == 1
    # 回給前端的內容與 API 實際回應一致
    assert rec["response"]["status"] == 200
    assert rec["response"]["body"] == res.json()


def test_failed_anthropic_call_is_recorded_with_error(log_file) -> None:
    import anthropic
    import httpx2

    def create(**_kwargs):
        raise anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.anthropic.com"))

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    app.dependency_overrides[get_llm] = lambda: AnthropicLlm(client, "claude-opus-5-5")

    res = TestClient(app, headers=LEADER).post("/api/planning/drafts", json={"goal": "", "minutes": MINUTES})

    assert res.status_code == 504
    (rec,) = _records(log_file)
    assert "APITimeoutError" in rec["llm_calls"][0]["error"]
    assert rec["response"]["status"] == 504 and rec["response"]["body"]["code"] == "AI_TIMEOUT"


def test_requests_without_llm_call_are_not_recorded(log_file) -> None:
    TestClient(app, headers=LEADER).get("/api/health")
    TestClient(app, headers=LEADER).post("/api/planning/drafts", json={"goal": "", "minutes": "  "})  # 400，沒呼叫模型
    assert not log_file.exists()


def test_empty_log_path_disables_recording(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(audit, "_log_path", lambda: None)
    draft = schemas.LlmStoryDraft(stories=[_story()])
    app.dependency_overrides[get_llm] = lambda: AnthropicLlm(_stub_anthropic(draft), "claude-opus-5-5")
    try:
        assert (
            TestClient(app, headers=LEADER)
            .post("/api/planning/drafts", json={"goal": "", "minutes": MINUTES})
            .status_code
            == 200
        )
    finally:
        app.dependency_overrides.clear()
    assert list(tmp_path.iterdir()) == []


def test_dev_endpoint_returns_recent_newest_first(log_file) -> None:
    draft = schemas.LlmStoryDraft(stories=[_story()])
    app.dependency_overrides[get_llm] = lambda: AnthropicLlm(_stub_anthropic(draft), "claude-opus-5-5")
    client = TestClient(app, headers=LEADER)
    for goal in ("第一次", "第二次"):
        client.post("/api/planning/drafts", json={"goal": goal, "minutes": MINUTES})

    logs = client.get("/api/dev/ai-logs?limit=5").json()

    assert [r["request"]["body"]["goal"] for r in logs] == ["第二次", "第一次"]


def test_readable_html_view(log_file) -> None:
    draft = schemas.LlmStoryDraft(stories=[_story(source_lines=[2, 99])])
    app.dependency_overrides[get_llm] = lambda: AnthropicLlm(_stub_anthropic(draft), "claude-opus-5-5")
    client = TestClient(app, headers=LEADER)
    client.post("/api/planning/drafts", json={"goal": "<b>上線對話</b>", "minutes": MINUTES})

    res = client.get("/api/dev/ai-logs/view")

    assert res.status_code == 200 and res.headers["content-type"].startswith("text/html")
    html = res.text
    assert "POST /api/planning/drafts" in html and "claude-opus-5-5" in html and "165" in html
    assert "捨棄編造的來源行號" in html and "99" in html  # 程式修正以中文說明
    assert "&lt;b&gt;上線對話&lt;/b&gt;" in html and "<b>上線對話</b>" not in html  # 內容已跳脫，不會被當成 HTML


def test_readable_html_view_when_empty(log_file) -> None:
    assert "還沒有紀錄" in TestClient(app, headers=LEADER).get("/api/dev/ai-logs/view").text
