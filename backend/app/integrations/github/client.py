"""GitHub API 呼叫。

認證方式：
- App JWT：用 private key 簽發，代表 GitHub App 本身（查詢安裝資訊、換 installation token）
- installation token：代表某個安裝，讀取被授權的 repo；一小時過期，這裡快取並在過期前重新換發
- 使用者 token：安裝時一併取得的使用者授權，只用來確認「這個安裝是登入者可以存取的」

讀取 repo 內容（branch、commit、PR、審查、CI）的函式在檔案後半，同步流程見 app/services/github_sync.py。
"""

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import jwt

from app.core.config import get_settings
from app.core.errors import ApiError

API = "https://api.github.com"
OAUTH_TOKEN_URL = "https://github.com/login/oauth/access_token"
TIMEOUT = 10
HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}


@dataclass(frozen=True)
class Repository:
    id: int
    full_name: str
    html_url: str
    default_branch: str
    private: bool


@dataclass(frozen=True)
class Installation:
    id: int
    account_id: int
    account_login: str
    account_type: str
    account_avatar_url: str | None
    repository_selection: str


def _not_configured(field: str) -> ApiError:
    return ApiError(f"後端尚未設定 GitHub App（{field}）", status=503, code="GITHUB_NOT_CONFIGURED")


def _unavailable() -> ApiError:
    return ApiError("暫時無法連線到 GitHub，請稍後再試", status=502, code="GITHUB_UNAVAILABLE")


def install_url(state: str) -> str:
    slug = get_settings().github_app_slug
    if not slug:
        raise _not_configured("GITHUB_APP_SLUG")
    return f"https://github.com/apps/{slug}/installations/new?state={state}"


@lru_cache
def _private_key(path: str) -> str:
    try:
        return Path(path).expanduser().read_text()
    except OSError as exc:
        raise _not_configured("GITHUB_PRIVATE_KEY_PATH 讀不到檔案") from exc


def app_jwt() -> str:
    settings = get_settings()
    if not settings.github_app_id:
        raise _not_configured("GITHUB_APP_ID")
    if not settings.github_private_key_path:
        raise _not_configured("GITHUB_PRIVATE_KEY_PATH")
    now = int(time.time())
    # iat 往前 60 秒，避免伺服器時間誤差；GitHub 規定最長 10 分鐘
    claims = {"iat": now - 60, "exp": now + 9 * 60, "iss": settings.github_app_id}
    return jwt.encode(claims, _private_key(settings.github_private_key_path), algorithm="RS256")


def _request(method: str, url: str, *, token: str, **kwargs: Any) -> httpx.Response:
    try:
        res = httpx.request(
            method, url, headers={**HEADERS, "Authorization": f"Bearer {token}"}, timeout=TIMEOUT, **kwargs
        )
    except httpx.HTTPError as exc:
        raise _unavailable() from exc
    if res.status_code >= 500:
        raise _unavailable()
    return res


# installation id → (token, 過期時間)
_token_cache: dict[int, tuple[str, float]] = {}


def installation_token(installation_id: int) -> str:
    cached = _token_cache.get(installation_id)
    if cached and cached[1] - time.time() > 5 * 60:
        return cached[0]
    res = _request("POST", f"{API}/app/installations/{installation_id}/access_tokens", token=app_jwt())
    if res.status_code == 404:
        raise ApiError("找不到這個 GitHub App 安裝，可能已被移除", status=404, code="INSTALLATION_NOT_FOUND")
    if res.status_code != 201:
        raise _unavailable()
    token = res.json()["token"]
    # GitHub 的 token 一小時過期；以一小時計算即可，到期前 5 分鐘重新換發
    _token_cache[installation_id] = (token, time.time() + 3600)
    return token


def get_installation(installation_id: int) -> Installation:
    res = _request("GET", f"{API}/app/installations/{installation_id}", token=app_jwt())
    if res.status_code == 404:
        raise ApiError("找不到這個 GitHub App 安裝，可能已被移除", status=404, code="INSTALLATION_NOT_FOUND")
    if res.status_code != 200:
        raise _unavailable()
    data = res.json()
    account = data.get("account") or {}
    return Installation(
        id=data["id"],
        account_id=account.get("id", 0),
        account_login=account.get("login", ""),
        account_type="Organization" if account.get("type") == "Organization" else "User",
        account_avatar_url=account.get("avatar_url"),
        repository_selection=data.get("repository_selection", "selected"),
    )


def list_installation_repositories(installation_id: int) -> list[Repository]:
    token = installation_token(installation_id)
    repos: list[Repository] = []
    page = 1
    while True:
        res = _request("GET", f"{API}/installation/repositories", token=token, params={"per_page": 100, "page": page})
        if res.status_code != 200:
            raise _unavailable()
        items = res.json().get("repositories", [])
        repos += [
            Repository(
                id=r["id"],
                full_name=r["full_name"],
                html_url=r["html_url"],
                default_branch=r.get("default_branch") or "main",
                private=bool(r.get("private")),
            )
            for r in items
        ]
        if len(items) < 100:
            return repos
        page += 1


def exchange_user_code(code: str) -> str:
    """把安裝時取得的使用者授權碼換成使用者 token"""
    settings = get_settings()
    if not settings.github_client_id or not settings.github_client_secret:
        raise _not_configured("GITHUB_CLIENT_ID／GITHUB_CLIENT_SECRET")
    try:
        res = httpx.post(
            OAUTH_TOKEN_URL,
            data={"client_id": settings.github_client_id, "client_secret": settings.github_client_secret, "code": code},
            headers={"Accept": "application/json"},
            timeout=TIMEOUT,
        )
    except httpx.HTTPError as exc:
        raise _unavailable() from exc
    token = res.json().get("access_token") if res.status_code == 200 else None
    if not token:
        raise ApiError("GitHub 授權已失效，請重新連結", status=400, code="GITHUB_AUTH_FAILED")
    return token


def user_installation_ids(user_token: str) -> set[int]:
    """登入者可以存取的 GitHub App 安裝"""
    ids: set[int] = set()
    page = 1
    while True:
        res = _request("GET", f"{API}/user/installations", token=user_token, params={"per_page": 100, "page": page})
        if res.status_code != 200:
            raise ApiError("GitHub 授權已失效，請重新連結", status=400, code="GITHUB_AUTH_FAILED")
        items = res.json().get("installations", [])
        ids |= {i["id"] for i in items}
        if len(items) < 100:
            return ids
        page += 1


# ---------- 讀取 repo 內容（同步 branch、commit、PR 用；皆以 installation token 呼叫） ----------

MAX_PAGES = 10
"""分頁上限：每頁 100 筆，最多讀 1000 筆，避免異常的 repo 拖垮同步"""


@dataclass(frozen=True)
class Branch:
    name: str
    sha: str


@dataclass(frozen=True)
class Commit:
    sha: str
    message: str
    """commit 訊息第一行"""
    author_name: str
    author_login: str | None
    author_github_id: int | None
    url: str
    committed_at: datetime


@dataclass(frozen=True)
class PullRequest:
    github_id: int
    number: int
    title: str
    body: str
    url: str
    author_login: str
    author_github_id: int | None
    head_branch: str
    base_branch: str
    head_sha: str
    state: str
    """open、closed、merged（GitHub 的 closed 再依 merged_at 區分）"""
    draft: bool
    requested_reviewers: list[str]
    opened_at: datetime
    merged_at: datetime | None
    closed_at: datetime | None
    merge_commit_sha: str | None
    updated_at: datetime


@dataclass(frozen=True)
class PullRequestDetail:
    """列表沒有提供、要另外查詢的 PR 資訊"""

    additions: int
    deletions: int
    changed_files: list[str]
    merged_by_login: str | None
    merged_by_github_id: int | None
    review_state: str
    """none、approved、changes_requested、commented"""
    checks_state: str
    """none、pending、passed、failed"""


def _ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def _repo_url(full_name: str, path: str) -> str:
    return f"{API}/repos/{full_name}/{path}"


def _get_json(url: str, token: str, **params: Any) -> Any:
    res = _request("GET", url, token=token, params=params or None)
    if res.status_code == 404:
        raise ApiError("GitHub 上找不到這個 repo 或內容，可能已被刪除或沒有授權", status=404, code="GITHUB_NOT_FOUND")
    if res.status_code in (401, 403):
        raise ApiError("GitHub App 沒有讀取這個 repo 的權限，請重新連結", status=403, code="GITHUB_FORBIDDEN")
    if res.status_code != 200:
        raise _unavailable()
    return res.json()


def _paged(url: str, token: str, **params: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        batch = _get_json(url, token, per_page=100, page=page, **params)
        items += batch
        if len(batch) < 100:
            break
    return items


def list_branches(token: str, full_name: str) -> list[Branch]:
    return [Branch(name=b["name"], sha=b["commit"]["sha"]) for b in _paged(_repo_url(full_name, "branches"), token)]


def _commit(data: dict[str, Any]) -> Commit:
    info = data.get("commit") or {}
    git_author = info.get("author") or {}
    account = data.get("author") or {}  # GitHub 帳號；作者的 email 沒有綁定帳號時為空
    return Commit(
        sha=data["sha"],
        message=(info.get("message") or "").split("\n", 1)[0],
        author_name=git_author.get("name") or account.get("login") or "",
        author_login=account.get("login"),
        author_github_id=account.get("id"),
        url=data.get("html_url") or "",
        committed_at=_ts(git_author.get("date")) or datetime.now(UTC),
    )


def branch_commits(token: str, full_name: str, base: str, head: str) -> list[Commit]:
    """head 有、base 沒有的 commit（也就是這個 branch 自己的 commit），新的在前。

    用 compare 而不是列出 branch 上的所有 commit：後者會把 base 的整段歷史一起帶進來。
    compare 最多回傳 250 筆，任務 branch 不會超過。
    """
    # branch 名稱可以含 /（feat/S221-x），GitHub 的 compare 直接接受；其他特殊字元才編碼
    path = f"compare/{quote(base, safe='/')}...{quote(head, safe='/')}"
    data = _get_json(_repo_url(full_name, path), token)
    commits = [_commit(c) for c in data.get("commits", [])]
    return sorted(commits, key=lambda c: c.committed_at, reverse=True)


def branch_compare(token: str, full_name: str, base: str, head: str) -> tuple[list[Commit], list[str]]:
    """branch 自己的 commit（新的在前）與變更的檔案路徑：同一次 compare 就有，不用另外查 PR 的檔案。
    新 branch 的 AI 檢查（services/branch_check.py）用；檔案最多 300 個，只取路徑"""
    path = f"compare/{quote(base, safe='/')}...{quote(head, safe='/')}"
    data = _get_json(_repo_url(full_name, path), token)
    commits = sorted((_commit(c) for c in data.get("commits", [])), key=lambda c: c.committed_at, reverse=True)
    return commits, [f["filename"] for f in data.get("files", []) if f.get("filename")]


def _pull_request(data: dict[str, Any]) -> PullRequest:
    user = data.get("user") or {}
    state = "merged" if data.get("merged_at") else data["state"]
    return PullRequest(
        github_id=data["id"],
        number=data["number"],
        title=data.get("title") or "",
        body=data.get("body") or "",
        url=data.get("html_url") or "",
        author_login=user.get("login") or "",
        author_github_id=user.get("id"),
        head_branch=data["head"]["ref"],
        base_branch=data["base"]["ref"],
        head_sha=data["head"]["sha"],
        state=state,
        draft=bool(data.get("draft")),
        requested_reviewers=[r["login"] for r in data.get("requested_reviewers") or []],
        opened_at=_ts(data.get("created_at")) or datetime.now(UTC),
        merged_at=_ts(data.get("merged_at")),
        closed_at=_ts(data.get("closed_at")),
        merge_commit_sha=data.get("merge_commit_sha"),
        updated_at=_ts(data.get("updated_at")) or datetime.now(UTC),
    )


def list_pull_requests(token: str, full_name: str) -> list[PullRequest]:
    """所有 PR（含已關閉、已合併），最近更新的在前"""
    items = _paged(_repo_url(full_name, "pulls"), token, state="all", sort="updated", direction="desc")
    return [_pull_request(p) for p in items]


def _review_state(reviews: list[dict[str, Any]]) -> str:
    """每位審查者以最後一次審查為準：有人要求修改就是 changes_requested，否則有人核准就是 approved"""
    latest: dict[str, str] = {}
    for r in reviews:
        state = r.get("state", "")
        if state in ("APPROVED", "CHANGES_REQUESTED", "COMMENTED"):
            login = (r.get("user") or {}).get("login", "")
            # 留言不會覆蓋同一個人之前的核准或要求修改
            if state != "COMMENTED" or login not in latest:
                latest[login] = state
    states = set(latest.values())
    if "CHANGES_REQUESTED" in states:
        return "changes_requested"
    if "APPROVED" in states:
        return "approved"
    return "commented" if states else "none"


def _checks_state(runs: list[dict[str, Any]]) -> str:
    if not runs:
        return "none"
    if any(r.get("status") != "completed" for r in runs):
        return "pending"
    ok = ("success", "neutral", "skipped")
    return "passed" if all(r.get("conclusion") in ok for r in runs) else "failed"


def pull_request_detail(token: str, full_name: str, pr: PullRequest) -> PullRequestDetail:
    data = _get_json(_repo_url(full_name, f"pulls/{pr.number}"), token)
    files = _paged(_repo_url(full_name, f"pulls/{pr.number}/files"), token)
    reviews = _paged(_repo_url(full_name, f"pulls/{pr.number}/reviews"), token)
    runs = _get_json(_repo_url(full_name, f"commits/{pr.head_sha}/check-runs"), token, per_page=100)
    merged_by = data.get("merged_by") or {}
    return PullRequestDetail(
        additions=data.get("additions", 0),
        deletions=data.get("deletions", 0),
        changed_files=[f["filename"] for f in files],
        merged_by_login=merged_by.get("login"),
        merged_by_github_id=merged_by.get("id"),
        review_state=_review_state(reviews),
        checks_state=_checks_state(runs.get("check_runs", [])),
    )


@dataclass(frozen=True)
class PullRequestFile:
    path: str
    status: str
    """added、modified、removed、renamed…"""
    patch: str | None
    """unified diff；二進位或太大的檔案 GitHub 不提供"""


def pull_request_files(token: str, full_name: str, number: int) -> list[PullRequestFile]:
    """PR 的檔案變更（含每個檔案的 diff），給 AI 驗收檢查讀程式碼用"""
    files = _paged(_repo_url(full_name, f"pulls/{number}/files"), token)
    return [
        PullRequestFile(path=f["filename"], status=f.get("status", "modified"), patch=f.get("patch")) for f in files
    ]
