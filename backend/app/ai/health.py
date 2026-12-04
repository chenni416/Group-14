"""AI 服務狀態檢查：只列出模型清單（不產生內容、不花 token），讓畫面在金鑰失效或服務異常時先提醒使用者。

結果快取 60 秒，避免每個使用者每次開頁都打一次 Anthropic。回傳的訊息不含金鑰內容。
"""

import time
from typing import Literal, TypedDict

import anthropic

from app.core.config import get_settings

Status = Literal["ok", "not_configured", "invalid_key", "busy", "unavailable"]
CACHE_SECONDS = 60.0


class AiHealth(TypedDict):
    status: Status
    message: str


_cache: tuple[float, AiHealth] | None = None


def _probe() -> AiHealth:
    settings = get_settings()
    if not settings.anthropic_api_key:
        return {"status": "not_configured", "message": "尚未設定 ANTHROPIC_API_KEY，AI 功能暫時無法使用。"}
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key, timeout=8.0, max_retries=0)
    try:
        client.models.list(limit=1)
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        return {
            "status": "invalid_key",
            "message": (
                "AI 金鑰無效或已失效，AI 功能暫時無法使用。"
                "請檢查後端的 ANTHROPIC_API_KEY（也要確認電腦的環境變數沒有蓋掉它）。"
            ),
        }
    except anthropic.RateLimitError:
        return {"status": "busy", "message": "AI 服務目前較忙碌，AI 功能可能比較慢或暫時失敗，請稍後再試。"}
    except anthropic.APIError:
        return {"status": "unavailable", "message": "目前連不上 AI 服務，AI 功能暫時無法使用。"}
    return {"status": "ok", "message": ""}


def check(*, force: bool = False) -> AiHealth:
    global _cache
    now = time.monotonic()
    if not force and _cache and now - _cache[0] < CACHE_SECONDS:
        return _cache[1]
    result = _probe()
    _cache = (now, result)
    return result
