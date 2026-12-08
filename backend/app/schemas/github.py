"""GitHub repo 連結（GitHub App 安裝流程）"""

from typing import Literal

from pydantic import Field

from app.schemas.base import ApiModel
from app.schemas.task import SuggestedPrerequisite, Task, TaskOverlapFinding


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
    new_branches: list[str] = []
    """這次同步新發現、沒有對應任務的 branch；背景請 AI 檢查（services/branch_check.py）"""
    new_commit_tasks: list[str] = []
    """PR 出現新 commit（head commit 變了）的任務編號；其中已經請 AI 檢查過的，會在背景重新判定驗收條件"""
    scope_check_tasks: list[str] = Field(default=[], exclude=True)
    """已對應到任務的 branch 有新的 commit（還沒有 PR 也算）或 PR 的 head 變了的任務編號；背景會檢查有沒有做了
    現有驗收條件沒涵蓋的事（services/scope_check.py）。只給後端自己用，**不會出現在 API 的回應裡**（API 欄位沒有變）"""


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


# ---------- 新 branch 的 AI 檢查（app/services/branch_check.py） ----------

BranchCheckStatus = Literal[
    "pending",
    "linked",
    "criteria_added",
    "conflict",
    "needs_attention",
    "unassigned",
    "failed",
    "unclear",
    "task_created",
]


class BranchCheck(ApiModel):
    """一個沒有對應任務的 branch，與 AI 檢查它的結果"""

    id: str
    branch: str
    branch_url: str
    """branch 在 GitHub 的網址"""
    author_login: str | None = None
    author_member_id: str | None = None
    pr_number: int | None = None
    pr_title: str | None = None
    status: BranchCheckStatus
    """pending 等待檢查；linked 已把任務的 branch 設成這個；criteria_added 已新增驗收條件；
    conflict 和別人的任務重複或衝突（只提醒，沒有改任何任務）；needs_attention 需要人處理
    （例如那是別人的任務、或任務已經有別的 branch）；unassigned 找不到可以處理的負責人；
    failed AI 檢查失敗；unclear AI 無法判斷；task_created 已經依這個 branch 建立了一張新任務"""
    matched_task_id: str | None = None
    added_criteria: list[str] = []
    conflict_task_ids: list[str] = []
    reason: str = ""
    checked_at: str | None = None
    created_at: str


class CreateTaskFromBranchResult(ApiModel):
    """POST /github/branch-checks/{id}/create-task：依 branch 建立的新任務"""

    task: Task
    check: BranchCheck
    overlaps: list[TaskOverlapFinding] = []
    """AI 認為和這個 branch 重複、重疊或衝突的任務（已通知負責人，沒有修改它們）"""
    used_fallback: bool = False
    """AI 無法使用、失敗或這位成員一分鐘內用太多次，標題與驗收條件是由 PR 標題或 commit 訊息與預設條件產生的"""
    suggested_prerequisites: list[SuggestedPrerequisite] = []
    """AI 建議的前置任務：已經存進新任務的前置任務（理由是「AI 建議」），因為只動到這張全新的任務"""
