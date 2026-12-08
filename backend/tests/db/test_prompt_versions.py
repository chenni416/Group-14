"""Living Prompt 版本（含針對的驗收條件與產生時的進度）存進資料庫、重新讀取還在；舊格式仍可讀取。"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import Project, ProjectMember, PromptThread, TaskAcceptanceItem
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


def _setup(db: Session) -> tuple[dict[str, str], str]:
    """專案與 Sprint、一個有 3 條驗收條件、負責人是第二位成員的進行中任務；回傳（成員標頭, 任務編號）"""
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
    client.post(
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
    code = client.post("/api/tasks", headers=lh, json=body).json()["id"]
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    row.state = "IN_PROGRESS"
    db.commit()
    return mh, code


def test_generated_version_is_saved_and_reloaded(db: Session) -> None:
    mh, code = _setup(db)
    task_row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    db.add(TaskAcceptanceItem(task_id=task_row.id, position=0, ai_verdict="met", ai_reason="ok"))
    db.commit()
    res = client.post(f"/api/tasks/{code}/prompt/generate", headers=mh, json={"criteria": [1, 2]})
    assert res.status_code == 200, res.json()
    state = client.get(f"/api/tasks/{code}/prompt", headers=mh).json()  # 新的請求：從資料庫重新載入
    assert state["current"] == 1 and len(state["versions"]) == 2
    assert state["meta"][1] == {"scope": [1, 2], "done": [0], "edited": False}
    assert "已經完成、不用再做：第 1 條" in state["versions"][1]
    db.expire_all()
    stored = db.scalars(select(PromptThread)).one().clarifications
    assert stored == [[], {"additions": [], "scope": [1, 2], "done": [0]}]  # 沒有範圍的舊版本維持原本的寫法


def test_old_format_versions_still_load(db: Session) -> None:
    mh, code = _setup(db)
    client.put(f"/api/tasks/{code}/prompt/current", headers=mh, json={"version": 0})
    row = db.scalar(select(TaskRow).where(TaskRow.code == code))
    db.add(PromptThread(task_id=row.id, clarifications=[[], ["以 PR 分支名稱對應任務"]], cursor=1))
    db.commit()
    state = client.get(f"/api/tasks/{code}/prompt", headers=mh).json()
    assert state["current"] == 1 and "- 以 PR 分支名稱對應任務" in state["versions"][1]
    assert state["meta"][1] == {"scope": None, "done": [], "edited": False}
