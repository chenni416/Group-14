import pytest

from app.main import app
from app.repo import get_store
from app.repo.seed import build_seed
from app.services import ai_limits, scope_check, task_guard


@pytest.fixture(autouse=True)
def store():
    """每個測試都用全新的假資料，互不影響"""
    fresh = build_seed()
    app.dependency_overrides[get_store] = lambda: fresh
    yield fresh
    app.dependency_overrides.pop(get_store, None)


@pytest.fixture(autouse=True)
def fresh_limits():
    """AI 頻率限制、「剛新增過」的記錄與新 commit 範圍檢查的記憶都放在記憶體，每個測試開始前清空，避免互相影響"""
    ai_limits.ai_limiter.reset()
    task_guard.demo_recent.clear()
    scope_check.memory.reset()
    yield
    ai_limits.ai_limiter.reset()
    task_guard.demo_recent.clear()
    scope_check.memory.reset()
