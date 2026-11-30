"""GitHub API 呼叫（不需要資料庫）：App JWT、installation token 快取、分頁、state 簽章"""

import time
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import get_settings
from app.core.errors import ApiError
from app.integrations.github import client as gh
from app.integrations.github.state import STATE_TTL_SECONDS, sign_state, verify_state

PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def settings(monkeypatch: pytest.MonkeyPatch, tmp_path) -> Iterator[None]:
    pem = tmp_path / "app.pem"
    pem.write_bytes(
        PRIVATE_KEY.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    monkeypatch.setenv("GITHUB_APP_ID", "12345")
    monkeypatch.setenv("GITHUB_PRIVATE_KEY_PATH", str(pem))
    monkeypatch.setenv("GITHUB_CLIENT_ID", "Iv-test")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "secret")
    get_settings.cache_clear()
    gh._private_key.cache_clear()
    gh._token_cache.clear()
    yield
    get_settings.cache_clear()
    gh._private_key.cache_clear()
    gh._token_cache.clear()


class FakeHttp:
    """取代 httpx.request／httpx.post，依 (method, path) 回傳預先設定的回應"""

    def __init__(self, routes: dict[tuple[str, str], Any]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str, dict]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        path = httpx.URL(url).path
        self.calls.append((method, path, kwargs))
        handler = self.routes[(method, path)]
        status, body = handler(kwargs) if callable(handler) else handler
        return httpx.Response(status, json=body, request=httpx.Request(method, url))

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)


def use(monkeypatch: pytest.MonkeyPatch, routes: dict) -> FakeHttp:
    fake = FakeHttp(routes)
    monkeypatch.setattr(httpx, "request", fake.request)
    monkeypatch.setattr(httpx, "post", fake.post)
    return fake


def test_app_jwt_is_signed_with_private_key() -> None:
    claims = jwt.decode(gh.app_jwt(), PRIVATE_KEY.public_key(), algorithms=["RS256"])
    assert claims["iss"] == "12345"
    assert claims["exp"] - claims["iat"] <= 600  # GitHub 規定最長 10 分鐘


def test_installation_token_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = use(monkeypatch, {("POST", "/app/installations/7/access_tokens"): (201, {"token": "ghs_1"})})
    assert gh.installation_token(7) == "ghs_1"
    assert gh.installation_token(7) == "ghs_1"
    assert len(fake.calls) == 1
    # 快過期時重新換發
    gh._token_cache[7] = ("ghs_1", time.time() + 60)
    gh.installation_token(7)
    assert len(fake.calls) == 2


def test_list_repositories_paginates(monkeypatch: pytest.MonkeyPatch) -> None:
    def repos(kwargs):
        page = kwargs["params"]["page"]
        count = 100 if page == 1 else 3
        items = [
            {
                "id": page * 1000 + i,
                "full_name": f"o/r{page}-{i}",
                "html_url": "u",
                "default_branch": "main",
                "private": False,
            }
            for i in range(count)
        ]
        return 200, {"repositories": items}

    use(
        monkeypatch,
        {
            ("POST", "/app/installations/7/access_tokens"): (201, {"token": "ghs_1"}),
            ("GET", "/installation/repositories"): repos,
        },
    )
    assert len(gh.list_installation_repositories(7)) == 103


def test_user_code_exchange_and_installations(monkeypatch: pytest.MonkeyPatch) -> None:
    use(
        monkeypatch,
        {
            ("POST", "/login/oauth/access_token"): (200, {"access_token": "ghu_1"}),
            ("GET", "/user/installations"): (200, {"installations": [{"id": 7}, {"id": 8}]}),
        },
    )
    assert gh.user_installation_ids(gh.exchange_user_code("code")) == {7, 8}


def test_bad_user_code(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, {("POST", "/login/oauth/access_token"): (200, {"error": "bad_verification_code"})})
    with pytest.raises(ApiError) as exc:
        gh.exchange_user_code("expired")
    assert exc.value.code == "GITHUB_AUTH_FAILED"


def test_github_down(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, {("GET", "/app/installations/7"): (503, {})})
    with pytest.raises(ApiError) as exc:
        gh.get_installation(7)
    assert exc.value.code == "GITHUB_UNAVAILABLE"


def test_missing_private_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_PRIVATE_KEY_PATH", "/no/such/file.pem")
    get_settings.cache_clear()
    with pytest.raises(ApiError) as exc:
        gh.app_jwt()
    assert exc.value.code == "GITHUB_NOT_CONFIGURED"


def test_state_round_trip_and_expiry() -> None:
    project_id, member_id = uuid.uuid4(), uuid.uuid4()
    state = sign_state(project_id, member_id)
    assert verify_state(state) == (project_id, member_id)
    with pytest.raises(ApiError):
        verify_state(state, now=time.time() + STATE_TTL_SECONDS + 1)


# ---------- 讀取 repo 內容 ----------


def _commit_json(sha: str, date: str, message: str = "feat: x\n\nbody", login: str | None = "amy") -> dict:
    return {
        "sha": sha,
        "html_url": f"https://github.com/o/r/commit/{sha}",
        "commit": {"message": message, "author": {"name": "Amy", "date": date}},
        "author": {"login": login, "id": 42} if login else None,
    }


def test_list_branches_paginates(monkeypatch: pytest.MonkeyPatch) -> None:
    def branches(kwargs):
        page = kwargs["params"]["page"]
        count = 100 if page == 1 else 1
        return 200, [{"name": f"b{page}-{i}", "commit": {"sha": "s"}} for i in range(count)]

    use(monkeypatch, {("GET", "/repos/o/r/branches"): branches})
    names = [b.name for b in gh.list_branches("tok", "o/r")]
    assert len(names) == 101 and names[-1] == "b2-0"


def test_branch_commits_uses_compare_and_sorts_newest_first(monkeypatch: pytest.MonkeyPatch) -> None:
    body = {
        "commits": [
            _commit_json("a1", "2026-11-01T10:00:00Z"),
            _commit_json("a2", "2026-11-02T10:00:00Z", message="fix: y", login=None),
        ]
    }
    fake = use(monkeypatch, {("GET", "/repos/o/r/compare/main...feat/S221-split"): (200, body)})
    commits = gh.branch_commits("tok", "o/r", "main", "feat/S221-split")
    assert fake.calls[0][1] == "/repos/o/r/compare/main...feat/S221-split"  # branch 的 / 不編碼
    assert [c.sha for c in commits] == ["a2", "a1"]
    assert commits[1].message == "feat: x"  # 只取第一行
    assert commits[1].author_login == "amy" and commits[1].author_github_id == 42
    assert commits[0].author_login is None and commits[0].author_name == "Amy"


def test_branch_commits_missing_branch(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, {("GET", "/repos/o/r/compare/main...gone"): (404, {})})
    with pytest.raises(ApiError) as exc:
        gh.branch_commits("tok", "o/r", "main", "gone")
    assert exc.value.code == "GITHUB_NOT_FOUND"


def _pr_json(number: int, *, state: str = "open", merged_at: str | None = None, draft: bool = False) -> dict:
    return {
        "id": 9000 + number,
        "number": number,
        "title": f"PR {number}",
        "body": None,
        "html_url": f"https://github.com/o/r/pull/{number}",
        "user": {"login": "amy", "id": 42},
        "head": {"ref": "feat/S221-split", "sha": "h1"},
        "base": {"ref": "main"},
        "state": state,
        "draft": draft,
        "requested_reviewers": [{"login": "bob"}],
        "created_at": "2026-11-01T10:00:00Z",
        "merged_at": merged_at,
        "closed_at": merged_at,
        "merge_commit_sha": "m1" if merged_at else None,
        "updated_at": "2026-11-03T10:00:00Z",
    }


def test_list_pull_requests_maps_merged_state(monkeypatch: pytest.MonkeyPatch) -> None:
    prs = [_pr_json(1), _pr_json(2, state="closed", merged_at="2026-11-03T10:00:00Z"), _pr_json(3, state="closed")]
    fake = use(monkeypatch, {("GET", "/repos/o/r/pulls"): (200, prs)})
    result = gh.list_pull_requests("tok", "o/r")
    assert [p.state for p in result] == ["open", "merged", "closed"]
    assert result[0].body == "" and result[0].requested_reviewers == ["bob"]
    assert fake.calls[0][2]["params"]["state"] == "all"


def test_pull_request_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    pr = gh._pull_request(_pr_json(5))
    reviews = [
        {"state": "CHANGES_REQUESTED", "user": {"login": "bob"}},
        {"state": "APPROVED", "user": {"login": "bob"}},  # bob 後來核准了
        {"state": "COMMENTED", "user": {"login": "bob"}},  # 之後的留言不覆蓋核准
        {"state": "COMMENTED", "user": {"login": "cat"}},
    ]
    runs = {
        "check_runs": [
            {"status": "completed", "conclusion": "success"},
            {"status": "completed", "conclusion": "skipped"},
        ]
    }
    use(
        monkeypatch,
        {
            ("GET", "/repos/o/r/pulls/5"): (200, {"additions": 10, "deletions": 2, "merged_by": None}),
            ("GET", "/repos/o/r/pulls/5/files"): (200, [{"filename": "a.py"}, {"filename": "b.ts"}]),
            ("GET", "/repos/o/r/pulls/5/reviews"): (200, reviews),
            ("GET", "/repos/o/r/commits/h1/check-runs"): (200, runs),
        },
    )
    detail = gh.pull_request_detail("tok", "o/r", pr)
    assert detail.changed_files == ["a.py", "b.ts"]
    assert (detail.additions, detail.deletions) == (10, 2)
    assert detail.review_state == "approved"
    assert detail.checks_state == "passed"


def test_review_and_checks_state_rules() -> None:
    assert gh._review_state([]) == "none"
    assert (
        gh._review_state(
            [{"state": "APPROVED", "user": {"login": "a"}}, {"state": "CHANGES_REQUESTED", "user": {"login": "b"}}]
        )
        == "changes_requested"
    )
    assert gh._checks_state([]) == "none"
    assert gh._checks_state([{"status": "in_progress"}]) == "pending"
    assert gh._checks_state([{"status": "completed", "conclusion": "failure"}]) == "failed"


def test_repo_forbidden(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, {("GET", "/repos/o/r/branches"): (403, {})})
    with pytest.raises(ApiError) as exc:
        gh.list_branches("tok", "o/r")
    assert exc.value.code == "GITHUB_FORBIDDEN"
