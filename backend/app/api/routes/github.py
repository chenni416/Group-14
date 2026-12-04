"""GitHub 整合 API

- repo 連結（Leader 限定；流程見 app/services/github_link.py）
- 同步 PR 與 commit（專案成員都可以觸發；流程見 app/services/github_sync.py）
"""

from fastapi import APIRouter, BackgroundTasks

from app.api.deps import Db, ProjectId, ProjectStore
from app.core.auth import AccountMember, CurrentMember
from app.core.errors import ApiError
from app.schemas.github import (
    ChooseRepositoryInput,
    CompleteInstallationInput,
    InstallUrl,
    LinkResult,
    SyncResult,
    TaskCommits,
)
from app.services import auto_check, github_link, github_sync, projects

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
    if result.new_commit_tasks:
        # 有新 commit 的任務，已經請 AI 檢查過的，在背景重新判定驗收條件（同步本身不用等）
        background.add_task(auto_check.run, current, list(result.new_commit_tasks))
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
