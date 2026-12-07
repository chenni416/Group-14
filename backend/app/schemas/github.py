"""GitHub repo 連結（GitHub App 安裝流程）"""

from typing import Literal

from app.schemas.base import ApiModel


class InstallUrl(ApiModel):
    url: str
    """GitHub App 的安裝網址（含簽章過的 state）"""


class CompleteInstallationInput(ApiModel):
    """GitHub 安裝完成後帶回前端 /github/callback 的參數"""

    state: str
    code: str | None = None
    """使用者授權碼：用來確認這個安裝是登入者可以存取的"""
    installation_id: int | None = None
    setup_action: str | None = None
    """install、update；request 表示送出安裝請求、等待 repo 擁有者核准"""


class GithubRepository(ApiModel):
    id: int
    full_name: str
    html_url: str
    private: bool


class LinkResult(ApiModel):
    status: Literal["linked", "pending", "choose_repo"]
    """linked 已連結；pending 等待 repo 擁有者核准；choose_repo 安裝沒有包含填寫的 repo，請從授權的 repo 中選擇"""
    repo_full_name: str | None = None
    """已連結或原本填寫的 repo"""
    repositories: list[GithubRepository] = []
    """status 為 choose_repo 時，這個安裝授權的 repo"""


class ChooseRepositoryInput(ApiModel):
    repo_full_name: str


# ---------- 同步 PR 與 commit（app/services/github_sync.py） ----------

TaskStateName = Literal["TODO", "IN_PROGRESS", "IN_REVIEW", "DONE"]


class TaskTransition(ApiModel):
    """同步時自動推進的任務狀態"""

    task_id: str
    from_state: TaskStateName
    to_state: TaskStateName
    reason: str


class SyncResult(ApiModel):
    synced_at: str = ""
    branches: int = 0
    """對應到任務的 branch 數"""
    commits: int = 0
    """這次新增的 commit 數"""
    pull_requests: int = 0
    """對應到任務的 PR 數"""
    transitions: list[TaskTransition] = []
    warnings: list[str] = []
    """沒有中斷同步、但需要人處理的情況，例如偵測到 PR 卻找不到審查者"""
    new_commit_tasks: list[str] = []
    """PR 出現新 commit（head commit 變了）的任務編號；其中已經請 AI 檢查過的，會在背景重新判定驗收條件"""


class BranchCommit(ApiModel):
    """任務 branch 上的一個 commit（交付與驗收顯示用）"""

    sha: str
    message: str
    author_name: str
    author_login: str | None
    url: str
    branch: str
    committed_at: str


class TaskCommits(ApiModel):
    branch: str
    """任務規劃時的 branch 名稱"""
    commits: list[BranchCommit]
    synced_at: str | None
    """專案最後一次同步時間；從未同步時為空"""


class WebhookAck(ApiModel):
    """POST /github/webhook 的回應（給 GitHub 的 Recent Deliveries 看，方便除錯）"""

    status: Literal["received", "ignored", "duplicate"]
    """received 已記錄、等待處理；ignored 不需要處理的事件；duplicate 同一個通知已經收過"""
