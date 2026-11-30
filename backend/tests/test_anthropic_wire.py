"""用真實的 Anthropic SDK 加上假的 HTTP 伺服器，驗證 `AnthropicLlm` 實際送出的請求與回應的解析。

其他測試（test_audit、test_v02_changes）用假的 client 物件；這裡讓 SDK 自己組請求、解析回應，
確認請求內容符合 API 的規定（沒有 temperature、帶 effort 與 JSON schema），不需要金鑰也不會連到網路。
"""

import json

import anthropic
import httpx2
import pytest

from app.ai import schemas as s
from app.ai.llm import AnthropicLlm
from app.core.errors import ApiError


def message(content: list[dict], stop_reason: str = "end_turn") -> dict:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 120, "output_tokens": 45},
    }


def llm_with(handler) -> tuple[AnthropicLlm, list[dict]]:
    sent: list[dict] = []

    def record(request: httpx2.Request) -> httpx2.Response:
        sent.append({"url": str(request.url), "body": json.loads(request.content)})
        return handler(request)

    client = anthropic.Anthropic(
        api_key="sk-ant-test", max_retries=0, http_client=httpx2.Client(transport=httpx2.MockTransport(record))
    )
    return AnthropicLlm(client, "claude-opus-5-5", effort="medium"), sent


def ok(payload: dict):
    return lambda _request: httpx2.Response(200, json=payload)


def test_structured_output_request_and_parsing() -> None:
    answer = s.LlmDeferral(task_ids=["S-101"], reason="容量不足")
    llm, sent = llm_with(ok(message([{"type": "text", "text": answer.model_dump_json()}])))

    result = llm.generate_json(system="你是規劃助理", user="<tasks>…</tasks>", schema=s.LlmDeferral)

    assert result == answer  # SDK 把回應解析成 pydantic 物件
    (request,) = sent
    assert request["url"].endswith("/v1/messages")
    body = request["body"]
    assert body["model"] == "claude-opus-5-5" and body["max_tokens"] == 16000
    assert body["system"] == "你是規劃助理"
    assert body["messages"] == [{"role": "user", "content": "<tasks>…</tasks>"}]
    # claude-opus-5-5 不接受取樣參數與關閉思考
    assert not {"temperature", "top_p", "top_k", "thinking"} & body.keys()
    # 思考深度與結構化輸出的 JSON schema 一起送出
    assert body["output_config"]["effort"] == "medium"
    fmt = body["output_config"]["format"]
    assert fmt["type"] == "json_schema" and fmt["schema"]["type"] == "object"
    assert {"task_ids", "reason"} <= set(fmt["schema"]["properties"])


def test_text_request_ignores_thinking_blocks() -> None:
    blocks = [{"type": "thinking", "thinking": "", "signature": "sig"}, {"type": "text", "text": "好的，我來說明。"}]
    llm, sent = llm_with(ok(message(blocks)))

    assert llm.generate_text(system="s", user="u") == "好的，我來說明。"
    body = sent[0]["body"]
    assert body["output_config"] == {"effort": "medium"} and "temperature" not in body


@pytest.mark.parametrize(
    ("stop_reason", "code", "status"),
    [("refusal", "AI_REFUSED", 422), ("max_tokens", "AI_BAD_OUTPUT", 502)],
)
def test_refusal_and_truncated_replies_become_api_errors(stop_reason: str, code: str, status: int) -> None:
    llm, _ = llm_with(ok(message([{"type": "text", "text": '{"task_ids": ['}], stop_reason)))
    with pytest.raises(ApiError) as caught:
        llm.generate_json(system="s", user="u", schema=s.LlmDeferral)
    assert (caught.value.status, caught.value.code) == (status, code)


def test_invalid_json_becomes_bad_output() -> None:
    """模型回的不是符合 schema 的 JSON：回 AI_BAD_OUTPUT，而不是讓 pydantic 的錯誤變成 500"""
    for text in ("不是 JSON", '{"task_ids": "不是清單", "reason": 1}'):
        llm, _ = llm_with(ok(message([{"type": "text", "text": text}])))
        with pytest.raises(ApiError) as caught:
            llm.generate_json(system="s", user="u", schema=s.LlmDeferral)
        assert (caught.value.status, caught.value.code) == (502, "AI_BAD_OUTPUT")


@pytest.mark.parametrize(
    ("http_status", "api_status", "code"),
    [(401, 503, "AI_NOT_CONFIGURED"), (429, 429, "AI_RATE_LIMITED"), (500, 502, "AI_UNAVAILABLE")],
)
def test_http_errors_become_api_errors(http_status: int, api_status: int, code: str) -> None:
    error = {"type": "error", "error": {"type": "api_error", "message": "boom"}}
    llm, _ = llm_with(lambda _request: httpx2.Response(http_status, json=error))
    with pytest.raises(ApiError) as caught:
        llm.generate_text(system="s", user="u")
    assert (caught.value.status, caught.value.code) == (api_status, code)
