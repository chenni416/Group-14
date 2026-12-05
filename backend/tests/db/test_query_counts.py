"""ProjectStore 的查詢次數基準（S-121）。

連 Supabase 時每次查詢都要跨海來回一趟（約 72 ms），查詢次數直接決定 API 有多慢。
這個測試記錄經過 ProjectStore 的代表性 API 目前查了幾次資料庫：
- 次數超過 BASELINE：測試失敗（不小心讓 API 變慢了）
- 次數比 BASELINE 少：測試通過，把 BASELINE 改成新的數字，鎖住優化的成果

看實際次數：uv run pytest tests/db/test_query_counts.py -s
"""

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from tests.auth_helpers import bearer, make_token, use_fake_supabase

client = TestClient(app)

# 每支 API 最多可以查幾次資料庫（包含登入身份、專案權限檢查）
BASELINE = {
    "POST /api/tasks": 25,
    "PATCH /api/tasks/S-101": 25,
    "POST /api/tasks/drafts/approve": 27,
    "GET /api/tasks": 23,
    "GET /api/execution-plans": 23,
    "GET /api/tasks/S-101/chat": 24,
    "POST /api/tasks/S-101/accept": 27,
}


@pytest.fixture(autouse=True)
def setup(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def count_queries(db: Session, call: Callable[[], object]) -> int:
    """執行 call，回傳期間送給資料庫的 SQL 數量"""
    statements: list[str] = []

    def on_execute(conn, cursor, statement, *args) -> None:  # noqa: ANN001
        statements.append(statement)

    event.listen(db.bind, "before_cursor_execute", on_execute)
    try:
        call()
    finally:
        event.remove(db.bind, "before_cursor_execute", on_execute)
    return len(statements)


def task_body(me: str, title: str) -> dict:
    return {
        "title": title,
        "domain": "BE",
        "storyPoints": 3,
        "storyPointsReason": "測試",
        "assigneeId": me,
        "acceptanceCriteria": ["條件一", "條件二"],
        "policy": {"mode": "pool", "targets": [], "rule": "any"},
        "source": "測試",
    }


def test_project_store_query_counts(db: Session) -> None:
    h = bearer(make_token())
    pid = client.post("/api/projects", headers=h, json={"name": "查詢次數", "prefix": "qc"}).json()["id"]
    h = {**h, "X-Project-Id": pid}
    me = client.get("/api/me", headers=h).json()["id"]
    res = client.post(
        "/api/sprints",
        headers=h,
        json={
            "name": "Sprint 1",
            "startDate": "2026-12-01",
            "endDate": "2026-12-14",
            "goal": "測試",
            "capacity": {me: 20},
            "minutes": "測試。",
            "docs": [],
        },
    )
    assert res.status_code == 200, res.json()
    for title in ("任務二", "任務三"):
        client.post("/api/tasks", headers=h, json=task_body(me, title))

    def call(method: str, path: str, **kwargs: object) -> Callable[[], None]:
        def run() -> None:
            res = client.request(method, path, headers=h, **kwargs)
            assert res.status_code == 200, (path, res.json())

        return run

    steps = [
        ("POST", "/api/tasks", {"json": task_body(me, "任務一")}),
        ("PATCH", "/api/tasks/S-101", {"json": {"title": "改過的任務"}}),
        ("POST", "/api/tasks/drafts/approve", {}),
        ("GET", "/api/tasks", {}),
        ("GET", "/api/execution-plans", {}),
        ("GET", "/api/tasks/S-101/chat", {}),
        ("POST", "/api/tasks/S-101/accept", {}),
    ]
    counts = {f"{m} {p}": count_queries(db, call(m, p, **kw)) for m, p, kw in steps}

    print("\nProjectStore 查詢次數（實際 / 上限）")
    for name, n in counts.items():
        print(f"  {name:36} {n:3} / {BASELINE[name]}")
    too_many = {name: n for name, n in counts.items() if n > BASELINE[name]}
    assert not too_many, f"查詢次數超過基準：{too_many}"
