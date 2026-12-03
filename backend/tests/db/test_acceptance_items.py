"""每條驗收條件的勾選與 AI 判斷（task_acceptance_items）：寫進資料庫、重新讀取還在。"""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import schemas as s
from app.core.config import get_settings
from app.main import app
from app.models import Task as TaskRow
from app.models import TaskAcceptanceItem
from app.repo import db_store
from app.schemas.acceptance import Delivery
from app.services import task_flow
from tests.auth_helpers import bearer, make_token, use_fake_supabase

client = TestClient(app)
LEADER = make_token()


@pytest.fixture(autouse=True)
def _supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


class FakeLlm:
    def __init__(self, result: s.LlmAcceptance) -> None:
        self.result = result

    def generate_json(self, *, system: str, user: str, schema):
        return self.result

    def generate_text(self, *, system: str, user: str) -> str:
        return ""


def _setup(db: Session, *, state: str = "IN_PROGRESS") -> tuple[dict[str, str], uuid.UUID, str, str]:
    """專案、Sprint 1 與一個有 3 條驗收條件的任務（負責人是 Leader 自己）；回傳（標頭, 專案 id, 任務編號, 我的 id）"""
    pid = client.post("/api/projects", headers=bearer(LEADER), json={"name": "Taskline", "prefix": "TL"}).json()["id"]
    h = {**bearer(LEADER), "X-Project-Id": pid}
    me = client.get("/api/me", headers=h).json()["id"]
    res = client.post(
        "/api/sprints",
        headers=h,
        json={
            "name": "Sprint 1",
            "startDate": "2026-12-01",
            "endDate": "2026-12-14",
            "goal": "完成登入",
            "capacity": {me: 20},
            "minutes": "討論登入。",
            "docs": [],
        },
    )
    assert res.status_code == 200, res.json()
    body = {
        "title": "實作登入",
        "domain": "BE",
        "storyPoints": 3,
        "storyPointsReason": "",
        "assigneeId": me,
        "acceptanceCriteria": ["可以用 GitHub 登入", "登入失敗回傳 401", "有單元測試"],
        "policy": {"mode": "pool", "targets": [], "rule": "any"},
        "source": "",
    }
    res = client.post("/api/tasks", headers=h, json=body)
    assert res.status_code == 200, res.json()
    code = res.json()["id"]
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    assert row is not None
    row.state = state
    db.commit()
    return h, uuid.UUID(pid), code, me


def _task(h: dict[str, str], code: str) -> dict:
    return next(t for t in client.get("/api/tasks", headers=h).json() if t["id"] == code)


def test_tick_is_saved_and_survives_reload(db: Session) -> None:
    h, _pid, code, me = _setup(db)
    res = client.put(f"/api/tasks/{code}/acceptance/ticks/1", headers=h, json={"checked": True})
    assert res.status_code == 200, res.json()
    items = _task(h, code)["acceptanceItems"]
    assert [i["checked"] for i in items] == [False, True]  # 後面沒有勾的不用存
    assert items[1]["byId"] == me and items[1]["at"]
    rows = db.scalars(select(TaskAcceptanceItem)).all()
    assert [(r.position, r.checked) for r in rows] == [(1, True)]

    client.put(f"/api/tasks/{code}/acceptance/ticks/1", headers=h, json={"checked": False})
    assert _task(h, code)["acceptanceItems"] == []
    assert db.scalars(select(TaskAcceptanceItem)).all() == []


def test_can_tick_before_delivery_but_not_after_done(db: Session) -> None:
    h, _pid, code, _ = _setup(db, state="IN_PROGRESS")
    assert _task(h, code)["delivery"] is None
    assert client.put(f"/api/tasks/{code}/acceptance/ticks/0", headers=h, json={"checked": True}).status_code == 200
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    row.state = "DONE"
    db.commit()
    res = client.put(f"/api/tasks/{code}/acceptance/ticks/0", headers=h, json={"checked": False})
    assert res.status_code == 409 and res.json()["code"] == "INVALID_STATE"


def test_ai_check_is_saved_without_touching_ticks(db: Session) -> None:
    h, pid, code, _ = _setup(db, state="IN_REVIEW")
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    row.delivery = Delivery(
        pr_url="https://github.com/o/r/pull/1",
        deliverables=[],
        test_note="",
        unfinished="",
        questions="",
        submitted_at="2026-12-02T00:00:00+00:00",
    ).model_dump(mode="json", by_alias=True)
    db.commit()
    client.put(f"/api/tasks/{code}/acceptance/ticks/0", headers=h, json={"checked": True})

    llm = FakeLlm(
        s.LlmAcceptance(
            items=[
                s.LlmAcItem(ac_index=0, verdict="met", evidence="auth.py 有 GitHub 登入", ref=None),
                s.LlmAcItem(ac_index=1, verdict="mismatch", evidence="找不到 401", ref=None),
            ],
            goal_match=[],
            summary="3 條中 1 條看起來符合",
        )
    )
    store, snap = db_store.load(db, pid, lock=True)
    task_flow.check_acceptance(store, code, llm)
    db_store.save(db, store, snap)
    db.commit()

    items = _task(h, code)["acceptanceItems"]
    assert items[0]["checked"] and items[0]["ai"] == "met" and items[0]["aiReason"] == "auth.py 有 GitHub 登入"
    assert not items[1]["checked"] and items[1]["ai"] == "mismatch"
    # 第 3 條 AI 沒有給判斷：程式把漏掉的標為「無法確認」，不會預設為通過
    assert not items[2]["checked"] and items[2]["ai"] == "unclear"


def test_removed_criteria_drop_their_rows(db: Session) -> None:
    h, _pid, code, _ = _setup(db)
    client.put(f"/api/tasks/{code}/acceptance/ticks/2", headers=h, json={"checked": True})
    assert len(db.scalars(select(TaskAcceptanceItem)).all()) == 1
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    row.acceptance_criteria = ["可以用 GitHub 登入"]
    db.commit()
    client.put(f"/api/tasks/{code}/acceptance/ticks/0", headers=h, json={"checked": True})
    assert [r.position for r in db.scalars(select(TaskAcceptanceItem)).all()] == [0]


def test_migration_backfill_moves_old_json_ticks(db: Session) -> None:
    """舊版把勾選存在 delivery 的 JSON（acTicks）：migration 只搬「已經勾選」的，位置與勾選者要對"""
    import importlib.util
    from pathlib import Path

    from sqlalchemy import text

    path = next((Path(__file__).resolve().parents[2] / "alembic" / "versions").glob("*_task_acceptance_items.py"))
    spec = importlib.util.spec_from_file_location("acceptance_items_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    h, _pid, code, me = _setup(db)
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    row.delivery = {
        "prUrl": "https://github.com/o/r/pull/1",
        "acTicks": [
            {"checked": False, "byId": None, "at": None},
            {"checked": True, "byId": me, "at": "2026-12-02T08:00:00+00:00"},
            {"checked": True, "byId": "00000000-0000-0000-0000-000000000000", "at": None},  # 成員已不存在
            {"checked": True, "byId": me, "at": None},  # 超出驗收條件數量（3 條），不搬
        ],
    }
    db.commit()
    assert db.scalars(select(TaskAcceptanceItem)).all() == []

    db.execute(text(migration.BACKFILL_SQL))
    rows = {r.position: r for r in db.scalars(select(TaskAcceptanceItem)).all()}
    assert sorted(rows) == [1, 2]
    assert str(rows[1].checked_by_member_id) == me and rows[1].checked_at is not None
    assert rows[2].checked and rows[2].checked_by_member_id is None


def test_ref_and_previous_verdict_are_saved(db: Session) -> None:
    """AI 引用的程式碼位置存下來；重新判斷時記住上一次的結論（畫面標示「比上次差」）"""
    from app.services.code_context import ChangedFile, build_code_context

    h, pid, code, _ = _setup(db, state="IN_REVIEW")
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    row.delivery = Delivery(
        pr_url="https://github.com/o/r/pull/1",
        deliverables=[],
        test_note="",
        unfinished="",
        questions="",
        submitted_at="2026-12-02T00:00:00+00:00",
    ).model_dump(mode="json", by_alias=True)
    db.commit()
    patch = "@@ -1,1 +1,3 @@\n import x\n+def login():\n+    return 1"
    ctx = build_code_context([ChangedFile("app/auth.py", "modified", patch)], ["可以用 GitHub 登入"])

    def run(verdict: str, ref: str | None) -> None:
        llm = FakeLlm(
            s.LlmAcceptance(
                items=[s.LlmAcItem(ac_index=0, verdict=verdict, evidence="理由", ref=ref)],  # type: ignore[arg-type]
                goal_match=[],
                summary="摘要",
            )
        )
        store, snap = db_store.load(db, pid, lock=True)
        task_flow.check_acceptance(store, code, llm, ctx)
        db_store.save(db, store, snap)
        db.commit()

    run("met", "app/auth.py:2")
    first = _task(h, code)["acceptanceItems"][0]
    assert first["ai"] == "met" and first["aiRef"] == "app/auth.py:2" and first["aiPrev"] is None

    run("mismatch", None)
    second = _task(h, code)["acceptanceItems"][0]
    assert second["ai"] == "mismatch" and second["aiRef"] is None and second["aiPrev"] == "met"
    row = db.scalars(select(TaskAcceptanceItem).where(TaskAcceptanceItem.position == 0)).one()
    assert row.ai_prev_verdict == "met" and row.ai_ref is None
