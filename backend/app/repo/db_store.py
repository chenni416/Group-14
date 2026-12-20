"""請求範圍的資料庫 store：把一個專案的資料載入成 `MemoryStore`，請求結束時把有變動的部分寫回資料表。

為什麼這樣做：任務、規劃、派工、審查的規則（task_flow、planning_flow、task_edit_flow…）已經寫好並有測試，
它們操作的是 `MemoryStore`。這裡不重寫規則，只在「請求開始」與「請求結束」兩個點接上資料庫：

    請求開始  load()  → 查出這個專案的成員、Sprint、任務、延續事項、執行計畫、通知，組成 MemoryStore
    處理請求  既有的流程照舊修改 MemoryStore
    請求結束  save()  → 和載入時的快照比較，只把新增、修改、刪除的資料列寫回

`app/api/deps.py` 的 `ProjectStore` 負責呼叫它們；沒有發生錯誤才會寫回（錯誤時整個請求 rollback）。

注意事項：
- 每個專案各自一份，不同專案的資料互不影響（記憶體版是全域一份）
- 會修改資料的請求（非 GET）載入時鎖住專案列（SELECT … FOR UPDATE），同一專案的修改依序進行，避免互相覆蓋；
  代價是 AI 呼叫期間同專案的其他修改要等待
- API 的 id 與資料庫 id 的對應：Task.id = tasks.code、Sprint.id = sprints.number、成員 id = members.id（uuid 字串）
- Task.pr 只有讀取（取自 github_pull_requests，由 services/github_sync.py 寫入），這裡不會寫回
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ai.context import DocSnippet
from app.core.errors import ApiError
from app.models import AcceptanceRecord as RecordRow
from app.models import BacklogItem as BacklogRow
from app.models import Document as DocumentRow
from app.models import ExecutionPlan as PlanRow
from app.models import GithubPullRequest as PullRequestRow
from app.models import Notification as NotificationRow
from app.models import Project as ProjectRow
from app.models import PromptThread as ThreadRow
from app.models import Sprint as SprintRow
from app.models import Task as TaskRow
from app.models import TaskAcceptanceItem as AcceptanceItemRow
from app.models import TaskChatMessage as ChatRow
from app.models import TaskCriteriaChange as CriteriaChangeRow
from app.models import TaskDependency as DependencyRow
from app.repo.memory import MemoryStore, PromptThread, PromptVersion
from app.schemas.acceptance import AcceptanceItem, AcceptanceItemState, AcceptanceRecord, Delivery
from app.schemas.collab import ChatMessage, ExecutionPlan, Notification
from app.schemas.criteria import CriteriaChange
from app.schemas.project import ReviewPolicy
from app.schemas.sprint import BacklogItem, ClarifyQuestion, Sprint, SprintSummary
from app.schemas.task import (
    Negotiation,
    PlanConfirm,
    PullRequest,
    ReturnSnapshot,
    Task,
    TaskDependency,
)


def _uuid(value: str | None) -> uuid.UUID | None:
    """API 的 id 是字串；不是 uuid 的（空字串、示範資料的 m1…）一律視為沒有"""
    try:
        return uuid.UUID(value) if value else None
    except ValueError:
        return None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") if value else None


def _datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _json(model: BaseModel | None) -> dict[str, Any] | None:
    return model.model_dump(mode="json", by_alias=True) if model is not None else None


@dataclass
class Snapshot:
    """載入當下每筆資料的內容，結束時用來判斷哪些有變動"""

    project_id: uuid.UUID
    sprints: dict[int, dict[str, Any]] = field(default_factory=dict)
    tasks: dict[str, dict[str, Any]] = field(default_factory=dict)
    backlog: dict[str, dict[str, Any]] = field(default_factory=dict)
    plans: dict[str, dict[str, Any]] = field(default_factory=dict)
    threads: dict[str, tuple[list[list[str]], int]] = field(default_factory=dict)
    chat: dict[str, set[str]] = field(default_factory=dict)
    notifications: dict[str, dict[str, Any]] = field(default_factory=dict)
    records: set[str] = field(default_factory=set)
    criteria_changes: dict[str, dict[str, Any]] = field(default_factory=dict)
    # 載入時查到的資料列：寫回時直接沿用，不用再查一次（連 Supabase 每次查詢約 72 ms）
    sprint_rows: dict[int, SprintRow] = field(default_factory=dict)
    task_rows: dict[str, TaskRow] = field(default_factory=dict)


def _dump(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")


# ---------- 資料列 → API 物件 ----------


def _pull_request(row: PullRequestRow | None) -> PullRequest | None:
    if row is None:
        return None
    return PullRequest(
        number=row.number,
        status=row.state,  # type: ignore[arg-type]
        url=row.url,
        tests={"passed": "passed", "failed": "failed"}.get(row.checks_state, "none"),  # type: ignore[arg-type]
        changed_files=list(row.changed_file_paths) or None,
        summary=row.body or None,
        title=row.title,
        draft=row.draft,
        head_branch=row.head_branch,
        head_sha=row.head_sha,
        review_state=row.review_state,  # type: ignore[arg-type]
        additions=row.additions,
        deletions=row.deletions,
        synced_at=_iso(row.synced_at),
    )


def _task_schema(
    row: TaskRow,
    sprint_number: dict[uuid.UUID, int],
    code_of: dict[uuid.UUID, str],
    deps: dict[uuid.UUID, list[TaskDependency]],
    pr: PullRequestRow | None,
) -> Task:
    def member(value: uuid.UUID | None) -> str | None:
        return str(value) if value else None

    return Task(
        id=row.code,
        sprint_id=sprint_number[row.sprint_id],
        title=row.title,
        description=row.description,
        domain=row.domain,  # type: ignore[arg-type]
        tags=list(row.tags),
        story_points=row.story_points,
        story_points_reason=row.story_points_reason,
        acceptance_criteria=list(row.acceptance_criteria),
        epic=row.epic,
        story=row.story,
        origin=row.origin,  # type: ignore[arg-type]
        edited=row.edited,
        state=row.state,  # type: ignore[arg-type]
        assignee_id=member(row.assignee_member_id) or "",
        suggested_assignee_id=member(row.suggested_assignee_member_id),
        suggest_reason=row.suggest_reason,
        policy=ReviewPolicy.model_validate(row.policy),
        policy_reason=row.policy_reason,
        reviewer_id=member(row.reviewer_member_id),
        approvals=[str(a) for a in row.approvals],
        claimed_at=_iso(row.claimed_at),
        review_started_at=_iso(row.review_started_at),
        pr=_pull_request(pr),
        branch=row.branch,
        negotiation=Negotiation.model_validate(row.negotiation) if row.negotiation else None,
        source=row.source,
        carry_tag=row.carry_tag,  # type: ignore[arg-type]
        multi_sprint=row.multi_sprint,
        clarified=row.clarified,
        carry=row.carry,
        carry_remove=row.carry_remove,
        carry_assignee_id=member(row.carry_assignee_member_id),
        carry_points=row.carry_points,
        carry_status=row.carry_status,  # type: ignore[arg-type]
        depends_on=deps.get(row.id, []),
        return_snapshot=ReturnSnapshot.model_validate(row.return_snapshot) if row.return_snapshot else None,
        prev_state=row.prev_state,  # type: ignore[arg-type]
        scope=row.scope,
        out_of_scope=row.out_of_scope,
        responsibility=row.responsibility,
        deliverables=list(row.deliverables),
        plan_confirms=[PlanConfirm.model_validate(c) for c in row.plan_confirms or []],
        delivery=Delivery.model_validate(row.delivery) if row.delivery else None,
        completion_source=row.completion_source,  # type: ignore[arg-type]
    )


def _acceptance_items(rows: list[AcceptanceItemRow]) -> list[AcceptanceItemState]:
    """資料列依位置排成清單；中間沒有資料列的位置（還沒勾、還沒檢查）補預設值"""
    by_position = {r.position: r for r in rows}
    out: list[AcceptanceItemState] = []
    for position in range(max(by_position, default=-1) + 1):
        r = by_position.get(position)
        out.append(
            AcceptanceItemState()
            if r is None
            else AcceptanceItemState(
                checked=r.checked,
                by_id=str(r.checked_by_member_id) if r.checked_by_member_id else None,
                at=_iso(r.checked_at),
                ai=r.ai_verdict,  # type: ignore[arg-type]
                ai_reason=r.ai_reason,
                ai_at=_iso(r.ai_checked_at),
                ai_commit=r.ai_commit_sha,
                ai_ref=r.ai_ref,
                ai_prev=r.ai_prev_verdict,  # type: ignore[arg-type]
                ai_added=r.ai_added,
            )
        )
    return out


def _apply_task(row: TaskRow, t: Task) -> None:
    """把 API 物件的內容寫進資料列（code、project_id、sprint_id 由呼叫端處理）"""
    row.title = t.title
    row.description = t.description
    row.domain = t.domain
    row.tags = list(t.tags)
    row.story_points = t.story_points
    row.story_points_reason = t.story_points_reason
    row.acceptance_criteria = list(t.acceptance_criteria)
    row.epic = t.epic
    row.story = t.story
    row.origin = t.origin
    row.edited = t.edited
    if t.state == "DONE" and row.state != "DONE":  # 變成完成的這一刻：記錄完成時間（燃盡圖用）
        row.completed_at = datetime.now(UTC)
        row.completion_source = "review"
    elif t.state == "DONE" and t.completion_source:  # GitHub 同步會直接寫入 github_merge（舊資料可能是 review）
        row.completion_source = t.completion_source
    row.state = t.state
    row.assignee_member_id = _uuid(t.assignee_id)
    row.suggested_assignee_member_id = _uuid(t.suggested_assignee_id)
    row.suggest_reason = t.suggest_reason
    row.policy = _json(t.policy)
    row.policy_reason = t.policy_reason
    row.reviewer_member_id = _uuid(t.reviewer_id)
    row.approvals = [u for u in (_uuid(a) for a in t.approvals) if u]
    row.claimed_at = _datetime(t.claimed_at)
    row.review_started_at = _datetime(t.review_started_at)
    row.branch = t.branch
    row.negotiation = _json(t.negotiation)
    row.source = t.source
    row.carry_tag = t.carry_tag
    row.multi_sprint = t.multi_sprint
    row.clarified = t.clarified
    row.carry = t.carry
    row.carry_remove = t.carry_remove
    row.carry_assignee_member_id = _uuid(t.carry_assignee_id)
    row.carry_points = t.carry_points
    row.carry_status = t.carry_status
    row.return_snapshot = _json(t.return_snapshot)
    row.prev_state = t.prev_state
    row.scope = t.scope
    row.out_of_scope = t.out_of_scope
    row.responsibility = t.responsibility
    row.deliverables = list(t.deliverables)
    row.plan_confirms = [_json(c) for c in t.plan_confirms]
    row.delivery = _json(t.delivery)
    row.updated_at = datetime.now(UTC)


def _sprint_schema(row: SprintRow) -> Sprint:
    """不含會議文件（Sprint.docs）：規劃流程不讀取它，Sprint API 由 services/sprints.py 處理"""
    from app.services.sprint_flow import month_day

    return Sprint(
        id=row.number,
        name=row.name,
        start=month_day(row.start_date.isoformat()),
        end=month_day(row.end_date.isoformat()),
        start_date=row.start_date.isoformat(),
        end_date=row.end_date.isoformat(),
        goal=row.goal,
        status=row.status,  # type: ignore[arg-type]
        capacity={k: int(v) for k, v in (row.capacity or {}).items()},
        minutes=row.minutes,
        docs=[],
        questions=[ClarifyQuestion(**q) for q in row.clarify_questions] if row.clarify_questions is not None else None,
        step=row.planning_step,  # type: ignore[arg-type]
        summary=SprintSummary(**row.summary) if row.summary else None,
    )


# ---------- 用到才讀 ----------


@dataclass
class _LoadContext:
    """「用到才讀」的資料要用的連線與對照表（載入 Sprint 與任務時建立）"""

    db: Session
    snap: Snapshot
    project_id: uuid.UUID
    code_of: dict[uuid.UUID, str]
    number_of: dict[uuid.UUID, int]
    name_of: dict[uuid.UUID, str]


def _load_backlog(ctx: _LoadContext) -> list[BacklogItem]:
    out: list[BacklogItem] = []
    for b in ctx.db.scalars(
        select(BacklogRow)
        .where(BacklogRow.project_id == ctx.project_id)
        .order_by(BacklogRow.created_at, BacklogRow.text, BacklogRow.id)
    ):
        item = BacklogItem(
            id=str(b.id),
            text=b.text,
            from_sprint=ctx.name_of.get(b.from_sprint_id, "") if b.from_sprint_id else "",
            kind=b.kind,  # type: ignore[arg-type]
            task_id=ctx.code_of.get(b.task_id) if b.task_id else None,
            used_in_sprint_id=ctx.number_of.get(b.used_in_sprint_id) if b.used_in_sprint_id else None,
            decision=b.decision,  # type: ignore[arg-type]
        )
        out.append(item)
        ctx.snap.backlog[item.id] = _dump(item)
    return out


def _load_plans(ctx: _LoadContext) -> dict[str, ExecutionPlan]:
    out: dict[str, ExecutionPlan] = {}
    for p in ctx.db.scalars(select(PlanRow).where(PlanRow.task_id.in_(ctx.code_of))):
        plan = ExecutionPlan(
            task_id=ctx.code_of[p.task_id],
            checklist=p.checklist,  # type: ignore[arg-type]
            checkpoints=p.checkpoints,  # type: ignore[arg-type]
            dep_checks=p.dep_checks,  # type: ignore[arg-type]
            origin=p.origin,  # type: ignore[arg-type]
            edited=p.edited,
            confirmed_at=_iso(p.confirmed_at),
        )
        out[plan.task_id] = plan
        ctx.snap.plans[plan.task_id] = _dump(plan)
    return out


def _load_threads(ctx: _LoadContext) -> dict[str, PromptThread]:
    """Prompt 版本與對話紀錄（一起載入：對話掛在 thread 底下）"""
    code_of, snap = ctx.code_of, ctx.snap
    out: dict[str, PromptThread] = {}
    chat_rows = ctx.db.scalars(select(ChatRow).where(ChatRow.task_id.in_(code_of)).order_by(ChatRow.created_at)).all()
    for t in ctx.db.scalars(select(ThreadRow).where(ThreadRow.task_id.in_(code_of))):
        code = code_of[t.task_id]
        versions = [PromptVersion.from_json(c) for c in t.clarifications]
        out[code] = PromptThread(clarifications=versions, cursor=t.cursor)
        snap.threads[code] = ([v.to_json() for v in versions], t.cursor)
    for m in chat_rows:
        code = code_of[m.task_id]
        thread = out.setdefault(code, PromptThread())
        thread.chat.append(
            ChatMessage(
                id=str(m.id),
                role=m.role,  # type: ignore[arg-type]
                text=m.text,
                sources=list(m.sources) if m.sources is not None else None,
                prompt_addition=m.prompt_addition,
                prompt_version=m.prompt_version,
            )
        )
        snap.chat.setdefault(code, set()).add(str(m.id))
    return out


def _load_notifications(ctx: _LoadContext) -> list[Notification]:
    code_of = ctx.code_of
    out: list[Notification] = []
    for n in ctx.db.scalars(
        select(NotificationRow).where(NotificationRow.task_id.in_(code_of)).order_by(NotificationRow.created_at.desc())
    ):
        note = Notification(
            id=str(n.id),
            to_id=str(n.recipient_member_id),
            from_id=str(n.sender_member_id) if n.sender_member_id else "",
            type=n.type,  # type: ignore[arg-type]
            task_id=code_of[n.task_id] if n.task_id else "",
            ref_id=str(n.ref_id) if n.ref_id else None,
            text=n.text,
            created_at=_iso(n.created_at) or "",
            status=n.status,  # type: ignore[arg-type]
        )
        out.append(note)
        ctx.snap.notifications[note.id] = _dump(note)
    return out


def _load_records(ctx: _LoadContext) -> list[AcceptanceRecord]:
    code_of = ctx.code_of
    out: list[AcceptanceRecord] = []
    for rec in ctx.db.scalars(
        select(RecordRow).where(RecordRow.task_id.in_(code_of)).order_by(RecordRow.created_at, RecordRow.id)
    ):
        out.append(
            AcceptanceRecord(
                id=str(rec.id),
                task_id=code_of[rec.task_id],
                items=[AcceptanceItem(**item) for item in rec.items],
                decision=rec.decision,  # type: ignore[arg-type]
                reason=rec.reason,
                reviewer_id=str(rec.reviewer_member_id) if rec.reviewer_member_id else "",
                at=_iso(rec.created_at) or "",
            )
        )
        ctx.snap.records.add(str(rec.id))
    return out


def _load_criteria_changes(ctx: _LoadContext) -> list[CriteriaChange]:
    out: list[CriteriaChange] = []
    for ch in ctx.db.scalars(
        select(CriteriaChangeRow)
        .where(CriteriaChangeRow.task_id.in_(ctx.code_of))
        .order_by(CriteriaChangeRow.created_at, CriteriaChangeRow.id)
    ):
        change = _criteria_change(ch, ctx.code_of)
        out.append(change)
        ctx.snap.criteria_changes[change.id] = _dump(change)
    return out


def _load_docs(ctx: _LoadContext) -> list[DocSnippet]:
    """AI 讀的專案文件全文（只讀不寫）"""
    return [
        DocSnippet(name=name, text=text)
        for name, text in ctx.db.execute(
            select(DocumentRow.name, DocumentRow.extracted_text)
            .where(DocumentRow.project_id == ctx.project_id, DocumentRow.extracted_text.is_not(None))
            .order_by(DocumentRow.created_at)
        )
        if text
    ]


_LAZY_LOADERS: dict[str, Callable[[_LoadContext], Any]] = {
    "backlog": _load_backlog,
    "plans": _load_plans,
    "threads": _load_threads,
    "notifications": _load_notifications,
    "records": _load_records,
    "criteria_changes": _load_criteria_changes,
    "docs": _load_docs,
}


class LazyStore(MemoryStore):
    """MemoryStore 的資料庫版：不是每個請求都會用到的資料（延續事項、執行計畫、Prompt 與對話、通知、
    驗收紀錄、驗收條件修改紀錄、文件全文）第一次被讀取時才查資料庫。

    連 Supabase 時每次查詢約 72 ms：沒用到的就不查，寫回時也跳過（沒讀進來就不可能被改過）。
    寫法照舊：store.notifications.append(...)、store.plans[code] = ... 都會先自動載入再修改。
    """

    def __init__(self) -> None:
        object.__setattr__(self, "_ctx", None)
        super().__init__()

    def start_lazy(self, ctx: _LoadContext) -> None:
        """之後這些欄位改成用到才讀"""
        for name in _LAZY_LOADERS:
            del self.__dict__[name]
        object.__setattr__(self, "_ctx", ctx)

    def is_loaded(self, name: str) -> bool:
        return name in self.__dict__

    def __getattr__(self, name: str) -> Any:
        # 一般找得到的屬性不會進來；只有「用到才讀」且還沒載入的欄位會走到這裡
        loader = _LAZY_LOADERS.get(name)
        ctx = self.__dict__.get("_ctx")
        if loader is None or ctx is None:
            raise AttributeError(name)
        value = loader(ctx)
        object.__setattr__(self, name, value)
        return value

    def __setattr__(self, name: str, value: Any) -> None:
        # 整個換掉之前先載入一次：快照才有原本的資料，寫回時才知道哪些被刪除
        if name in _LAZY_LOADERS and self.__dict__.get("_ctx") is not None and name not in self.__dict__:
            getattr(self, name)
        object.__setattr__(self, name, value)


def _loaded(store: MemoryStore, name: str) -> bool:
    """這份資料這次請求有沒有讀進來（沒讀進來就不用寫回）"""
    return not isinstance(store, LazyStore) or store.is_loaded(name)


# ---------- 載入 ----------


def load(db: Session, project_id: uuid.UUID, *, lock: bool = False) -> tuple[MemoryStore, Snapshot]:
    from app.services import projects

    query = select(ProjectRow).where(ProjectRow.id == project_id)
    project_row = db.scalars(query.with_for_update() if lock else query).one_or_none()
    if project_row is None:
        raise ApiError("找不到專案", status=404, code="NOT_FOUND")

    store = LazyStore()
    snap = Snapshot(project_id=project_id)
    store.project_goal = project_row.goal
    store.members = projects.list_project_members(db, project_id)
    store.project = projects.to_schema(project_row)
    store.org = projects.organization_of(db, project_row)

    sprint_rows = db.scalars(select(SprintRow).where(SprintRow.project_id == project_id)).all()
    number_of = {r.id: r.number for r in sprint_rows}
    snap.sprint_rows = {r.number: r for r in sprint_rows}
    for r in sprint_rows:
        sprint = _sprint_schema(r)
        store.sprints[r.number] = sprint
        snap.sprints[r.number] = _dump(sprint)
    store.active_sprint_id, store.planning_sprint_id = projects.current_sprint_numbers(
        [(r.number, r.status) for r in sprint_rows]
    )

    task_rows = db.scalars(select(TaskRow).where(TaskRow.project_id == project_id).order_by(TaskRow.code)).all()
    code_of = {r.id: r.code for r in task_rows}
    snap.task_rows = {r.code: r for r in task_rows}
    deps: dict[uuid.UUID, list[TaskDependency]] = {}
    for d in db.scalars(select(DependencyRow).where(DependencyRow.task_id.in_(code_of))):
        if d.depends_on_task_id in code_of:
            deps.setdefault(d.task_id, []).append(TaskDependency(id=code_of[d.depends_on_task_id], reason=d.reason))
    # 一個任務有多個 PR 時：沒有關閉的優先，其次是最新開的
    latest_pr: dict[uuid.UUID, PullRequestRow] = {}
    for pr in sorted(
        db.scalars(
            select(PullRequestRow).where(PullRequestRow.project_id == project_id, PullRequestRow.task_id.is_not(None))
        ),
        key=lambda r: (r.state != "closed", r.opened_at),
    ):
        latest_pr[pr.task_id] = pr  # type: ignore[index]
    items_of: dict[uuid.UUID, list[AcceptanceItemRow]] = {}
    for item in db.scalars(select(AcceptanceItemRow).where(AcceptanceItemRow.task_id.in_(code_of))):
        items_of.setdefault(item.task_id, []).append(item)
    for r in task_rows:
        task = _task_schema(r, number_of, code_of, deps, latest_pr.get(r.id))
        task.acceptance_items = _acceptance_items(items_of.get(r.id, []))
        store.tasks[r.code] = task
        snap.tasks[r.code] = _dump(task)

    # 其他資料用到才讀（見 LazyStore）
    store.start_lazy(
        _LoadContext(
            db=db,
            snap=snap,
            project_id=project_id,
            code_of=code_of,
            number_of=number_of,
            name_of={r.id: r.name for r in sprint_rows},
        )
    )
    return store, snap


# ---------- 寫回 ----------


def save(db: Session, store: MemoryStore, snap: Snapshot) -> None:
    """把和載入時不同的資料寫回資料庫（呼叫者負責 commit）"""
    project_id = snap.project_id
    sprint_rows = snap.sprint_rows
    needed = set(store.sprints) | {t.sprint_id for t in store.tasks.values()}
    if not needed <= sprint_rows.keys():
        # 有載入時沒有的 Sprint（例如這次請求新增的）：重新查一次
        sprint_rows = {r.number: r for r in db.scalars(select(SprintRow).where(SprintRow.project_id == project_id))}
    sprint_uuid = {number: r.id for number, r in sprint_rows.items()}

    _save_sprints(db, store, snap, sprint_rows)
    task_uuid = _save_tasks(db, store, snap, sprint_uuid)
    _save_acceptance_items(db, store, snap, task_uuid)
    # 用到才讀的資料：這次請求沒讀進來就不可能被改過，直接跳過
    if _loaded(store, "backlog"):
        _save_backlog(db, store, snap, sprint_rows, task_uuid)
    if _loaded(store, "plans"):
        _save_plans(db, store, snap, task_uuid)
    if _loaded(store, "threads"):
        _save_threads(db, store, snap, task_uuid)
    if _loaded(store, "notifications"):
        _save_notifications(db, store, snap, task_uuid)
    if _loaded(store, "records"):
        _save_records(db, store, snap, task_uuid)
    if _loaded(store, "criteria_changes"):
        _save_criteria_changes(db, store, snap, task_uuid)
    db.flush()


def _save_sprints(db: Session, store: MemoryStore, snap: Snapshot, rows: dict[int, SprintRow]) -> None:
    changed = [
        (rows[number], sprint)
        for number, sprint in store.sprints.items()
        if number in rows and _dump(sprint) != snap.sprints.get(number)
    ]
    # 每個專案最多一個進行中的 Sprint（部分唯一索引，不能延後檢查）：Sprint 2 啟動時要先把 Sprint 1 改成結束，
    # 才能把 Sprint 2 改成進行中；兩個放在同一批 UPDATE 時順序不固定，所以分兩批寫入
    for phase_active in (False, True):
        for row, sprint in changed:
            if (sprint.status == "active") == phase_active:
                _apply_sprint(row, sprint)
        db.flush()


def _apply_sprint(row: SprintRow, sprint: Sprint) -> None:
    row.name = sprint.name
    row.start_date = datetime.fromisoformat(sprint.start_date).date()
    row.end_date = datetime.fromisoformat(sprint.end_date).date()
    row.goal = sprint.goal
    row.status = sprint.status
    row.capacity = dict(sprint.capacity)
    row.minutes = sprint.minutes
    row.clarify_questions = [q.model_dump() for q in sprint.questions] if sprint.questions is not None else None
    row.planning_step = sprint.step
    row.summary = sprint.summary.model_dump() if sprint.summary else None
    row.updated_at = datetime.now(UTC)


def _save_tasks(
    db: Session, store: MemoryStore, snap: Snapshot, sprint_uuid: dict[int, uuid.UUID]
) -> dict[str, uuid.UUID]:
    """回傳 任務編號 → 資料列 id（含新增的），給延續事項、執行計畫、通知對應用"""
    project_id = snap.project_id
    rows = snap.task_rows
    if not store.tasks.keys() <= rows.keys():
        # 這次請求新增了任務：重新查一次，確保不會和資料庫裡已有的編號重複
        rows = {r.code: r for r in db.scalars(select(TaskRow).where(TaskRow.project_id == project_id))}
    task_uuid = {code: r.id for code, r in rows.items()}

    removed = [code for code in snap.tasks if code not in store.tasks]
    if removed:
        db.execute(delete(TaskRow).where(TaskRow.project_id == project_id, TaskRow.code.in_(removed)))
        for code in removed:
            task_uuid.pop(code, None)

    changed: list[tuple[str, Task]] = []
    for code, task in store.tasks.items():
        if _dump(task) == snap.tasks.get(code):
            continue
        sprint_id = sprint_uuid.get(task.sprint_id)
        if sprint_id is None:
            raise ApiError(f"任務 {code} 指向不存在的 Sprint {task.sprint_id}", status=500, code="INTERNAL_ERROR")
        row = rows.get(code)
        if row is None:
            row = TaskRow(id=uuid.uuid4(), project_id=project_id, code=code, sprint_id=sprint_id)
            db.add(row)
            task_uuid[code] = row.id
        row.sprint_id = sprint_id
        _apply_task(row, task)
        changed.append((code, task))
    if changed:
        db.flush()  # 先有資料列，相依才能指過去（也包含這次新增的任務）
        ids = [task_uuid[code] for code, _ in changed]
        db.execute(delete(DependencyRow).where(DependencyRow.task_id.in_(ids)))
        for code, task in changed:
            seen: set[str] = set()
            for dep in task.depends_on:
                target = task_uuid.get(dep.id)
                if target is None or dep.id == code or dep.id in seen:
                    continue  # 前置任務不存在（例如被刪除）或重複時略過
                seen.add(dep.id)
                db.add(DependencyRow(task_id=task_uuid[code], depends_on_task_id=target, reason=dep.reason))
    return task_uuid


def _save_acceptance_items(db: Session, store: MemoryStore, snap: Snapshot, task_uuid: dict[str, uuid.UUID]) -> None:
    """每條驗收條件的勾選與 AI 判斷：有變動的任務整批重寫（一個任務最多幾十列）"""
    now = datetime.now(UTC)
    for code, task in store.tasks.items():
        task_id = task_uuid.get(code)
        current = [i.model_dump(mode="json") for i in task.acceptance_items]
        if task_id is None or current == snap.tasks.get(code, {}).get("acceptance_items", []):
            continue
        db.execute(delete(AcceptanceItemRow).where(AcceptanceItemRow.task_id == task_id))
        for position, item in enumerate(task.acceptance_items[: len(task.acceptance_criteria)]):
            if not item.checked and item.ai is None and not item.ai_added:
                continue  # 還沒勾也還沒檢查：不用存，讀取時補預設值
            db.add(
                AcceptanceItemRow(
                    task_id=task_id,
                    position=position,
                    checked=item.checked,
                    checked_by_member_id=_uuid(item.by_id),
                    checked_at=_datetime(item.at),
                    ai_verdict=item.ai,
                    ai_reason=item.ai_reason,
                    ai_checked_at=_datetime(item.ai_at),
                    ai_commit_sha=item.ai_commit,
                    ai_ref=item.ai_ref,
                    ai_prev_verdict=item.ai_prev,
                    ai_added=item.ai_added,
                    updated_at=now,
                )
            )
    db.flush()


def _save_backlog(
    db: Session,
    store: MemoryStore,
    snap: Snapshot,
    sprint_rows: dict[int, SprintRow],
    task_uuid: dict[str, uuid.UUID],
) -> None:
    project_id = snap.project_id
    by_name = {}
    for r in sprint_rows.values():
        by_name.setdefault(r.name, r.id)
    current = {b.id for b in store.backlog}
    gone = [uuid.UUID(i) for i in snap.backlog if i not in current]
    if gone:
        db.execute(delete(BacklogRow).where(BacklogRow.id.in_(gone)))
    now = datetime.now(UTC)
    for index, item in enumerate(store.backlog):
        before = snap.backlog.get(item.id)
        if before is not None and _dump(item) == before:
            continue
        used = sprint_rows.get(item.used_in_sprint_id) if item.used_in_sprint_id is not None else None
        row = db.get(BacklogRow, uuid.UUID(item.id)) if before is not None else None
        if row is None:  # 新的延續事項（流程用 b-xxxx 之類的暫時 id）
            row = BacklogRow(
                id=uuid.uuid4(),
                project_id=project_id,
                text=item.text,
                kind=item.kind,
                created_at=now + timedelta(microseconds=index),  # 同一個請求新增的，維持新增的先後順序
            )
            db.add(row)
        row.text = item.text
        row.kind = item.kind
        row.from_sprint_id = by_name.get(item.from_sprint)
        row.task_id = task_uuid.get(item.task_id) if item.task_id else None
        row.used_in_sprint_id = used.id if used else None
        row.decision = item.decision
        row.updated_at = now


def _save_plans(db: Session, store: MemoryStore, snap: Snapshot, task_uuid: dict[str, uuid.UUID]) -> None:
    gone = [task_uuid[c] for c in snap.plans if c not in store.plans and c in task_uuid]
    if gone:
        db.execute(delete(PlanRow).where(PlanRow.task_id.in_(gone)))
    for code, plan in store.plans.items():
        if _dump(plan) == snap.plans.get(code) or code not in task_uuid:
            continue
        row = db.get(PlanRow, task_uuid[code]) or PlanRow(task_id=task_uuid[code])
        db.add(row)
        row.checklist = [c.model_dump(mode="json", by_alias=True) for c in plan.checklist]
        row.checkpoints = [c.model_dump(mode="json", by_alias=True) for c in plan.checkpoints]
        row.dep_checks = [c.model_dump(mode="json", by_alias=True) for c in plan.dep_checks]
        row.origin = plan.origin
        row.edited = plan.edited
        row.confirmed_at = _datetime(plan.confirmed_at)
        row.updated_at = datetime.now(UTC)


def _save_threads(db: Session, store: MemoryStore, snap: Snapshot, task_uuid: dict[str, uuid.UUID]) -> None:
    now = datetime.now(UTC)
    for code, thread in store.threads.items():
        task_id = task_uuid.get(code)
        if task_id is None:
            continue
        state = ([v.to_json() for v in thread.clarifications], thread.cursor)
        if state != snap.threads.get(code) and (code in snap.threads or state != ([[]], 0)):
            row = db.get(ThreadRow, task_id) or ThreadRow(task_id=task_id)
            db.add(row)
            row.clarifications = state[0]
            row.cursor = state[1]
            row.updated_at = now
        known = snap.chat.get(code, set())
        for index, message in enumerate(m for m in thread.chat if m.id not in known):
            db.add(
                ChatRow(
                    id=uuid.uuid4(),
                    task_id=task_id,
                    role=message.role,
                    text=message.text,
                    sources=message.sources,
                    prompt_addition=message.prompt_addition,
                    prompt_version=message.prompt_version,
                    created_at=now + timedelta(microseconds=index),
                )
            )


def _save_notifications(db: Session, store: MemoryStore, snap: Snapshot, task_uuid: dict[str, uuid.UUID]) -> None:
    now = datetime.now(UTC)
    fresh = [n for n in store.notifications if n.id not in snap.notifications]
    # store.notify 把新通知插在最前面，所以反過來寫入，讓較舊的先寫（created_at 較早）
    for index, n in enumerate(reversed(fresh)):
        recipient = _uuid(n.to_id)
        if recipient is None:
            continue
        db.add(
            NotificationRow(
                id=uuid.uuid4(),
                recipient_member_id=recipient,
                sender_member_id=_uuid(n.from_id),
                type=n.type,
                task_id=task_uuid.get(n.task_id) if n.task_id else None,
                ref_id=_uuid(n.ref_id),
                text=n.text,
                status=n.status,
                created_at=now + timedelta(microseconds=index),
            )
        )
    for n in store.notifications:
        before = snap.notifications.get(n.id)
        if before is not None and before["status"] != n.status:
            row = db.get(NotificationRow, uuid.UUID(n.id))
            if row is not None:
                row.status = n.status


def _criteria_change(row: CriteriaChangeRow, code_of: dict[uuid.UUID, str]) -> CriteriaChange:
    return CriteriaChange(
        id=str(row.id),
        task_id=code_of[row.task_id],
        kind=row.kind,  # type: ignore[arg-type]
        op=row.op,  # type: ignore[arg-type]
        position=row.position,
        old_text=row.old_text,
        new_text=row.new_text,
        reason=row.reason,
        status=row.status,  # type: ignore[arg-type]
        requested_by=str(row.requested_by_member_id) if row.requested_by_member_id else "",
        decided_by=str(row.decided_by_member_id) if row.decided_by_member_id else None,
        decided_note=row.decided_note,
        created_at=row.created_at.isoformat(),
        decided_at=row.decided_at.isoformat() if row.decided_at else None,
        revision=row.revision,
    )


def _save_criteria_changes(db: Session, store: MemoryStore, snap: Snapshot, task_uuid: dict[str, uuid.UUID]) -> None:
    """新的建議或修改寫入；等待中的建議被決定後，更新它的狀態與修改次數"""
    for change in store.criteria_changes:
        before = snap.criteria_changes.get(change.id)
        if before == _dump(change):
            continue
        task_id = task_uuid.get(change.task_id)
        if task_id is None:  # 任務已不存在
            continue
        row = db.get(CriteriaChangeRow, uuid.UUID(change.id)) if before is not None else None
        if row is None:
            row = CriteriaChangeRow(
                id=uuid.UUID(change.id),
                task_id=task_id,
                kind=change.kind,
                op=change.op,
                position=change.position,
                old_text=change.old_text,
                new_text=change.new_text,
                reason=change.reason,
                requested_by_member_id=_uuid(change.requested_by),
                created_at=_datetime(change.created_at) or datetime.now(UTC),
            )
            db.add(row)
        row.status = change.status
        row.decided_by_member_id = _uuid(change.decided_by)
        row.decided_note = change.decided_note
        row.decided_at = _datetime(change.decided_at)
        row.revision = change.revision


def _save_records(db: Session, store: MemoryStore, snap: Snapshot, task_uuid: dict[str, uuid.UUID]) -> None:
    """驗收紀錄只新增，不修改；每筆的時間用紀錄本身的時間，讓列出時的順序與發生的順序一致"""
    for rec in store.records:
        if rec.id in snap.records:
            continue
        task_id = task_uuid.get(rec.task_id)
        if task_id is None:  # 任務已不存在
            continue
        db.add(
            RecordRow(
                id=uuid.UUID(rec.id),
                task_id=task_id,
                items=[_dump(item) for item in rec.items],
                decision=rec.decision,
                reason=rec.reason,
                reviewer_member_id=_uuid(rec.reviewer_id),
                created_at=_datetime(rec.at) or datetime.now(UTC),
            )
        )
