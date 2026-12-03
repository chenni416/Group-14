"""AI 狀態檢查：沒有金鑰、金鑰無效、服務正常、服務異常，回傳的訊息不含金鑰"""

import anthropic
import httpx
import pytest

from app.ai import health
from app.core.config import get_settings


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch):
    health._cache = None
    get_settings.cache_clear()
    yield
    health._cache = None
    get_settings.cache_clear()


def _error(cls, status: int):
    req = httpx.Request("GET", "https://api.anthropic.com/v1/models")
    return cls("x", response=httpx.Response(status, request=req), body=None)


def _client_raising(monkeypatch: pytest.MonkeyPatch, exc: Exception | None):
    class Models:
        def list(self, **_):
            if exc:
                raise exc

    class Client:
        def __init__(self, **_):
            self.models = Models()

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-secret")
    monkeypatch.setattr(health.anthropic, "Anthropic", Client)


def test_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert health.check(force=True)["status"] == "not_configured"


def test_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    _client_raising(monkeypatch, None)
    assert health.check(force=True) == {"status": "ok", "message": ""}


def test_invalid_key_does_not_leak_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    _client_raising(monkeypatch, _error(anthropic.AuthenticationError, 401))
    result = health.check(force=True)
    assert result["status"] == "invalid_key"
    assert "sk-ant" not in result["message"]


def test_busy_and_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    _client_raising(monkeypatch, _error(anthropic.RateLimitError, 429))
    assert health.check(force=True)["status"] == "busy"
    _client_raising(monkeypatch, _error(anthropic.InternalServerError, 500))
    assert health.check(force=True)["status"] == "unavailable"


def test_result_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    _client_raising(monkeypatch, None)
    assert health.check(force=True)["status"] == "ok"
    _client_raising(monkeypatch, _error(anthropic.AuthenticationError, 401))
    assert health.check()["status"] == "ok"  # 快取內不重打
