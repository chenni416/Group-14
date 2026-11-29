"""示範身分（X-Demo-User，只在 development）沒有留言與提案資料：讀取回傳空清單，寫入回 409。

GitHub 登入的成員讀寫資料庫，見 tests/db/test_comments_proposals.py。
"""

from fastapi.testclient import TestClient

from app.main import app

LEADER = {"X-Demo-User": "m1"}

client = TestClient(app)


def test_demo_member_reads_empty_lists() -> None:
    assert client.get("/api/tasks/S-221/comments", headers=LEADER).json() == []
    assert client.get("/api/proposals", headers=LEADER).json() == []
    assert client.post("/api/tasks/S-221/comments/read", headers=LEADER).status_code == 204


def test_demo_member_cannot_write() -> None:
    proposal = {"title": "x", "description": "", "kind": "idea", "taskId": None}
    for res in (
        client.post("/api/tasks/S-221/comments", headers=LEADER, json={"text": "x", "mentions": []}),
        client.post("/api/proposals", headers=LEADER, json=proposal),
        client.post("/api/proposals/a/comments", headers=LEADER, json={"text": "x"}),
        client.post("/api/proposals/a/decide", headers=LEADER, json={"decision": "adopted", "reason": "x"}),
    ):
        assert res.status_code == 409
        assert res.json()["code"] == "DEMO_NOT_SUPPORTED"
