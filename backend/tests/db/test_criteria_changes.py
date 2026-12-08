"""驗收條件的修改（task_criteria_changes）：任何成員直接改、立刻生效，寫進資料庫、重新讀取還在。"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import Notification, Project, ProjectMember, TaskAcceptanceItem, TaskCriteriaChange
from app.models import Task as TaskRow
from tests.auth_helpers import bearer, make_token, use_fake_supabase

client = TestClient(app)
LEADER = make_token()
MEMBER = make_token(sub="5f0c6a8e-1d2b-4c3a-9e8f-000000000999", github_id=2002, login="hubot")


@pytest.fixture(autouse=True)
def _supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    use_fake_supabase(monkeypatch)
    yield
    get_settings.cache_clear()


def _setup(db: Session) -> tuple[dict[str, str], dict[str, str], str, str, str]:
    """專案、Sprint 1、有 3 條驗收條件且負責人是第二位成員的進行中任務。
    回傳（Leader 標頭, 成員標頭, 任務編號, Leader id, 成員 id）"""
    pid = client.post("/api/projects", headers=bearer(LEADER), json={"name": "Taskline", "prefix": "TL"}).json()["id"]
    project = db.get(Project, uuid.UUID(pid))
    member_id = client.get("/api/me", headers=bearer(MEMBER)).json()["id"]
    db.add(
        ProjectMember(project_id=project.id, member_id=uuid.UUID(member_id), role="Member", joined_at=datetime.now(UTC))
    )
    db.commit()
    lh = {**bearer(LEADER), "X-Project-Id": pid}
    mh = {**bearer(MEMBER), "X-Project-Id": pid}
    leader_id = client.get("/api/me", headers=lh).json()["id"]
    res = client.post(
        "/api/sprints",
        headers=lh,
        json={
            "name": "Sprint 1",
            "startDate": "2026-12-01",
            "endDate": "2026-12-14",
            "goal": "完成登入",
            "capacity": {leader_id: 20, member_id: 20},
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
        "assigneeId": member_id,
        "acceptanceCriteria": ["可以用 GitHub 登入", "登入失敗回傳 401", "有單元測試"],
        "policy": {"mode": "pool", "targets": [], "rule": "any"},
        "source": "",
    }
    res = client.post("/api/tasks", headers=lh, json=body)
    assert res.status_code == 200, res.json()
    code = res.json()["id"]
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    row.state = "IN_PROGRESS"
    db.commit()
    return lh, mh, code, leader_id, member_id


def _task(h: dict[str, str], code: str) -> dict:
    return next(t for t in client.get("/api/tasks", headers=h).json() if t["id"] == code)


def test_member_edits_directly_and_it_is_saved(db: Session) -> None:
    lh, mh, code, leader_id, member_id = _setup(db)
    task_row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    db.add_all([TaskAcceptanceItem(task_id=task_row.id, position=i, ai_verdict="met", ai_reason="ok") for i in (0, 1)])
    db.commit()

    res = client.post(
        f"/api/tasks/{code}/criteria/changes",
        headers=mh,
        json={"op": "replace", "position": 1, "text": "登入失敗回傳 401 與錯誤訊息", "reason": "實作時發現要附訊息"},
    )
    assert res.status_code == 200, res.json()
    change = res.json()
    assert (change["kind"], change["status"], change["revision"], change["requestedBy"]) == (
        "edit",
        "applied",
        1,
        member_id,
    )

    # 不需要 Leader 同意：Leader 馬上看到新的內容，並收到通知
    task = _task(lh, code)
    assert task["acceptanceCriteria"][1] == "登入失敗回傳 401 與錯誤訊息"
    assert [i["ai"] for i in task["acceptanceItems"]] == ["met"]  # 第 1 條的 AI 判斷保留，被改的第 2 條重置
    assert db.scalars(select(Notification).where(Notification.recipient_member_id == uuid.UUID(leader_id))).all()

    db.expire_all()
    row = db.scalars(select(TaskCriteriaChange)).one()
    assert (row.status, row.revision, row.old_text, row.new_text, str(row.requested_by_member_id)) == (
        "applied",
        1,
        "登入失敗回傳 401",
        "登入失敗回傳 401 與錯誤訊息",
        member_id,
    )
    assert [r.position for r in db.scalars(select(TaskAcceptanceItem)).all()] == [0]


def test_any_member_can_edit_and_history_keeps_the_author(db: Session) -> None:
    lh, mh, code, leader_id, member_id = _setup(db)
    edit = {"op": "remove", "position": 2, "text": "", "reason": ""}  # 原因可以不填
    assert client.post(f"/api/tasks/{code}/criteria/changes", headers=lh, json=edit).status_code == 200
    assert _task(lh, code)["acceptanceCriteria"] == ["可以用 GitHub 登入", "登入失敗回傳 401"]
    added = client.post(
        f"/api/tasks/{code}/criteria/changes",
        headers=mh,
        json={"op": "add", "text": "有 API 文件", "reason": "要補文件"},
    )
    assert added.status_code == 200
    history = client.get(f"/api/tasks/{code}/criteria/changes", headers=mh).json()
    assert [(c["requestedBy"], c["op"], c["revision"]) for c in history] == [
        (member_id, "add", 2),
        (leader_id, "remove", 1),
    ]
    assert history[1]["oldText"] == "有單元測試"  # 保留修改前的內容，可以追溯
    # 已完成的任務不能改
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    row.state = "DONE"
    db.commit()
    done = client.post(f"/api/tasks/{code}/criteria/changes", headers=mh, json={**edit, "position": 0})
    assert done.status_code == 409 and done.json()["code"] == "INVALID_STATE"


def test_legacy_pending_suggestion_can_be_decided_by_a_member(db: Session) -> None:
    lh, mh, code, _leader_id, member_id = _setup(db)
    task_row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    legacy = TaskCriteriaChange(
        task_id=task_row.id,
        kind="suggestion",
        op="replace",
        position=1,
        old_text="登入失敗回傳 401",
        new_text="舊版建議的內容",
        reason="舊版",
        status="pending",
        requested_by_member_id=uuid.UUID(member_id),
    )
    db.add(legacy)
    db.commit()
    res = client.post(f"/api/tasks/{code}/criteria/changes/{legacy.id}/decision", headers=mh, json={"accept": True})
    assert res.status_code == 200 and res.json()["status"] == "applied"
    assert _task(lh, code)["acceptanceCriteria"][1] == "舊版建議的內容"
