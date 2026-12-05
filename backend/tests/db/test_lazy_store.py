"""ProjectStore 用到才讀（repo/db_store.py 的 LazyStore）。

重點：
- 沒用到的資料不查資料庫（看板不會去查對話、通知、驗收紀錄…）
- 用到時自動載入一次，之後不再查
- 改過的資料照樣寫回；沒讀進來的資料寫回時跳過
- 沒讀過就整個換掉（store.backlog = [...]）也會先載入，原本的資料才會正確刪除
"""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import BacklogItem as BacklogRow
from app.models import Notification as NotificationRow
from app.repo import db_store
from tests.auth_helpers import bearer, make_token, use_fake_supabase

client = TestClient(app)

LAZY_TABLES = {
    "backlog_items",
    "execution_plans",
    "task_chat_messages",
    "prompt_threads",
    "notifications",
    "acceptance_records",
    "task_criteria_changes",
    "documents",
}


@pytest.fixture(autouse=True)
def setup(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def new_project_with_task() -> tuple[dict[str, str], uuid.UUID]:
    """建立專案、Sprint 1 與一張任務 S-101，回傳（標頭, 專案 id）"""
    h = bearer(make_token())
    pid = client.post("/api/projects", headers=h, json={"name": "用到才讀", "prefix": "lz"}).json()["id"]
    h = {**h, "X-Project-Id": pid}
    me = client.get("/api/me", headers=h).json()["id"]
    client.post(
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
    res = client.post(
        "/api/tasks",
        headers=h,
        json={
            "title": "實作登入",
            "domain": "BE",
            "storyPoints": 3,
            "storyPointsReason": "測試",
            "assigneeId": me,
            "acceptanceCriteria": ["條件一"],
            "policy": {"mode": "pool", "targets": [], "rule": "any"},
            "source": "測試",
        },
    )
    assert res.status_code == 200, res.json()
    return h, uuid.UUID(pid)


def tables_queried(db: Session, call) -> set[str]:  # noqa: ANN001
    """執行 call，回傳期間 SQL 用到的資料表名稱"""
    statements: list[str] = []

    def on_execute(conn, cursor, statement, *args) -> None:  # noqa: ANN001
        statements.append(statement)

    event.listen(db.bind, "before_cursor_execute", on_execute)
    try:
        call()
    finally:
        event.remove(db.bind, "before_cursor_execute", on_execute)
    return {t for t in LAZY_TABLES if any(f" {t}" in s for s in statements)}


def test_task_board_does_not_query_lazy_tables(db: Session) -> None:
    h, _ = new_project_with_task()
    queried = tables_queried(db, lambda: client.get("/api/tasks", headers=h))
    assert queried == set()


def test_lazy_part_loads_once_and_changes_are_saved(db: Session) -> None:
    h, pid = new_project_with_task()
    assert client.post("/api/tasks/drafts/approve", headers=h).status_code == 200  # 產生一則通知

    store, snap = db_store.load(db, pid)
    assert not store.is_loaded("notifications")
    assert tables_queried(db, lambda: store.notifications) == {"notifications"}  # 第一次讀取才查
    assert tables_queried(db, lambda: store.notifications) == set()  # 之後不再查
    store.notifications[0].status = "done"
    db_store.save(db, store, snap)

    row = db.scalar(select(NotificationRow))
    db.refresh(row)
    assert row.status == "done"


def test_untouched_lazy_parts_are_skipped_when_saving(db: Session) -> None:
    _, pid = new_project_with_task()
    store, snap = db_store.load(db, pid)
    store.tasks["S-101"].title = "改過的標題"
    queried = tables_queried(db, lambda: db_store.save(db, store, snap))
    assert queried == set()  # 只寫任務，不會去碰沒讀過的資料表
    assert not store.is_loaded("backlog")


def test_replacing_unloaded_part_still_deletes_old_rows(db: Session) -> None:
    h, pid = new_project_with_task()
    assert client.post("/api/tasks/S-101/defer", headers=h).status_code == 200  # 產生一筆延續事項
    assert db.scalar(select(func.count()).select_from(BacklogRow)) == 1

    store, snap = db_store.load(db, pid)
    store.backlog = []  # 沒讀過就整個換掉：會先載入，快照才知道原本有哪些
    db_store.save(db, store, snap)

    assert db.scalar(select(func.count()).select_from(BacklogRow)) == 0
