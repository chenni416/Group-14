"""GitHub 整合 API

- repo 連結（Leader 限定；流程見 app/services/github_link.py）
- 同步 PR 與 commit（專案成員都可以觸發；流程見 app/services/github_sync.py）
- webhook（GitHub 呼叫，不需要登入，以 X-Hub-Signature-256 簽章驗證；流程見 app/services/github_webhook.py）
"""

import json
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request

from app.api.deps import Db, ProjectId, ProjectStore
from app.core.auth import AccountMember, CurrentMember
from app.core.config import get_settings
from app.core.errors import ApiError
from app.integrations.github.webhook import verify_signature
from app.schemas.github import (
    BranchCheck,
    ChooseRepositoryInput,
    CompleteInstallationInput,
    CreateTaskFromBranchResult,
    InstallUrl,
    LinkResult,
    SyncResult,
    TaskCommits,
    WebhookAck,
)
from app.services import (
    ai_limits,
    auto_check,
    branch_check,
    branch_task,
    github_link,
    github_sync,
    github_webhook,
    projects,
    scope_check,
)

router = APIRouter(tags=["GitHub 整合"])


def _member_id(me: CurrentMember):
    member_id = projects.parse_uuid(me.id)
    if member_id is None:
        raise ApiError("示範資料無法連結 GitHub，請以 GitHub 登入", status=400, code="NOT_A_GITHUB_MEMBER")
    return member_id


@router.get(
    "/github/install-url", operation_id="github.installUrl", summary="GitHub App 安裝網址", response_model=InstallUrl
)
def install_url(me: CurrentMember, db: Db, project_id: ProjectId = None) -> InstallUrl:
    return InstallUrl(url=github_link.start_link(db, _member_id(me), project_id))


@router.post(
    "/github/installations",
    operation_id="github.completeInstallation",
    summary="GitHub App 安裝完成：驗證並綁定 repo",
    response_model=LinkResult,
)
def complete_installation(body: CompleteInstallationInput, me: AccountMember, db: Db) -> LinkResult:
    return github_link.complete_link(db, _member_id(me), body)


@router.put(
    "/github/repository",
    operation_id="github.chooseRepository",
    summary="從授權的 repo 中選擇要連結的",
    response_model=LinkResult,
)
def choose_repository(
    body: ChooseRepositoryInput, me: CurrentMember, db: Db, project_id: ProjectId = None
) -> LinkResult:
    return github_link.choose_repository(db, _member_id(me), project_id, body.repo_full_name)


@router.delete("/github/repository", operation_id="github.unlink", summary="解除 repo 連結", status_code=204)
def unlink(me: CurrentMember, db: Db, project_id: ProjectId = None) -> None:
    github_link.unlink(db, _member_id(me), project_id)


# ---------- 同步 PR 與 commit ----------


@router.post(
    "/github/sync",
    operation_id="github.sync",
    summary="同步 GitHub 的 branch、commit、PR，並推進任務狀態",
    response_model=SyncResult,
)
def sync(
    me: CurrentMember, db: Db, store: ProjectStore, background: BackgroundTasks, project_id: ProjectId = None
) -> SyncResult:
    current = projects.require_current_project_id(db, _member_id(me), project_id)
    # 狀態變更寫在 store 上，由 ProjectStore 在請求結束時寫回；PR、commit 直接寫入資料表，一起 commit
    result = github_sync.sync_project(db, store, current)
    # 背景工作依加入的順序執行：先檢查有沒有做了現有條件沒涵蓋的事（scope_check，已對應任務的 branch 有新 commit），
    # 再重新判定驗收條件（auto_check，PR 有新 commit 而且已經請 AI 檢查過的任務）；同步本身不用等
    if result.scope_check_tasks:
        background.add_task(scope_check.run, current, list(result.scope_check_tasks))
    if result.new_commit_tasks:
        background.add_task(auto_check.run, current, list(result.new_commit_tasks))
    # 新發現、沒有對應任務的 branch（以及之前還沒檢查完的），在背景請 AI 檢查；沒有等待中的 branch 時很快就結束
    background.add_task(branch_check.run, current)
    return result


@router.get(
    "/tasks/{id}/commits",
    operation_id="github.taskCommits",
    summary="任務 branch 上的 commit",
    response_model=TaskCommits,
)
def task_commits(id: str, me: CurrentMember, db: Db, project_id: ProjectId = None) -> TaskCommits:
    member_id = projects.parse_uuid(me.id)
    if member_id is None:  # 示範資料沒有連結 GitHub
        return TaskCommits(branch="", commits=[], synced_at=None)
    return github_sync.task_commits(db, projects.require_current_project_id(db, member_id, project_id), id)


# ---------- 新 branch 的 AI 檢查 ----------


@router.get(
    "/github/branch-checks",
    operation_id="github.branchChecks",
    summary="沒有對應任務的 branch，與 AI 檢查的結果（專案成員都可以看）",
    response_model=list[BranchCheck],
)
def branch_checks(me: CurrentMember, db: Db, project_id: ProjectId = None) -> list[BranchCheck]:
    member_id = projects.parse_uuid(me.id)
    if member_id is None:  # 示範資料沒有連結 GitHub
        return []
    return branch_check.list_checks(db, projects.require_current_project_id(db, member_id, project_id))


@router.post(
    "/github/branch-checks/{check_id}/recheck",
    operation_id="github.recheckBranchCheck",
    summary="請 AI 重新檢查這個 branch（專案成員都可以；規則與第一次相同，只會修改作者自己的任務）",
    response_model=BranchCheck,
)
def recheck_branch_check(check_id: str, me: CurrentMember, db: Db, project_id: ProjectId = None) -> BranchCheck:
    current = projects.require_current_project_id(db, _member_id(me), project_id)
    cid = projects.parse_uuid(check_id)
    if cid is None:
        raise ApiError("找不到這個 branch 的檢查紀錄", status=404, code="NOT_FOUND")
    existing = branch_check.get_check(db, current, cid)  # 不是這個專案的 → 404
    # 頻率限制：已經建立任務的 branch 不會再呼叫 AI，不算次數；其他每位成員每分鐘最多 ai_limits.AI_CALLS_PER_MINUTE 次
    if existing.status != "task_created" and not ai_limits.allow_ai(me.id):
        raise ApiError(ai_limits.LIMIT_TEXT, status=429, code="AI_RATE_LIMITED")
    branch_check.recheck(current, cid)
    db.expire_all()  # 檢查在另一個連線寫入結果，這個連線要重新讀取
    return branch_check.get_check(db, current, cid)


@router.post(
    "/github/branch-checks/{check_id}/create-task",
    operation_id="github.createTaskFromBranch",
    summary="依這個沒有對應任務的 branch 建立任務（專案成員都可以；AI 草擬標題與驗收條件，不會修改別人的任務）",
    response_model=CreateTaskFromBranchResult,
)
def create_task_from_branch(
    check_id: str, me: CurrentMember, db: Db, project_id: ProjectId = None
) -> CreateTaskFromBranchResult:
    current = projects.require_current_project_id(db, _member_id(me), project_id)
    cid = projects.parse_uuid(check_id)
    if cid is None:
        raise ApiError("找不到這個 branch 的檢查紀錄", status=404, code="NOT_FOUND")
    return branch_task.create_task(db, me, current, cid)


# ---------- webhook ----------


async def _raw_body(request: Request) -> bytes:
    """簽章要用原始位元組驗證；路由本身是同步函式（資料庫操作），所以由 dependency 讀取 body"""
    return await request.body()


@router.post(
    "/github/webhook",
    operation_id="github.webhook",
    summary="接收 GitHub App 的 webhook（以簽章驗證，不需要登入）",
    response_model=WebhookAck,
    status_code=202,
)
def webhook(
    db: Db,
    background: BackgroundTasks,
    body: Annotated[bytes, Depends(_raw_body)],
    event: Annotated[str, Header(alias="X-GitHub-Event")],
    delivery_id: Annotated[str, Header(alias="X-GitHub-Delivery")],
    signature: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
) -> WebhookAck:
    secret = get_settings().github_webhook_secret
    if not secret:
        raise ApiError("伺服器沒有設定 GITHUB_WEBHOOK_SECRET", status=503, code="WEBHOOK_NOT_CONFIGURED")
    if not verify_signature(secret, body, signature):
        raise ApiError("webhook 簽章驗證失敗", status=401, code="INVALID_SIGNATURE")
    try:
        payload: Any = json.loads(body)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        raise ApiError("webhook 內容不是 JSON 物件", status=400, code="INVALID_PAYLOAD")
    status = github_webhook.record(db, delivery_id, event, payload)
    if status == "received":
        # 先回應 GitHub（它等超過 10 秒就當作失敗），同步在背景進行
        background.add_task(github_webhook.process, delivery_id)
    return WebhookAck(status=status)
