"""LLM 封裝層：所有 AI 功能都透過 `LlmClient` 呼叫模型，不直接依賴任何供應商的 SDK。

- 正式環境：`AnthropicLlm`（Claude；結構化輸出用 `output_config.format` 的 JSON schema，回傳已驗證的 pydantic 物件）
- 測試：用 FastAPI 的 dependency_overrides 換成假的 LlmClient，不需要 API 金鑰

Claude 的注意事項（預設模型 claude-sonnet-5-5；claude-opus-5-5 的規則相同）：
- 不傳 temperature、top_p、top_k：這個模型不接受非預設值（會 400），輸出的穩定度靠提示詞與結構化輸出
- 不傳 thinking：思考預設開啟，用 `output_config.effort` 控制深度（見 `ANTHROPIC_EFFORT`）
- 不用 assistant prefill（會 400），格式一律靠結構化輸出約束
- 安全機制拒絕回答時 `stop_reason` 是 `refusal`，這裡轉成 `AI_REFUSED`
"""

import logging
import time
from functools import lru_cache
from typing import Annotated, Any, Protocol, TypeVar

import anthropic
from fastapi import Depends
from pydantic import BaseModel, ValidationError

from app.ai import audit
from app.core.config import get_settings
from app.core.errors import ApiError

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LlmClient(Protocol):
    def generate_json(self, *, system: str, user: str, schema: type[T]) -> T:
        """依 schema 產生結構化輸出"""
        ...

    def generate_text(self, *, system: str, user: str) -> str:
        """產生純文字回覆"""
        ...


class AnthropicLlm:
    def __init__(
        self, client: anthropic.Anthropic, model: str, *, effort: str = "medium", max_tokens: int = 16000
    ) -> None:
        self._client = client
        self._model = model
        self._effort = effort
        self._max_tokens = max_tokens

    def _params(self, system: str, user: str) -> dict[str, Any]:
        return {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"effort": self._effort},
        }

    def generate_json(self, *, system: str, user: str, schema: type[T]) -> T:
        """結構化輸出：請模型照 schema 回覆 JSON，再自己驗證。
        不用 SDK 的 `messages.parse`：它在回覆被拒絕或截斷時會直接丟出 pydantic 的錯誤，
        來不及先看 `stop_reason`，也沒有機會把這次呼叫寫進稽核紀錄"""
        params = self._params(system, user)
        params["output_config"] = {
            **params["output_config"],
            "format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)},
        }
        t0 = time.perf_counter()
        try:
            res = self._client.messages.create(**params)
        except anthropic.APIError as exc:
            self._audit("json", system, user, schema.__name__, t0, error=f"{type(exc).__name__}: {exc}")
            raise _to_api_error(exc) from exc
        text = _text(res)
        self._audit("json", system, user, schema.__name__, t0, res=res, output=text)
        if res.stop_reason == "refusal":
            raise ApiError("AI 無法處理這份內容，請調整後再試", status=422, code="AI_REFUSED")
        if res.stop_reason == "max_tokens":
            raise ApiError("AI 的回覆太長被截斷，請縮短內容後再試", status=502, code="AI_BAD_OUTPUT")
        try:
            parsed = schema.model_validate_json(text)
        except ValidationError as exc:
            log.warning("AI 回傳的 JSON 不符合 %s：%s", schema.__name__, exc)
            raise ApiError("AI 回傳的格式不正確，請重試", status=502, code="AI_BAD_OUTPUT") from exc
        self._log_usage(res)
        return parsed

    def generate_text(self, *, system: str, user: str) -> str:
        t0 = time.perf_counter()
        try:
            res = self._client.messages.create(**self._params(system, user))
        except anthropic.APIError as exc:
            self._audit("text", system, user, None, t0, error=f"{type(exc).__name__}: {exc}")
            raise _to_api_error(exc) from exc
        text = _text(res)
        self._audit("text", system, user, None, t0, res=res, output=text)
        if res.stop_reason == "refusal":
            raise ApiError("AI 無法處理這份內容，請調整後再試", status=422, code="AI_REFUSED")
        self._log_usage(res)
        return text

    def _audit(
        self,
        kind: str,
        system: str,
        user: str,
        schema_name: str | None,
        t0: float,
        *,
        res: Any = None,
        output: str | None = None,
        error: str | None = None,
    ) -> None:
        """寫入稽核紀錄（app/ai/audit.py）：提示詞、模型、token、模型原始回傳、耗時、錯誤。
        欄位名稱沿用先前的格式（prompt_tokens、completion_tokens、finish_reason），讓舊的紀錄與分析工具仍能讀"""
        usage = getattr(res, "usage", None)
        prompt = _prompt_tokens(usage)
        completion = getattr(usage, "output_tokens", None)
        details = getattr(res, "stop_details", None)
        audit.llm_call(
            kind=kind,
            schema=schema_name,
            model=getattr(res, "model", None) or self._model,
            effort=self._effort,
            system_prompt=system,
            user_message=user,
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=None if prompt is None or completion is None else prompt + completion,
            finish_reason=getattr(res, "stop_reason", None),
            raw_output=output,
            refusal=getattr(details, "explanation", None) or getattr(details, "category", None),
            duration_ms=round((time.perf_counter() - t0) * 1000),
            error=error,
        )

    def _log_usage(self, res: Any) -> None:
        usage = getattr(res, "usage", None)
        if usage:
            log.info("llm usage model=%s in=%s out=%s", self._model, _prompt_tokens(usage), usage.output_tokens)


def _text(res: Any) -> str:
    """回覆中所有文字區塊接起來（思考區塊與其他區塊不算）"""
    return "".join(b.text for b in getattr(res, "content", None) or [] if getattr(b, "type", None) == "text")


def _prompt_tokens(usage: Any) -> int | None:
    """輸入 token：Claude 把一般輸入與快取寫入、快取讀取分開計算，這裡加總成總輸入量"""
    if usage is None:
        return None
    parts = [
        getattr(usage, n, None) for n in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    ]
    return sum(p for p in parts if p) if any(p is not None for p in parts) else None


def _to_api_error(exc: anthropic.APIError) -> ApiError:
    log.warning("Anthropic 呼叫失敗：%s", exc)
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return ApiError("AI 服務的金鑰無效或沒有權限，請檢查 ANTHROPIC_API_KEY", status=503, code="AI_NOT_CONFIGURED")
    if isinstance(exc, anthropic.RateLimitError):
        return ApiError("AI 服務目前較忙碌，請稍後再試", status=429, code="AI_RATE_LIMITED")
    if isinstance(exc, anthropic.APITimeoutError):
        return ApiError("AI 服務回應逾時，請重試", status=504, code="AI_TIMEOUT")
    return ApiError("AI 服務暫時無法使用", status=502, code="AI_UNAVAILABLE")


@lru_cache
def get_llm() -> LlmClient:
    settings = get_settings()
    if not settings.anthropic_api_key:
        raise ApiError("尚未設定 ANTHROPIC_API_KEY", status=503, code="AI_NOT_CONFIGURED")
    client = anthropic.Anthropic(
        api_key=settings.anthropic_api_key, timeout=settings.anthropic_timeout_seconds, max_retries=2
    )
    return AnthropicLlm(
        client, settings.anthropic_model, effort=settings.anthropic_effort, max_tokens=settings.anthropic_max_tokens
    )


Llm = Annotated[LlmClient, Depends(get_llm)]
