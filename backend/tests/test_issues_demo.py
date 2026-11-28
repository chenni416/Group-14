"""示範身分（X-Demo-User，只在 development）沒有問題資料：讀取回傳空清單，寫入回 409。

GitHub 登入的成員讀寫資料庫，見 tests/db/test_issues.py。
"""

from fastapi.testclient import TestClient

from app.main import app

LEADER = {"X-Demo-User": "m1"}

client = TestClient(app)


def test_demo_member_reads_no_issues() -> None:
    assert client.get("/api/issues", headers=LEADER).json() == []


def test_demo_member_cannot_write() -> None:
    report = {"taskId": "S-221", "type": "tech", "description": "x", "preferOwnerId": None}
    for res in (
        client.post("/api/issues", headers=LEADER, json=report),
        client.post("/api/issues/a/assign", headers=LEADER, json={"ownerId": "m2"}),
        client.post("/api/issues/a/respond", headers=LEADER, json={"text": "x"}),
        client.post("/api/issues/a/resolve", headers=LEADER),
        client.post("/api/issues/a/replan", headers=LEADER),
    ):
        assert res.status_code == 409
        assert res.json()["code"] == "DEMO_NOT_SUPPORTED"
