"""正式環境（APP_ENV 不是 development）不能使用示範功能：示範身分、假資料端點、切換身分。

不需要資料庫的部分；GitHub 登入的成員在正式環境的行為見 tests/db/test_production_lockdown.py。
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app, create_app

DEMO = {"X-Demo-User": "m1"}


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    yield TestClient(create_app())
    monkeypatch.undo()
    get_settings.cache_clear()


def test_demo_user_header_works_only_in_development() -> None:
    assert TestClient(app).get("/api/tasks", headers=DEMO).status_code == 200


def test_demo_user_header_is_ignored_in_production(production: TestClient) -> None:
    for url in ("/api/tasks", "/api/members", "/api/sprints", "/api/planning/minutes/sample", "/api/docs/search?q=api"):
        res = production.get(url, headers=DEMO)
        assert res.status_code == 401, url
        assert res.json()["code"] == "UNAUTHORIZED"


def test_demo_user_cannot_write_in_production(production: TestClient) -> None:
    res = production.post("/api/tasks/S-221/negotiate", headers=DEMO, json={"reason": "x", "suggestId": None})
    assert res.status_code == 401


def test_fake_endpoints_need_a_login_in_every_environment() -> None:
    client = TestClient(app)
    assert client.get("/api/docs/search?q=webhook").status_code == 401
    assert client.get("/api/planning/minutes/sample").status_code == 401


def test_demo_member_still_gets_the_sample_data_in_development() -> None:
    client = TestClient(app)
    hits = client.get("/api/docs/search?q=webhook", headers=DEMO)
    assert hits.status_code == 200
    assert hits.json()[0]["source"] == "openapi.yaml"
    sample = client.get("/api/planning/minutes/sample", headers=DEMO)
    assert sample.status_code == 200
    assert sample.json().strip()


def test_sample_minutes_are_not_served_outside_development(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.routes.planning import get_sample_minutes
    from app.core.errors import ApiError
    from app.schemas.member import Member

    me = Member(id="m1", name="x", email="x@x", role="Leader", title="", domain="FE", tags=[], capacity=0)
    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    try:
        with pytest.raises(ApiError) as caught:
            get_sample_minutes(me)
        assert (caught.value.status, caught.value.code) == (404, "NOT_FOUND")
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_switch_user_endpoint_is_gone() -> None:
    paths = app.openapi()["paths"]
    assert "/api/auth/switch" not in paths
    assert TestClient(app).post("/api/auth/switch", json={"memberId": "m1"}, headers=DEMO).status_code in (404, 405)
