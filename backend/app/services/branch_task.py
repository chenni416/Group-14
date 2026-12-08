"""依沒有對應任務的 branch 建立新任務：成員按「建立任務」，AI 依 branch 的內容草擬標題與驗收條件。

這是「新 branch 的 AI 檢查」（services/branch_check.py）判斷不出它屬於任何任務（unassigned、unclear）之後的出口：
工作已經在做了，就補一張任務來追蹤，不必先開任務才能開工。

規則（程式決定，不由 AI 決定；AI 的輸出不被信任）：
- 只有狀態是 unassigned、unclear 的 branch 可以建立；任務放進**進行中的 Sprint**，狀態 To Do
  （下次同步依 commit 變成 In Progress）
- 負責人是 branch 作者（用 GitHub 帳號對應到專案成員）；找不到作者時是按下按鈕的人。
  成員只能建立「自己的」任務，Leader 可以建立給別人（和手動新增任務相同）
- 任務的 branch 記成這個 branch，之後的 commit 與 PR 用 tasks.branch 追蹤，**不改 GitHub 上的 branch 名稱**
- 標題 40 字內、驗收條件 1–5 條（2–200 字、不重複）；AI 失敗時用 PR 標題或第一個 commit 與預設驗收條件，並在回應裡說明
- AI 也會指出和哪些任務重複、重疊或衝突：**只通知那些任務的負責人，絕不修改別人的任務**，建立仍然會進行
- AI 也會建議這張新任務可能要等哪些任務先完成（前置任務）：驗證之後存進**新任務自己**的前置任務（理由是「AI 建議」），
  只動到這張全新的任務、新任務沒有人依賴所以不會形成循環，也不會改到任何別人的任務
- 頻率限制（services/ai_limits.py）：這位成員一分鐘內用太多次時不呼叫 AI，直接用 PR 標題或 commit 與預設條件建立
- 短時間內重複送出同樣標題的任務會被擋下（services/task_guard.py）
- AI 呼叫期間不持有專案的鎖、也不佔用資料庫連線：先讀取並整理、結束交易，呼叫 AI，最後再重新載入（這時才上鎖）寫回
"""

import logging
import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm import LlmClient, get_llm
from app.ai.prompts import load_prompt
from app.ai.schemas import LlmBranchTask
from app.core.errors import ApiError
from app.models import GithubBranchCheck as CheckRow
from app.models import Task as TaskRow
from app.repo import db_store
from app.repo.memory import MemoryStore
from app.schemas.github import CreateTaskFromBranchResult
from app.schemas.member import Member
from app.schemas.sprint import Sprint
from app.schemas.task import SuggestedPrerequisite, Task, TaskDependency, TaskOverlapFinding
from app.services import ai_limits, branch_check, github_sync, task_edit_flow, task_guard, task_overlap
from app.services._render import block

log = logging.getLogger(__name__)

ELIGIBLE = ("unassigned", "unclear")
MAX_TITLE = 40
MAX_DESCRIPTION = 200
MAX_CRITERIA = 5
DEFAULT_POINTS = 2
_PREFIX = re.compile(r"^(feat|fix|docs|chore|refactor|test|style|perf|build|ci|revert)(\([^)]*\))?!?:\s*", re.I)


# ---------- 規則（不呼叫 AI、不碰資料庫，可以單獨測試） ----------


def strip_prefix(message: str) -> str:
    """commit 訊息的第一行，去掉 feat:、fix(scope): 之類的前綴"""
    headline = message.strip().splitlines()[0] if message.strip() else ""
    return _PREFIX.sub("", headline).strip()


def fallback_title(facts: branch_check.Facts) -> str:
    title = (
        strip_prefix(facts.pr_title or "")
        or next((t for t in (strip_prefix(m) for m in facts.commits) if t), "")
        or facts.branch.rsplit("/", 1)[-1]
    )
    return " ".join(title.split())[:MAX_TITLE]


def clean_title(raw: str, facts: branch_check.Facts) -> str:
    title = " ".join(raw.split())[:MAX_TITLE].strip()
    return title or fallback_title(facts)


def clean_criteria(raw: list[str]) -> list[str]:
    """AI 草擬的驗收條件：2–200 字、去掉重複、最多 MAX_CRITERIA 條"""
    seen: set[str] = set()
    out: list[str] = []
    for text in raw[:20]:
        text = " ".join(text.split())
        key = "".join(text.split()).lower()
        if not 2 <= len(text) <= 200 or key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= MAX_CRITERIA:
            break
    return out


@dataclass
class Draft:
    title: str
    description: str
    criteria: list[str]
    overlaps: list[TaskOverlapFinding]
    used_fallback: bool
    prerequisites: list[SuggestedPrerequisite] = field(default_factory=list)
    limited: bool = False
    """這位成員一分鐘內用太多次，沒有呼叫 AI"""


def make_draft(
    facts: branch_check.Facts,
    domain: str,
    tasks: dict[str, Task],
    result: LlmBranchTask | None,
    *,
    limited: bool = False,
) -> Draft:
    """AI 的草稿（result）加上程式的檢查；result 為 None（AI 失敗或沒有呼叫）時用 PR 標題或 commit 與預設條件"""
    if result is None:
        title = fallback_title(facts)
        return Draft(
            title, f"{title}。", task_edit_flow.default_criteria(domain), [], used_fallback=True, limited=limited
        )
    criteria = clean_criteria(result.criteria)
    description = " ".join(result.description.split())[:MAX_DESCRIPTION]
    title = clean_title(result.title, facts)
    return Draft(
        title,
        description or f"{title}。",
        criteria or task_edit_flow.default_criteria(domain),
        task_overlap.clean_findings(result.overlaps, tasks),
        used_fallback=not criteria,
        prerequisites=task_overlap.clean_prerequisites(result.suggested_prerequisites, tasks),
    )


def facts_from_row(row: CheckRow) -> branch_check.Facts:
    """GitHub 讀不到時，只用已經記錄的資料（branch、作者、PR 標題）"""
    return branch_check.Facts(
        branch=row.branch,
        author_login=row.author_login,
        pr_number=row.pr_number,
        pr_title=row.pr_title,
        pr_body="",
        commits=[],
        files=[],
        head_sha=row.head_sha,
        latest_commit_at=None,
    )


def render_user(store: MemoryStore, facts: branch_check.Facts, tasks: dict[str, Task]) -> str:
    return (
        block("branch", branch_check.branch_text(facts))
        + "\n\n"
        + block("sprint_tasks", "\n".join(task_overlap.task_line(store, t) for t in tasks.values()))
    )


def active_sprint(store: MemoryStore) -> Sprint:
    sprint = store.sprints.get(store.active_sprint_id)
    if sprint is None or sprint.status != "active":
        raise ApiError("目前沒有進行中的 Sprint，沒辦法建立任務", status=409, code="NO_ACTIVE_SPRINT")
    return sprint


def pick_assignee(store: MemoryStore, me: Member, author: Member | None) -> Member:
    """branch 作者；找不到時是按下按鈕的人。成員只能建立自己的任務，Leader 可以建立給別人"""
    assignee = author or me
    if assignee.id != me.id and me.role != "Leader":
        raise ApiError(
            f"這個 branch 是 {assignee.name} 開的，只有他本人或 Leader 可以依它建立任務",
            status=403,
            code="FORBIDDEN",
        )
    return assignee


def _ensure_eligible(row: CheckRow) -> None:
    if row.status not in ELIGIBLE:
        raise ApiError(
            "只有「未指派」或「無法判斷」的 branch 可以建立任務；其他狀態請直接到對應的任務處理",
            status=409,
            code="INVALID_STATE",
        )


def _ensure_free(store: MemoryStore, branch: str) -> None:
    owner = next((t.id for t in store.tasks.values() if t.branch == branch), None)
    if owner:
        raise ApiError(f"{owner} 已經記錄了這個 branch，不需要再建立任務", status=409, code="CONFLICT")


# ---------- 執行 ----------


def create_task(
    db: Session, me: Member, project_id: uuid.UUID, check_id: uuid.UUID, llm: LlmClient | None = None
) -> CreateTaskFromBranchResult:
    # 1. 讀取：確認可以建立、整理要給 AI 的資料，然後結束交易（不持有連線與鎖）
    row = db.get(CheckRow, check_id)
    if row is None or row.project_id != project_id:
        raise ApiError("找不到這個 branch 的檢查紀錄", status=404, code="NOT_FOUND")
    _ensure_eligible(row)
    project = github_sync._linked_project(db, project_id)  # noqa: SLF001
    store, _ = db_store.load(db, project_id)
    sprint = active_sprint(store)
    _ensure_free(store, row.branch)
    try:
        facts = branch_check._gather(db, project, row) or facts_from_row(row)  # noqa: SLF001
    except Exception:  # noqa: BLE001 - GitHub 暫時讀不到：用已經記錄的資料，仍然可以建立
        log.exception("依 branch 建立任務：讀取 GitHub 失敗 %s", row.branch)
        facts = facts_from_row(row)
    author = branch_check.find_author(store, facts.author_login or row.author_login)
    assignee = pick_assignee(store, me, author)
    tasks = task_overlap.sprint_tasks(store, sprint.id)
    user = render_user(store, facts, tasks)
    db.commit()
    # 2. 呼叫 AI（沒有鎖、沒有連線）；失敗或這位成員用太多次時用 PR 標題或 commit 與預設條件
    result: LlmBranchTask | None = None
    limited = not ai_limits.allow_ai(me.id)
    if not limited:
        try:
            result = (llm or get_llm()).generate_json(
                system=load_prompt("branch_task_draft"), user=user, schema=LlmBranchTask
            )
        except Exception:  # noqa: BLE001 - 草稿失敗不能擋住建立：改用 fallback
            log.exception("依 branch 建立任務：AI 草稿失敗 %s", row.branch)
    draft = make_draft(facts, assignee.domain, tasks, result, limited=limited)
    # 3. 寫回：重新載入（這時才上鎖），狀態可能已經改變
    store, snap = db_store.load(db, project_id, lock=True)
    row = db.get(CheckRow, check_id)
    if row is None:
        raise ApiError("找不到這個 branch 的檢查紀錄", status=404, code="NOT_FOUND")
    db.refresh(row)
    _ensure_eligible(row)
    sprint = active_sprint(store)
    _ensure_free(store, row.branch)
    store.find_member(assignee.id)
    task_guard.ensure_not_duplicate(
        sprint.id, assignee.id, draft.title, task_guard.recent_from_db(db, project_id, store)
    )
    # AI 建議的前置任務：寫回時再檢查一次（這段時間任務的狀態可能變了）；只存進這張新任務
    prerequisites = [
        p
        for p in draft.prerequisites
        if p.task_id in store.tasks
        and store.tasks[p.task_id].state not in task_edit_flow.UNFINISHED_ONLY
        and store.tasks[p.task_id].sprint_id <= sprint.id
    ]
    task = task_edit_flow.build_manual_task(
        store,
        sprint,
        title=draft.title,
        domain=assignee.domain,
        story_points=DEFAULT_POINTS,
        assignee_id=assignee.id,
        criteria=draft.criteria,
        description=draft.description,
        branch=row.branch,
        epic="延伸任務",
        story="由 branch 建立",
        story_points_reason="依 branch 建立時預設",
        state="TODO",
        depends_on=[TaskDependency(id=p.task_id, reason=task_edit_flow.AI_DEPENDENCY_REASON) for p in prerequisites],
    )
    _notify(store, task, assignee, me, draft, row.branch)
    db_store.save(db, store, snap)
    matched = db.scalar(select(TaskRow.id).where(TaskRow.project_id == project_id, TaskRow.code == task.id))
    row.status = "task_created"
    row.ai_verdict = "task_draft"
    row.matched_task_id = matched
    row.added_criteria = list(draft.criteria)
    row.conflict_task_ids = [f.task_id for f in draft.overlaps]
    row.author_member_id = uuid.UUID(assignee.id) if _is_uuid(assignee.id) else None
    row.reason = _reason(task, draft, prerequisites)
    row.checked_at = branch_check._now()  # noqa: SLF001
    db.commit()
    db.expire_all()
    return CreateTaskFromBranchResult(
        task=task,
        check=branch_check.get_check(db, project_id, check_id),
        overlaps=draft.overlaps,
        used_fallback=draft.used_fallback,
        suggested_prerequisites=prerequisites,
    )


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _reason(task: Task, draft: Draft, prerequisites: list[SuggestedPrerequisite]) -> str:
    text = f"已依這個 branch 建立任務 {task.id}「{task.title}」。"
    if draft.limited:
        text += (
            f"{ai_limits.LIMIT_TEXT}所以沒有請 AI 草擬，"
            "標題與驗收條件是依 PR 標題、commit 與預設條件產生的，請到任務修改。"
        )
    elif draft.used_fallback:
        text += "AI 沒有產生草稿，標題與驗收條件是依 PR 標題、commit 與預設條件產生的，請到任務修改。"
    if prerequisites:
        text += "可能要等 " + "、".join(p.task_id for p in prerequisites) + " 先完成，已加為前置任務。"
    if draft.overlaps:
        text += "可能和 " + "、".join(f.task_id for f in draft.overlaps) + " 重複或衝突，已通知負責人。"
    return text[: branch_check.MAX_REASON]


def _notify(store: MemoryStore, task: Task, assignee: Member, me: Member, draft: Draft, branch: str) -> None:
    """通知：負責人（不是自己建立時）、以及可能重複或衝突的任務的負責人。只通知，不修改那些任務"""
    if assignee.id != me.id:
        store.notify(
            assignee.id,
            "info",
            task.id,
            me.id,
            f"{me.name} 依 branch「{branch}」建立了任務 {task.id}「{task.title}」給你",
        )
    relation = {"duplicate": "重複", "overlap": "部分重疊", "conflict": "衝突"}
    notified: set[tuple[str, str]] = set()
    for f in draft.overlaps:
        if f.assignee_id in (assignee.id, "") or (f.assignee_id, f.task_id) in notified:
            continue
        notified.add((f.assignee_id, f.task_id))
        store.notify(
            f.assignee_id,
            "info",
            f.task_id,
            assignee.id,
            f"{assignee.name} 依 branch「{branch}」建立的新任務 {task.id}「{task.title}」"
            f"和你的 {f.task_id} {relation[f.relation]}：{f.reason}",
        )
