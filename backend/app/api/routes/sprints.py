"""Sprint API，對應前端 contracts.ts 的 sprints。

資料來源：GitHub 登入的成員讀寫資料庫（app/services/sprints.py，依 X-Project-Id 區分專案）；
開發用的示範成員（X-Demo-User）沿用記憶體版（app/services/sprint_flow.py）。

前端 mock 實作（規則可直接當規格移植）：
- frontend/src/services/mock/tasks.ts
- frontend/src/mocks/handlers/sprint.ts

各端點是否已實作、資料來源（資料庫或記憶體）與是否需要登入，見 docs/api-status.md（由 scripts/route_status.py 產生）。
"""

import uuid

from fastapi import APIRouter, BackgroundTasks
from sqlalchemy.orm import Session

from app.ai.llm import Llm
from app.api.deps import Db, ProjectId, ProjectStore
from app.core.auth import CurrentMember, require_leader
from app.models import Project as ProjectRow
from app.repo import Store, db_store
from app.schemas.member import Member
from app.schemas.sprint import (
    AddSprintDocsBody,
    AnalyzeBody,
    AnalyzeResult,
    AnswerBody,
    BacklogDecisionBody,
    BacklogItem,
    BurndownPoint,
    CreateSprintInput,
    Dependency,
    EndSprintResult,
    NewSprintDefaults,
    Sprint,
    StartSprintResult,
    UpdateSprintInput,
)
from app.schemas.task import AddSprintTaskInput, Task, TaskOverlapCheck
from app.services import (
    ai_limits,
    github_webhook,
    new_task_branch,
    planning_flow,
    projects,
    sprint_flow,
    sprint_goal,
    sprints,
    task_edit_flow,
    task_guard,
    task_lifecycle,
    task_overlap,
)
from app.services import burndown as burndown_service

router = APIRouter(tags=["Sprint"])


def _scope(me: Member, db: Session, project_id: str | None) -> tuple[uuid.UUID, uuid.UUID] | None:
    """(成員 id, 目前專案 id)；示範成員回傳 None（走記憶體版）"""
    member_id = projects.parse_uuid(me.id)
    if member_id is None:
        return None
    return member_id, projects.require_current_project_id(db, member_id, project_id)


@router.get("/sprints", operation_id="sprints.list", summary="Sprint 列表", response_model=list[Sprint])
def list_sprints(me: CurrentMember, store: Store, db: Db, project_id: ProjectId = None) -> list[Sprint]:
    scope = _scope(me, db, project_id)
    if scope is None:
        return sprint_flow.list_sprints(store)
    return sprints.list_sprints(db, scope[1])


@router.get(
    "/sprints/defaults",
    operation_id="sprints.defaults",
    summary="建立 Sprint 的預設值（日期、Capacity、已帶入延續事項的會議紀錄）",
    response_model=NewSprintDefaults,
)
def defaults(me: CurrentMember, store: Store, db: Db, project_id: ProjectId = None) -> NewSprintDefaults:
    scope = _scope(me, db, project_id)
    if scope is None:
        return sprint_flow.defaults(store)
    return sprints.defaults(db, scope[1])


@router.post("/sprints", operation_id="sprints.create", summary="建立 Sprint", response_model=Sprint)
def create(body: CreateSprintInput, store: Store, me: CurrentMember, db: Db, project_id: ProjectId = None) -> Sprint:
    require_leader(me)
    scope = _scope(me, db, project_id)
    if scope is None:
        return sprint_flow.create(store, body)
    return sprints.create(db, scope[1], scope[0], body)


@router.patch(
    "/sprints/{sprint_id}", operation_id="sprints.update", summary="修改規劃中 Sprint 的設定", response_model=Sprint
)
def update(
    sprint_id: int, body: UpdateSprintInput, store: Store, me: CurrentMember, db: Db, project_id: ProjectId = None
) -> Sprint:
    require_leader(me)
    scope = _scope(me, db, project_id)
    if scope is None:
        return sprint_flow.update(store, sprint_id, body)
    return sprints.update(db, scope[1], scope[0], sprint_id, body)


@router.post(
    "/sprints/{sprint_id}/goal/generate",
    operation_id="sprints.generateGoal",
    summary="AI 產生 Sprint Goal（只在未填寫時，S-251）",
    response_model=Sprint,
)
def generate_goal(sprint_id: int, store: ProjectStore, me: CurrentMember, llm: Llm) -> Sprint:
    require_leader(me)
    return sprint_goal.generate(store, sprint_id, llm)


@router.post(
    "/sprints/{sprint_id}/docs", operation_id="sprints.addDocs", summary="加入本次文件資料", response_model=Sprint
)
def add_docs(
    sprint_id: int, body: AddSprintDocsBody, store: Store, me: CurrentMember, db: Db, project_id: ProjectId = None
) -> Sprint:
    require_leader(me)
    scope = _scope(me, db, project_id)
    if scope is None:
        return sprint_flow.add_docs(store, sprint_id, body)
    return sprints.add_docs(db, scope[1], scope[0], sprint_id, body)


@router.post(
    "/sprints/{sprint_id}/analyze",
    operation_id="sprints.analyze",
    summary="AI 分析會議紀錄，產生待釐清問題，回傳未回答數",
    response_model=AnalyzeResult,
)
def analyze(
    sprint_id: int, body: AnalyzeBody, store: Store, me: CurrentMember, llm: Llm, db: Db, project_id: ProjectId = None
) -> AnalyzeResult:
    require_leader(me)
    scope = _scope(me, db, project_id)
    if scope is None:
        return planning_flow.analyze(store, sprint_id, body.minutes, llm)
    return sprints.analyze(db, scope[1], sprint_id, body.minutes, llm)


@router.put(
    "/sprints/{sprint_id}/questions/{question_id}",
    operation_id="sprints.answer",
    summary="回答待釐清問題",
    response_model=Sprint,
)
def answer(
    sprint_id: int,
    question_id: str,
    body: AnswerBody,
    store: Store,
    me: CurrentMember,
    db: Db,
    project_id: ProjectId = None,
) -> Sprint:
    require_leader(me)
    scope = _scope(me, db, project_id)
    if scope is None:
        return planning_flow.answer_question(store, sprint_id, question_id, body.answer)
    return sprints.answer_question(db, scope[1], sprint_id, question_id, body.answer)


@router.post(
    "/sprints/{sprint_id}/end",
    operation_id="sprints.end",
    summary="結束進行中的 Sprint 並開啟回顧，回傳未完成任務數",
    response_model=EndSprintResult,
)
def end(sprint_id: int, store: ProjectStore, me: CurrentMember) -> EndSprintResult:
    require_leader(me)
    return task_lifecycle.end_sprint(store, sprint_id)


@router.post(
    "/sprints/{sprint_id}/start",
    operation_id="sprints.start",
    summary="啟動 Sprint：上個 Sprint 的未完成任務依選擇帶入或延後",
    response_model=StartSprintResult,
)
def start(sprint_id: int, store: ProjectStore, me: CurrentMember) -> StartSprintResult:
    require_leader(me)
    return task_lifecycle.start_sprint(store, sprint_id)


@router.get(
    "/sprints/{sprint_id}/burndown",
    operation_id="sprints.burndown",
    summary="燃盡圖資料",
    response_model=list[BurndownPoint],
)
def burndown(
    sprint_id: int, me: CurrentMember, store: Store, db: Db, project_id: ProjectId = None
) -> list[BurndownPoint]:
    scope = _scope(me, db, project_id)
    if scope is None:
        return burndown_service.for_store(store, sprint_id)
    return burndown_service.for_database(db, scope[1], sprint_id)


@router.get("/backlog", operation_id="sprints.backlog", summary="延續事項", response_model=list[BacklogItem])
def backlog(me: CurrentMember, store: Store, db: Db, project_id: ProjectId = None) -> list[BacklogItem]:
    scope = _scope(me, db, project_id)
    if scope is None:
        return store.backlog
    return sprints.list_backlog(db, scope[1])


@router.put(
    "/backlog/{id}/decision",
    operation_id="sprints.decideBacklog",
    summary="上輪統整：延續事項納入本輪、繼續保留或移除",
    response_model=BacklogItem,
)
def decide_backlog(
    id: str, body: BacklogDecisionBody, store: Store, me: CurrentMember, db: Db, project_id: ProjectId = None
) -> BacklogItem:
    require_leader(me)
    scope = _scope(me, db, project_id)
    if scope is None:
        return sprint_flow.decide_backlog(store, id, body.decision)
    return sprints.decide_backlog(db, scope[1], id, body.decision)


def _default_branch(db: Session, project_id: uuid.UUID) -> str | None:
    project = db.get(ProjectRow, project_id)
    return project.github_default_branch if project else None


@router.post("/sprints/{sprint_id}/tasks", operation_id="sprints.addTask", summary="手動新增任務", response_model=Task)
def add_task(
    sprint_id: int,
    body: AddSprintTaskInput,
    store: ProjectStore,
    me: CurrentMember,
    db: Db,
    background: BackgroundTasks,
    project_id: ProjectId = None,
) -> Task:
    # 所有成員都可以新增；成員只能指派給自己（在 service 檢查）。已經有 branch 的話可以填實際的名稱（不能是預設 branch）
    scope = _scope(me, db, project_id)
    default_branch = _default_branch(db, scope[1]) if scope else None
    # 短時間內重複送出同樣的任務（連點、重試）只會新增一次：資料庫的專案看 created_at，示範資料看記憶體裡的記錄
    recent = task_guard.recent_from_db(db, scope[1], store) if scope else task_guard.demo_recent.recent()
    task = task_edit_flow.add_sprint_task(store, me, sprint_id, body, default_branch=default_branch, recent=recent)
    if scope is None:
        task_guard.demo_recent.record(sprint_id, task.assignee_id, task.title, task.id)
    elif (body.branch or "").strip():
        # 填的是實際的 branch：它可能早就有 commit 或 PR（GitHub 不會再送事件），所以新增完成後立刻在背景同步一次，
        # 任務才會依 GitHub 現在的狀況變成 In Progress 或 In Review
        background.add_task(github_webhook.sync_now, scope[1])
    return task_edit_flow.with_ai_added(task)  # 回傳的複本帶著 aiAddedCriteria（store 裡的任務不改）


@router.post(
    "/sprints/{sprint_id}/tasks/check",
    operation_id="sprints.checkNewTask",
    summary="新增任務前，請 AI 檢查是否和這個 Sprint 的任務重複或衝突（只提醒，不會新增或修改任何任務）",
    response_model=TaskOverlapCheck,
)
def check_new_task(
    sprint_id: int, body: AddSprintTaskInput, me: CurrentMember, db: Db, project_id: ProjectId = None
) -> TaskOverlapCheck:
    scope = _scope(me, db, project_id)
    if scope is None:  # 示範資料不檢查
        return task_overlap.unchecked("示範資料不檢查重複，仍然可以新增。")
    # 只讀取、不鎖專案；整理好要給 AI 的資料就結束連線，AI 呼叫期間不佔用資料庫
    store, _ = db_store.load(db, scope[1])
    default_branch = _default_branch(db, scope[1])
    # 先驗證輸入（和新增一樣：標題、branch 名稱），不合規定直接回錯誤，不扣額度
    first = task_overlap.prepare(store, sprint_id, body, default_branch=default_branch)
    branch = (body.branch or "").strip()
    if isinstance(first, TaskOverlapCheck) and not branch:
        db.close()
        return first
    # 頻率限制：用完額度時不呼叫 AI、也不讀 GitHub，不是錯誤，仍然可以新增
    if not ai_limits.allow_ai(me.id):
        db.close()
        note = new_task_branch.LIMIT_NOTE if branch else ""
        return task_overlap.unchecked(f"{ai_limits.LIMIT_TEXT}這次沒有檢查重複，仍然可以新增。", note)
    # 填了 branch：讀 GitHub 上它實際做的事，同一次 AI 呼叫順便整理驗收條件（讀不到不是錯誤，只有說明）
    branch_text, branch_note = new_task_branch.branch_facts(db, scope[1], branch) if branch else (None, "")
    prepared = task_overlap.prepare(
        store, sprint_id, body, default_branch=default_branch, branch_text=branch_text, branch_note=branch_note
    )
    db.close()
    return prepared if isinstance(prepared, TaskOverlapCheck) else task_overlap.ask(prepared)


@router.delete("/backlog/{id}", operation_id="sprints.removeBacklog", summary="移除延續事項", status_code=204)
def remove_backlog(id: str, store: Store, me: CurrentMember, db: Db, project_id: ProjectId = None) -> None:
    require_leader(me)
    scope = _scope(me, db, project_id)
    if scope is None:
        sprint_flow.remove_backlog(store, id)
    else:
        sprints.remove_backlog(db, scope[1], id)


@router.get(
    "/sprints/{sprint_id}/dependencies",
    operation_id="sprints.dependencies",
    summary="相依性分析：本次任務與上一個 Sprint 的相依",
    response_model=list[Dependency],
)
def dependencies(sprint_id: int, store: ProjectStore, me: CurrentMember) -> list[Dependency]:
    # 任務與相依已存在資料庫（#41）：GitHub 登入的成員從資料庫載入目前專案，示範成員用記憶體版
    return planning_flow.dependencies(store, sprint_id)
