"""任務。對應 frontend/src/types/task.ts"""

from typing import Literal

from pydantic import computed_field

from app.schemas.acceptance import AcceptanceItemState, Delivery
from app.schemas.base import ApiModel
from app.schemas.member import Domain
from app.schemas.project import ReviewPolicy

TaskState = Literal[
    "DRAFT",
    "AI_DRAFT",
    "PENDING_MEMBER",
    "RETURNED",
    "ASSIGNED",
    "TODO",
    "IN_PROGRESS",
    "IN_REVIEW",
    "DONE",
    "DEFERRED",
]
"""DEFERRED：延後到之後的 Sprint"""

CarryStatus = Literal["pending", "accepted", "returned"]
NegotiateTarget = Literal["scope", "ac", "points", "assignee", "other"]


class PullRequest(ApiModel):
    number: int
    status: Literal["open", "merged", "closed"]
    url: str | None = None
    tests: Literal["passed", "failed", "none"] | None = None
    """CI 結果；還在執行（pending）時為 none"""
    changed_files: list[str] | None = None
    summary: str | None = None
    """PR 說明"""
    # 以下由 GitHub 同步提供（示範資料沒有）
    title: str | None = None
    draft: bool = False
    head_branch: str | None = None
    head_sha: str | None = None
    """PR 目前最新的 commit；AI 驗收檢查用它判斷結果是否過期"""
    review_state: Literal["none", "approved", "changes_requested", "commented"] = "none"
    additions: int = 0
    deletions: int = 0
    synced_at: str | None = None


class Negotiation(ApiModel):
    by_id: str
    reason: str
    suggest_id: str | None
    target: NegotiateTarget | None = None


class PlanConfirm(ApiModel):
    """成員對「延後或調整」的回覆"""

    member_id: str
    status: Literal["agree", "object"]
    note: str
    at: str


class ReturnSnapshot(ApiModel):
    """協商退回當下的內容，用來列出 Leader 修改了哪些地方"""

    title: str
    acceptance_criteria: list[str]
    story_points: int
    story_points_reason: str
    assignee_id: str
    policy: ReviewPolicy


class TaskDependency(ApiModel):
    id: str
    reason: str


ADDED_EPICS = ("手動任務", "延伸任務")
"""新增的任務（手動新增、依 branch 建立）的 epic"""

PLAN_DRAFT_STORY = "Leader 新增"
"""規劃時 Leader 手動新增的草稿（POST /tasks）也用 epic 手動任務，story 是這個；
它們走規劃流程（Leader、Sprint 啟動前刪除），不算「新增的任務」"""


def is_added(epic: str, story: str) -> bool:
    return epic in ADDED_EPICS and not (epic == "手動任務" and story == PLAN_DRAFT_STORY)


class Task(ApiModel):
    id: str
    sprint_id: int
    title: str
    description: str
    domain: Domain
    tags: list[str]
    story_points: int
    story_points_reason: str
    acceptance_criteria: list[str]
    epic: str
    story: str
    origin: Literal["ai", "human"]
    edited: bool
    """Leader 是否調整過 AI 建議"""
    state: TaskState
    assignee_id: str
    suggested_assignee_id: str | None
    suggest_reason: str
    policy: ReviewPolicy
    policy_reason: str
    reviewer_id: str | None
    approvals: list[str]
    claimed_at: str | None
    review_started_at: str | None
    pr: PullRequest | None
    branch: str
    negotiation: Negotiation | None
    source: str
    """來源句：任務來自會議紀錄的哪一句"""
    carry_tag: Literal["deferred", "multi"] | None
    multi_sprint: bool
    clarified: bool
    carry: bool | None
    """上輪未完成任務：true 帶入、false 延後、null 尚未決定"""
    carry_remove: bool = False
    """上輪未完成任務決定移除（carry 為 false）：啟動 Sprint 時刪除"""
    carry_assignee_id: str | None
    carry_points: int | None
    carry_status: CarryStatus | None
    depends_on: list[TaskDependency]
    """前置任務（需先完成）"""
    return_snapshot: ReturnSnapshot | None
    prev_state: TaskState | None
    scope: str
    out_of_scope: str
    responsibility: str
    deliverables: list[str]
    plan_confirms: list[PlanConfirm]
    delivery: Delivery | None
    acceptance_items: list[AcceptanceItemState] = []
    """每條驗收條件的 AI 判斷（可能比 acceptance_criteria 短，沒有的視為還沒檢查）"""
    ai_added_criteria: list[str] = []
    """新 branch 的 AI 檢查（services/branch_check.py）加進來、還在驗收條件裡的條件，畫面標示「AI 新增」"""
    completion_source: Literal["review", "github_merge"] | None = None
    """任務怎麼完成的：github_merge＝PR 合併自動完成；review＝舊資料（以前在看板上審查通過）"""

    @computed_field  # type: ignore[prop-decorator]
    @property
    def added(self) -> bool:
        """新增的任務（手動新增、依 branch 建立）：畫面標示「新增的任務」，負責人或 Leader 可以自己刪除"""
        return is_added(self.epic, self.story)


class UpdateTaskInput(ApiModel):
    """只傳要修改的欄位；assigneeId 為空字串表示未指派"""

    title: str | None = None
    story_points: int | None = None
    story_points_reason: str | None = None
    assignee_id: str | None = None
    acceptance_criteria: list[str] | None = None
    policy: ReviewPolicy | None = None
    multi_sprint: bool | None = None
    scope: str | None = None
    out_of_scope: str | None = None
    responsibility: str | None = None
    deliverables: list[str] | None = None


class CreateTaskInput(ApiModel):
    title: str
    domain: Domain
    story_points: int
    story_points_reason: str
    assignee_id: str
    """空字串表示未指派，核准前檢查會擋下"""
    acceptance_criteria: list[str]
    policy: ReviewPolicy
    source: str


class AddSprintTaskInput(ApiModel):
    """派工後或 Sprint 進行中手動新增任務（Active Board、Sprint 規劃的派工追蹤）"""

    title: str
    domain: Domain
    story_points: int
    assignee_id: str = ""
    """空字串表示指派給自己；成員只能指派給自己"""
    acceptance_criteria: list[str] = []
    """空白的會略過；全部空白時依領域補預設驗收條件"""
    description: str = ""
    branch: str | None = None
    """已經有 branch 的話直接填實際的名稱（不填則產生 feat/S301-task）；不能和其他任務的 branch 相同，
    名稱也不能看起來是另一個既有任務的 branch（例如 feat/S215-xxx，而 S-215 已經存在）"""
    depends_on: list[str] = []
    """前置任務的編號（最多 5 個）：這個任務要等它們先完成。任務必須存在、不是已完成或已延後、不是之後 Sprint 的任務"""
    ai_added_criteria: list[str] = []
    """`acceptance_criteria` 裡由 AI 依 branch 整理、使用者收下的那幾條（最多 12 條，每一條要和 `acceptance_criteria`
    裡的某一條完全相同）：這些條件標示「AI 新增」"""


OverlapRelation = Literal["duplicate", "overlap", "conflict"]


class TaskOverlapFinding(ApiModel):
    """新任務與 Sprint 裡某個既有任務的關係（AI 的提醒，不會修改任何任務）"""

    task_id: str
    title: str
    assignee_id: str
    relation: OverlapRelation
    """duplicate 幾乎一樣；overlap 部分重疊；conflict 做法或目標互相衝突"""
    reason: str


class SuggestedPrerequisite(ApiModel):
    """AI 認為新任務可能要等它先完成的任務（只是建議：新增任務時由使用者決定要不要加入為前置任務）"""

    task_id: str
    title: str
    assignee_id: str
    state: str
    reason: str


class TaskOverlapCheck(ApiModel):
    """POST /sprints/{id}/tasks/check：新增前的重複檢查（不會新增任何東西）"""

    checked: bool
    """false：沒有檢查（Sprint 沒有其他任務、AI 無法使用或失敗、這位成員一分鐘內檢查太多次）；仍然可以新增"""
    summary: str
    findings: list[TaskOverlapFinding]
    suggested_prerequisites: list[SuggestedPrerequisite] = []
    """AI 建議的前置任務（最多 5 個，不含已完成、已延後的任務）；沒有時是空陣列"""
    suggested_criteria: list[str] = []
    """填了 branch、而且讀得到它的 commit 時，AI 依 branch 實際做的事整理的驗收條件（最多 5 條，每條 2–200 字，
    不重複使用者已經寫的）；沒有時是空陣列。新增任務時由使用者收下（`acceptanceCriteria` 加上 `aiAddedCriteria`）"""
    branch_note: str = ""
    """和 branch 有關的說明（沒有填 branch 時是空字串）：例如 GitHub 上找不到這個 branch、還沒有 commit、讀取失敗、
    AI 次數用完，所以沒有依 branch 整理驗收條件"""


class NegotiateInput(ApiModel):
    reason: str
    suggest_id: str | None
    target: NegotiateTarget | None = None


class ReviseTaskInput(ApiModel):
    """協商退回後，Leader 編輯並重新派工"""

    title: str
    story_points: int
    acceptance_criteria: list[str]
    assignee_id: str
    policy: ReviewPolicy


class SetCarryInput(ApiModel):
    """上輪未完成任務：帶入、延後或移除（assignee_id、points 省略表示不變）"""

    carry: bool | None
    remove: bool = False
    """true：移除，啟動 Sprint 時刪除（carry 需為 false）"""
    assignee_id: str | None = None
    points: int | None = None


class PlanConfirmBody(ApiModel):
    status: Literal["agree", "object"]
    note: str


class ResendResult(ApiModel):
    task: Task
    changes: list[str]


class SuggestAssigneeResult(ApiModel):
    task: Task
    fits: bool


class CountResult(ApiModel):
    count: int
