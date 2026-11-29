"""示範身分（X-Demo-User，只在 development）沒有回顧資料：讀取回傳空的回顧，寫入回 409。

GitHub 登入的成員讀寫資料庫，見 tests/db/test_retros.py。
"""

from fastapi.testclient import TestClient

from app.main import app

LEADER = {"X-Demo-User": "m1"}

client = TestClient(app)


def test_demo_member_reads_an_empty_retro() -> None:
    res = client.get("/api/sprints/2/retro", headers=LEADER)
    assert res.status_code == 200
    assert res.json() == {"sprintId": 2, "status": "open", "entries": [], "actions": []}
    assert client.get("/api/retros", headers=LEADER).json() == []


def test_demo_member_cannot_write() -> None:
    entry = {"well": "a", "hard": "b", "improve": "c"}
    for res in (
        client.post("/api/sprints/2/retro/entries", headers=LEADER, json=entry),
        client.post("/api/sprints/2/retro/actions", headers=LEADER, json={"text": "x", "ownerId": "m1"}),
        client.post("/api/sprints/2/retro/actions/a/toggle", headers=LEADER),
        client.post("/api/sprints/2/retro/close", headers=LEADER),
    ):
        assert res.status_code == 409
        assert res.json()["code"] == "DEMO_NOT_SUPPORTED"
