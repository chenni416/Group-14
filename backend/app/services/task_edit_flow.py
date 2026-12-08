"""規劃階段的任務審核與核准派工：新增、修改、延後、恢復、帶入決定、核准前檢查、送出規劃。

規則移植自前端 services/mock/tasks.ts、mocks/handlers/planning.ts 與 lib/planning.ts；資料暫存在記憶體（MemoryStore）。
AI 產生草稿的部分在 planning_flow.py，這裡處理 Leader 之後的人工調整與送出。
"""

import re
from collections.abc import Sequence

from app.core.errors import ApiError
from app.integrations.github.branch import parse_task_code
from app.repo.memory import MemoryStore
from app.repo.seed import make_task
from app.schemas.member import Member
from app.schemas.planning import PlanningDraft, StoryDraft, TaskDraft
from app.schemas.project import ReviewPolicy
from app.schemas.sprint import BacklogItem, Sprint
from app.schemas.task import (
    ADDED_EPICS,  # noqa: F401 - 新增的任務的 epic（定義在 schemas/task.py，這裡一併匯出）
    PLAN_DRAFT_STORY,
    AddSprintTaskInput,
    CreateTaskInput,
    SetCarryInput,
    Task,
    TaskDependency,
    UpdateTaskInput,
)
from app.services import acceptance_state, criteria_change, task_guard

DRAFT_STATES = ("AI_DRAFT", "DRAFT")
EDITABLE_PLAN_STATES = ("AI_DRAFT", "DRAFT", "RETURNED")
"""Leader 可以修改的狀態（草稿與協商退回）"""
CARRY_POINTS_MAX = 40

GENERIC_AC = {
    "FE": ["畫面與 Figma 一致，375px 手機寬度正常", "具備載入、錯誤與空狀態"],
    "BE": ["API 有文件（輸入／輸出／錯誤碼）", "關鍵路徑有單元測試且通過"],
    "AI": ["有固定測試集與評估指標", "結果可重現（記錄參數與版本）"],
    "QA": ["涵蓋主要流程與至少一個例外流程", "在 CI 上全數通過"],
    "DS": ["提供 Figma 元件並標註互動狀態", "經一位前端成員確認可實作"],
}
DOMAIN_TAGS = {
    "FE": ["React", "TypeScript"],
    "BE": ["FastAPI", "PostgreSQL"],
    "AI": ["LLM", "RAG"],
    "QA": ["Playwright"],
    "DS": ["Figma", "Design System"],
}


def normalize_policy(policy: ReviewPolicy) -> ReviewPolicy:
    """只有「指定成員」模式才保留 targets"""
    return ReviewPolicy(
        mode=policy.mode, targets=list(policy.targets) if policy.mode == "target" else [], rule=policy.rule
    )


# ---------- 容量與核准前檢查（同前端 lib/planning.ts） ----------


def cap_of(sprint: Sprint, member: Member) -> int:
    """本次 Capacity：Sprint 直接預估的點數，沒有設定時用成員預設值"""
    return sprint.capacity.get(member.id, member.capacity)


def task_problems(t: Task) -> list[str]:
    """核准前必須補齊的欄位"""
    out: list[str] = []
    if not t.assignee_id:
        out.append("沒有負責人")
    if not t.acceptance_criteria:
        out.append("沒有驗收條件")
    if t.policy.mode == "target" and not t.policy.targets:
        out.append("指定審查但未選人員")
    return out


def plan_load(store: MemoryStore, sprint_id: int) -> dict[str, int]:
    """每人負載 = 本次任務點數 + 上輪帶入任務的本輪預估點數（只計目前的成員）"""
    load = {m.id: 0 for m in store.members}
    for t in store.carry_tasks(sprint_id):
        owner = t.carry_assignee_id or t.assignee_id
        if t.carry is True and owner in load:
            load[owner] += t.carry_points if t.carry_points is not None else t.story_points
    for t in store.plan_tasks(sprint_id):
        if t.assignee_id in load:
            load[t.assignee_id] += t.story_points
    return load


def preflight(store: MemoryStore, sprint: Sprint) -> dict:
    load = plan_load(store, sprint.id)
    drafts = [t for t in store.plan_tasks(sprint.id) if t.state in DRAFT_STATES]
    over = [(m, load[m.id], cap_of(sprint, m)) for m in store.members if load[m.id] > cap_of(sprint, m)]
    missing = [(t, task_problems(t)) for t in drafts if task_problems(t)]
    unanswered = [q for q in sprint.questions or [] if not q.answer]
    return {
        "drafts": drafts,
        "over": over,
        "missing": missing,
        "unanswered": unanswered,
        "blocked": bool(over or missing or unanswered),
    }


# ---------- 查詢、新增、修改、刪除 ----------


def list_tasks(store: MemoryStore) -> list[Task]:
    return [with_ai_added(t) for t in store.tasks.values()]


def with_ai_added(task: Task) -> Task:
    """填入 ai_added_criteria（由每條條件的 ai_added 推導）。回傳複本，不改 store 裡的任務，否則會被當成有變動而寫回"""
    added = [text for text, item in zip(task.acceptance_criteria, task.acceptance_items, strict=False) if item.ai_added]
    return task.model_copy(update={"ai_added_criteria": added}) if added else task


def _loose_task_id(store: MemoryStore, sprint_id: int) -> str:
    """不屬於任何 Story 的任務編號（手動新增）：Story 序號用 0，例如 S-301、S-302"""
    n = 1
    while f"S-{sprint_id}0{n}" in store.tasks:
        n += 1
    return f"S-{sprint_id}0{n}"


def create_task(store: MemoryStore, body: CreateTaskInput) -> Task:
    sprint = store.planning_sprint()
    if body.assignee_id:
        store.find_member(body.assignee_id)
    if not body.title.strip():
        raise ApiError("請輸入標題")
    source = body.source.strip()
    task = make_task(
        _loose_task_id(store, sprint.id),
        sprint.id,
        body.title.strip(),
        body.domain,
        body.story_points,
        body.assignee_id,
        "DRAFT",
        story_points_reason=body.story_points_reason.strip(),
        origin="human",
        epic="手動任務",
        story=PLAN_DRAFT_STORY,
        source=source,
        description=f"會議紀錄：「{source}」" if source else f"{body.title.strip()}。詳細規格見 PRD 對應章節。",
        policy=normalize_policy(body.policy),
        tags=list(DOMAIN_TAGS[body.domain]),
        acceptance_criteria=body.acceptance_criteria or ["成果與會議決議一致", *GENERIC_AC[body.domain]],
        scope=f"完成「{body.title.strip()}」，並通過上列驗收條件。",
        out_of_scope="不包含規格以外的新需求；有新想法請走提案。",
        responsibility="負責實作、更新執行計畫進度，遇到阻礙時回報問題。",
        deliverables=[f"{body.title.strip()} 的實作（PR）", "對應的測試或驗證紀錄"],
    )
    task.branch = f"{'test' if body.domain == 'QA' else 'feat'}/S{task.id.removeprefix('S-')}-task"
    store.tasks[task.id] = task
    return task


ADD_TASK_POINTS = (1, 2, 3, 5, 8)
BRANCH_MAX = 200
_BAD_BRANCH_CHARS = re.compile(r"[\s\x00-\x1f\x7f~^:?*\[\\]")


def validate_branch_name(store: MemoryStore, branch: str, *, default_branch: str | None = None) -> str:
    """成員自己填的 branch 名稱：要是安全的 git 分支名稱、不是預設 branch、也不能和其他任務的 branch 相同。
    回傳去掉前後空白的名稱"""
    name = branch.strip()

    def bad(why: str) -> ApiError:
        return ApiError(f"branch 名稱不正確：{why}", status=422, code="VALIDATION_ERROR")

    if not name:
        raise bad("不能是空的")
    if len(name) > BRANCH_MAX:
        raise bad(f"最多 {BRANCH_MAX} 個字元")
    if _BAD_BRANCH_CHARS.search(name):
        raise bad("不能有空白、控制字元，或 ~ ^ : ? * [ \\")
    if ".." in name or "//" in name or "@{" in name or name == "@":
        raise bad("不能有 `..`、`//`、`@{`")
    parts = name.split("/")
    bad_part = any(p.startswith(".") or p.endswith(".lock") for p in parts)
    if name.startswith("-") or name.endswith(("/", ".")) or bad_part:
        raise bad("不能以 `-`、`/`、`.` 開頭或結尾，每一段也不能以 `.` 開頭或以 `.lock` 結尾")
    if name.lower() in {b.lower() for b in ("main", "master", default_branch or "") if b}:
        raise bad("不能使用預設 branch，請用任務自己的 branch")
    owner = next((t.id for t in store.tasks.values() if t.branch == name), None)
    if owner:
        raise ApiError(f"{owner} 已經使用 branch「{name}」，請換一個名稱", status=409, code="CONFLICT")
    # 名稱看起來是另一個既有任務的 branch（feat/S215-xxx → S-215）：GitHub 同步會用編號對應，
    # 畫面上會像是那個任務的 branch，容易混淆。新任務自己的預設編號還不存在，所以不受影響
    looks_like = parse_task_code(name)
    if looks_like and looks_like in store.tasks:
        raise bad(f"這個名稱看起來是 {looks_like} 的 branch，請換一個名稱")
    return name


MAX_DEPENDS_ON = 5
MANUAL_DEPENDENCY_REASON = "新增任務時指定"
AI_DEPENDENCY_REASON = "AI 建議"
UNFINISHED_ONLY = ("DONE", "DEFERRED")
"""不能當前置任務的狀態：已完成（不用再等）、已延後（不會在這一輪做）"""


def would_create_cycle(store: MemoryStore, task_id: str, depends_on_ids: Sequence[str]) -> bool:
    """task_id 依賴 depends_on_ids 之後，會不會出現循環（任何一個前置任務，往上追下去又回到 task_id）。
    新增的任務沒有人依賴它，所以不可能循環；這個檢查是防禦用的，之後如果有「修改前置任務」就會用到"""
    stack = list(depends_on_ids)
    seen: set[str] = set()
    while stack:
        current = stack.pop()
        if current == task_id:
            return True
        if current in seen:
            continue
        seen.add(current)
        task = store.tasks.get(current)
        if task is not None:
            stack.extend(d.id for d in task.depends_on)
    return False


def validate_depends_on(store: MemoryStore, sprint: Sprint, ids: Sequence[str]) -> list[str]:
    """新增任務時指定的前置任務：最多 MAX_DEPENDS_ON 個、不能重複、必須存在、不是已完成或已延後的任務，
    也不能是之後 Sprint 的任務（依賴只會指向同一個或更早的 Sprint）。回傳去掉前後空白的編號"""
    cleaned = [i.strip() for i in ids if i.strip()]
    if len(cleaned) > MAX_DEPENDS_ON:
        raise ApiError(f"前置任務最多 {MAX_DEPENDS_ON} 個", status=422, code="VALIDATION_ERROR")
    if len(set(cleaned)) != len(cleaned):
        raise ApiError("前置任務不能重複", status=422, code="VALIDATION_ERROR")
    for task_id in cleaned:
        target = store.tasks.get(task_id)
        if target is None:
            raise ApiError(f"找不到前置任務 {task_id}", status=404, code="NOT_FOUND")
        if target.state in UNFINISHED_ONLY:
            why = "已經完成，不用再等" if target.state == "DONE" else "已延後到之後的 Sprint"
            raise ApiError(f"{task_id} {why}，不能當前置任務", status=422, code="VALIDATION_ERROR")
        if target.sprint_id > sprint.id:
            raise ApiError(f"{task_id} 是之後 Sprint 的任務，不能當前置任務", status=422, code="VALIDATION_ERROR")
    return cleaned


def validate_new_criteria(criteria: Sequence[str], ai_added: Sequence[str]) -> None:
    """新增任務時使用者自己寫的（加上收下的 AI 整理的）驗收條件：最多 12 條、每條 2–200 字（和新增之後修改的規定一樣）；
    `ai_added` 的每一條都要和 `criteria` 裡的某一條完全相同（去掉前後空白之後），不然是 422"""
    if len(criteria) > criteria_change.MAX_CRITERIA:
        raise ApiError(f"驗收條件最多 {criteria_change.MAX_CRITERIA} 條", status=422, code="VALIDATION_ERROR")
    for text in criteria:
        if not criteria_change.MIN_TEXT <= len(text) <= criteria_change.MAX_TEXT:
            raise ApiError(
                f"驗收條件請寫 {criteria_change.MIN_TEXT}–{criteria_change.MAX_TEXT} 個字：{text[:20]}",
                status=422,
                code="VALIDATION_ERROR",
            )
    marked = [c.strip() for c in ai_added if c.strip()]
    if len(marked) > criteria_change.MAX_CRITERIA:
        raise ApiError("標示為 AI 新增的驗收條件太多", status=422, code="VALIDATION_ERROR")
    for text in marked:
        if text not in criteria:
            raise ApiError(
                f"標示為 AI 新增的驗收條件不在這個任務的驗收條件裡：{text[:20]}",
                status=422,
                code="VALIDATION_ERROR",
            )


def mark_ai_added(task: Task, texts: Sequence[str]) -> None:
    """把 `texts` 對應的驗收條件標成「AI 新增」（task_acceptance_items.ai_added）；其他條件的 AI 判斷維持沒有檢查過"""
    marked = {t.strip() for t in texts if t.strip()}
    if not marked:
        return
    items = acceptance_state.normalized_items(task)
    for i, text in enumerate(task.acceptance_criteria):
        if text in marked:
            items[i] = items[i].model_copy(update={"ai_added": True})
    task.acceptance_items = items


def build_manual_task(
    store: MemoryStore,
    sprint: Sprint,
    *,
    title: str,
    domain: str,
    story_points: int,
    assignee_id: str,
    criteria: list[str],
    description: str,
    branch: str | None,
    epic: str,
    story: str,
    story_points_reason: str,
    state: str,
    depends_on: Sequence[TaskDependency] = (),
) -> Task:
    """手動新增任務（add_sprint_task）與依 branch 建立任務（branch_task）共用：組出任務並放進 store"""
    task_id = _loose_task_id(store, sprint.id)
    if depends_on and would_create_cycle(store, task_id, [d.id for d in depends_on]):
        raise ApiError("這樣設定前置任務會形成循環", status=422, code="VALIDATION_ERROR")
    task = make_task(
        task_id,
        sprint.id,
        title,
        domain,
        story_points,
        assignee_id,
        state,
        story_points_reason=story_points_reason,
        origin="human",
        epic=epic,
        story=story,
        description=description or f"{title}。",
        tags=list(DOMAIN_TAGS[domain]),
        acceptance_criteria=criteria,
        scope=f"完成「{title}」，並通過上列驗收條件。",
        out_of_scope="不包含規格以外的新需求；有新想法請走提案。",
        responsibility="負責實作、更新執行計畫進度，遇到阻礙時回報問題。",
        deliverables=[f"{title} 的實作（PR）", "對應的測試或驗證紀錄"],
    )
    task.branch = branch or f"{'test' if domain == 'QA' else 'feat'}/S{task.id.removeprefix('S-')}-task"
    task.depends_on = list(depends_on)
    store.tasks[task.id] = task
    return task


def default_criteria(domain: str) -> list[str]:
    return ["成果與會議決議一致", *GENERIC_AC[domain]]


def add_sprint_task(
    store: MemoryStore,
    me: Member,
    sprint_id: int,
    body: AddSprintTaskInput,
    *,
    default_branch: str | None = None,
    recent: Sequence[task_guard.RecentAdd] = (),
) -> Task:
    """派工後或 Sprint 進行中手動新增任務：所有成員都可以新增，成員只能指派給自己，Leader 可以指派給任何人。
    不經過成員確認：進行中的 Sprint 直接進 To Do；規劃中的 Sprint 直接算已接受（ASSIGNED），啟動時一起變成 To Do。
    已經有 branch 的話可以直接填實際的名稱（`body.branch`），之後的 commit 與 PR 就用它追蹤；
    不填則產生 feat/S301-task。`depends_on` 可以指定前置任務（最多 5 個）。
    `recent` 是最近新增的任務（路由從資料庫或記憶體取得）：同一位負責人、同一個標題在短時間內重複送出會回 409"""
    sprint = store.find_sprint(sprint_id)
    if sprint.status == "closed":
        raise ApiError("這個 Sprint 已結束，不能再新增任務")
    title = body.title.strip()
    if not title:
        raise ApiError("請輸入標題")
    if body.story_points not in ADD_TASK_POINTS:
        raise ApiError(f"點數只能是 {'、'.join(map(str, ADD_TASK_POINTS))}")
    assignee_id = body.assignee_id or me.id
    if me.role != "Leader" and assignee_id != me.id:
        raise ApiError("成員只能新增指派給自己的任務", status=403, code="FORBIDDEN")
    store.find_member(assignee_id)
    branch = (
        validate_branch_name(store, body.branch, default_branch=default_branch)
        if body.branch and body.branch.strip()
        else None
    )
    depends = validate_depends_on(store, sprint, body.depends_on)
    task_guard.ensure_not_duplicate(sprint_id, assignee_id, title, recent)
    given = [c.strip() for c in body.acceptance_criteria if c.strip()]
    validate_new_criteria(given, body.ai_added_criteria)
    criteria = given or default_criteria(body.domain)
    state = "TODO" if sprint.status == "active" else "ASSIGNED"
    task = build_manual_task(
        store,
        sprint,
        title=title,
        domain=body.domain,
        story_points=body.story_points,
        assignee_id=assignee_id,
        criteria=criteria,
        description=body.description.strip(),
        branch=branch,
        epic="手動任務",
        story=f"{me.name} 新增",
        story_points_reason="手動新增時估計",
        state=state,
        depends_on=[TaskDependency(id=i, reason=MANUAL_DEPENDENCY_REASON) for i in depends],
    )
    mark_ai_added(task, body.ai_added_criteria)
    if assignee_id != me.id:  # Leader 加給別人：通知負責人（不用接受，所以是資訊通知）
        where = "已放進看板的 To Do" if state == "TODO" else "已列入這一輪"
        store.notify(assignee_id, "info", task.id, me.id, f"新增了任務 {task.id}「{title}」給你，{where}")
    return task


def update_task(store: MemoryStore, task_id: str, patch: UpdateTaskInput) -> Task:
    if patch.assignee_id:
        store.find_member(patch.assignee_id)
    task = store.find_task(task_id)
    if task.state not in EDITABLE_PLAN_STATES:
        raise ApiError("只有草稿或協商退回的任務可以編輯")
    for key in patch.model_fields_set:
        value = getattr(patch, key)
        if key == "policy" and value is not None:
            value = normalize_policy(value)
        if value is not None:
            setattr(task, key, value)
    task.edited = True
    return task


REMOVABLE_STATES = (*EDITABLE_PLAN_STATES, "PENDING_MEMBER", "ASSIGNED", "DEFERRED")
"""Sprint 啟動前可以刪除的狀態；啟動後（待辦、進行中…）只能延後"""

ADDED_REMOVABLE_STATES = ("ASSIGNED", "TODO", "IN_PROGRESS", "IN_REVIEW")
"""新增的任務，負責人或 Leader 可以自己刪除的狀態（Sprint 進行中也可以）；已完成的任務要保留紀錄，不能刪"""


def is_added_task(task: Task) -> bool:
    """新增的任務（手動新增、依 branch 建立）；API 的 Task.added 是同一個判斷，畫面用它標示「新增的任務」"""
    return task.added


def delete_task(store: MemoryStore, task_id: str) -> Task:
    """把任務從專案中刪掉，並清掉指向它的相依、它的通知與延續事項"""
    task = store.find_task(task_id)
    del store.tasks[task_id]
    for other in store.tasks.values():
        if any(d.id == task_id for d in other.depends_on):
            other.depends_on = [d for d in other.depends_on if d.id != task_id]
    store.notifications = [n for n in store.notifications if n.task_id != task_id]
    store.backlog = [b for b in store.backlog if b.task_id != task_id]
    store.plans.pop(task_id, None)
    store.threads.pop(task_id, None)
    store.records = [r for r in store.records if r.task_id != task_id]
    store.criteria_changes = [c for c in store.criteria_changes if c.task_id != task_id]
    return task


def _remove_added_task(store: MemoryStore, me: Member, task: Task) -> None:
    """新增的任務（手動新增、依 branch 建立）：負責人或 Leader 可以自己刪除，Sprint 進行中也可以"""
    if task.state == "DONE":
        raise ApiError("已完成的任務要保留紀錄，不能刪除", status=409, code="INVALID_STATE")
    if store.find_sprint(task.sprint_id).status == "closed":
        raise ApiError("這個 Sprint 已結束，不能再刪除任務", status=409, code="INVALID_STATE")
    delete_task(store, task.id)
    if task.assignee_id and task.assignee_id != me.id:  # 不是負責人自己刪的：告訴負責人
        store.notify(
            task.assignee_id, "info", "", me.id, f"{me.name} 刪除了新增的任務 {task.id} {task.title}，你不需要再處理"
        )


def remove_task(store: MemoryStore, me: Member, task_id: str) -> None:
    """刪除任務。

    新增的任務（epic 為 手動任務、延伸任務）：負責人或 Leader 可以刪除，狀態是已指派、待辦、進行中、審查中，
    Sprint 進行中也可以；其他成員 403。其他任務維持原本的規則：只有 Leader 可以刪除規劃中 Sprint 的任務
    （含已發送派工通知、成員已接受的）；Sprint 啟動後只能延後
    """
    task = store.find_task(task_id)
    if is_added_task(task):
        if me.role != "Leader" and task.assignee_id != me.id:
            raise ApiError("只有任務的負責人或 Leader 可以刪除新增的任務", status=403, code="FORBIDDEN")
        if task.state in ADDED_REMOVABLE_STATES or task.state == "DONE":
            _remove_added_task(store, me, task)
            return
        if me.role != "Leader":  # 草稿、等待確認、延後等狀態：和一般任務一樣由 Leader 處理
            raise ApiError("這個狀態的任務請由 Leader 處理", status=409, code="INVALID_STATE")
    elif me.role != "Leader":
        raise ApiError("只有 Leader 可以刪除任務", status=403, code="FORBIDDEN")
    if task.sprint_id != store.planning_sprint_id or task.state not in REMOVABLE_STATES:
        raise ApiError(
            "只有規劃中、尚未啟動的 Sprint 任務可以刪除；已開始的任務請改為延後", status=409, code="INVALID_STATE"
        )
    notified = task.state in ("PENDING_MEMBER", "RETURNED", "ASSIGNED")
    delete_task(store, task_id)
    if notified and task.assignee_id and task.assignee_id != me.id:  # 任務已發送給成員：告訴他不用再處理
        store.notify(task.assignee_id, "info", "", me.id, f"Leader 刪除了任務 {task.id} {task.title}，你不需要再處理")


# ---------- 延後與恢復 ----------


def defer_task(store: MemoryStore, task: Task, from_sprint: str, text: str | None = None) -> None:
    task.prev_state = task.state
    task.state = "DEFERRED"
    store.resolve_notifications(task.id, ["returned", "invite"])
    store.backlog.append(
        BacklogItem(
            id=f"b{store.uid()}",
            text=text or task.title,
            from_sprint=from_sprint,
            kind="deferred",
            task_id=task.id,
            used_in_sprint_id=None,
            decision=None,
        )
    )


def defer(store: MemoryStore, me: Member, task_id: str) -> Task:
    sprint = store.planning_sprint()
    task = store.find_task(task_id)
    if task.state not in EDITABLE_PLAN_STATES and task.state != "PENDING_MEMBER":
        raise ApiError("只有草稿、協商退回或尚未被接受的任務可以延後")
    defer_task(store, task, sprint.name)
    if task.assignee_id and task.assignee_id != me.id:  # 通知受影響的負責人，請他同意或提出異議
        store.notify(
            task.assignee_id, "plan", task.id, me.id, f"{task.id} {task.title} 將延後到下一個 Sprint，請同意或提出異議"
        )
    return task


def restore(store: MemoryStore, task_id: str) -> Task:
    task = store.find_task(task_id)
    task.state = task.prev_state or ("DRAFT" if task.origin == "human" else "AI_DRAFT")
    task.prev_state = None
    store.backlog = [b for b in store.backlog if b.task_id != task_id or b.used_in_sprint_id is not None]
    return task


# ---------- 上輪未完成任務：帶入或延後 ----------


def _closing_sprint_id(store: MemoryStore) -> int | None:
    """正在統整的上一輪 Sprint：有規劃中的 Sprint 時為它的前一個，否則為進行中的 Sprint"""
    if store.planning_sprint_id is not None:
        return store.prev_sprint_id(store.planning_sprint_id)
    return store.active_sprint_id


def set_carry(store: MemoryStore, task_id: str, body: SetCarryInput) -> Task:
    task = store.find_task(task_id)
    if task.carry_status is not None:
        raise ApiError("派工通知已送出，需由成員協商退回後才能修改帶入或延後的決定", status=409, code="CONFLICT")
    unfinished = task.state in ("TODO", "IN_PROGRESS", "IN_REVIEW")
    if task.sprint_id != _closing_sprint_id(store) or not unfinished:
        raise ApiError("只有上一輪未完成的任務可以帶入或延後")
    apply_carry(store, task, body)
    return task


def carry_invite_text(task: Task) -> str:
    """請成員確認帶入／延後／移除決定的通知文字"""
    if task.carry:
        points = task.carry_points or task.story_points
        return f"上輪未完成，Leader 評估本輪需要 {points} 點完成，將帶入下個 Sprint，請確認"
    if task.carry_remove:
        return "上輪未完成，Leader 決定不再進行，啟動下個 Sprint 時刪除這個任務，請確認"
    return "上輪未完成，Leader 決定延後到之後的 Sprint，請確認"


def apply_carry(store: MemoryStore, task: Task, body: SetCarryInput) -> None:
    """把帶入或延後的決定寫進任務（不檢查任務狀態；呼叫端負責）"""
    if body.assignee_id:
        store.find_member(body.assignee_id)
    if body.points is not None and not 1 <= body.points <= CARRY_POINTS_MAX:
        raise ApiError(f"本輪預估點數需為 1 到 {CARRY_POINTS_MAX} 的整數")
    if body.remove and body.carry is not False:
        raise ApiError("移除時 carry 需為 false")
    task.carry = body.carry
    task.carry_remove = body.remove
    if body.carry is not True:
        task.carry_assignee_id = None
        task.carry_points = None
        return
    if body.assignee_id is not None:
        task.carry_assignee_id = body.assignee_id if body.assignee_id and body.assignee_id != task.assignee_id else None
    if body.points is not None:
        task.carry_points = None if body.points == task.story_points else body.points


# ---------- 核准與送出 ----------


def approve_drafts(store: MemoryStore, me: Member) -> int:
    sprint = store.planning_sprint()
    check = preflight(store, sprint)
    if check["blocked"]:
        reasons = [f"{m.name} 超過點數上限（{load}/{cap}）" for m, load, cap in check["over"]]
        reasons += [f"{t.id} {'、'.join(problems)}" for t, problems in check["missing"]]
        if check["unanswered"]:
            reasons.append(f"還有 {len(check['unanswered'])} 題待釐清問題未回答")
        raise ApiError(f"核准前檢查未通過：{'；'.join(reasons)}", status=422, code="PREFLIGHT_FAILED")
    for t in check["drafts"]:
        t.state = "PENDING_MEMBER"
        store.notify(t.assignee_id, "invite", t.id, me.id, f"預估 {t.story_points} 點，請確認是否接受")
    sprint.step = 5
    return len(check["drafts"])


def _record_deferred(store: MemoryStore, sprint_id: int, stories: list[StoryDraft], tasks: list[TaskDraft]) -> None:
    """本輪延後的 Story／Task 寫進延續事項：延後的 Story 一筆（含其 Task），個別延後的 Task 各一筆"""
    from_sprint = store.sprints[sprint_id].name if sprint_id in store.sprints else f"Sprint {sprint_id}"
    story_ids = {s.id for s in stories}

    def add(text: str) -> None:
        store.backlog.append(
            BacklogItem(
                id=f"b{store.uid()}",
                text=text,
                from_sprint=from_sprint,
                kind="deferred",
                task_id=None,
                used_in_sprint_id=None,
                decision=None,
            )
        )

    for s in stories:
        count = sum(1 for t in tasks if t.story_id == s.id)
        add(f"{s.code} {s.title}" + (f"（{count} 張 Task）" if count else ""))
    for t in tasks:
        if t.story_id not in story_ids:
            add(f"{t.code} {t.title}")


def _blocking_issue(stories: list[StoryDraft], tasks: list[TaskDraft]) -> str | None:
    """需等待的 Story／Task 已延後 → 不能送出"""
    story_map = {s.id: s for s in stories}
    task_map = {t.id: t for t in tasks}
    for s in stories:
        if s.deferred:
            continue
        for d in s.depends_on:
            dep = story_map.get(d.id)
            if dep and dep.deferred:
                return f"{s.code} 需等待的 {dep.code} 已延後"
    for t in tasks:
        if t.deferred:
            continue
        for d in t.depends_on:
            dep = task_map.get(d.id)
            if dep and dep.deferred:
                return f"{t.code} 需等待的 {dep.code} 已延後"
    return None


def submit_plan(store: MemoryStore, me: Member, draft: PlanningDraft) -> int:
    """核准規劃：把草稿建立成正式任務並通知負責人。回傳任務數"""
    from app.services.planning_flow import draft_to_task

    if store.sprint_tasks(draft.sprint_id):
        raise ApiError("本 Sprint 已送出規劃，不能重複核准", status=409, code="CONFLICT")
    stories = [s for s in draft.stories if not s.deferred]
    tasks = [t for t in draft.tasks if not t.deferred]
    unassigned = [t for t in tasks if not t.assignee_id]
    if unassigned:
        raise ApiError(f"還有 {len(unassigned)} 張 Task 尚未指派負責人")
    carried = store.carry_tasks(draft.sprint_id)
    undecided = [t for t in carried if t.carry is None]
    if undecided:
        raise ApiError(f"上輪還有 {len(undecided)} 項未完成任務尚未決定帶入或延後")
    blocking = _blocking_issue(draft.stories, draft.tasks)
    if blocking:
        raise ApiError(f"{blocking}，請先一起延後或移除相依")
    taken = next((t for t in tasks if t.code in store.tasks), None)
    if taken:
        raise ApiError(f"任務編號 {taken.code} 已被使用", status=409, code="CONFLICT")
    for t in tasks:
        store.find_member(t.assignee_id or "")

    code_of = {t.id: t.code for t in tasks} | {c.id: c.id for c in carried}
    story_map = {s.id: s for s in stories}
    for d in tasks:
        task = draft_to_task(d, draft.sprint_id, story_map.get(d.story_id), code_of)
        task.state = "PENDING_MEMBER"
        task.assignee_id = d.assignee_id or ""
        task.edited = d.assignee_id != d.suggested_assignee_id
        task.depends_on = [TaskDependency(id=code_of[x.id], reason=x.reason) for x in d.depends_on if x.id in code_of]
        task.policy = (
            ReviewPolicy(mode="target", targets=[d.reviewer.member_id] if d.reviewer.member_id else [], rule="any")
            if d.reviewer.mode == "member"
            else ReviewPolicy(mode=d.reviewer.mode, targets=[], rule="any")
        )
        task.tags = list(DOMAIN_TAGS[d.domain])
        store.tasks[task.id] = task
        store.notify(task.assignee_id, "invite", task.id, me.id, f"預估 {d.story_points} 點，請確認是否接受")

    _record_deferred(
        store, draft.sprint_id, [s for s in draft.stories if s.deferred], [t for t in draft.tasks if t.deferred]
    )
    # 上輪未完成任務的帶入／延後決定一起發送給成員確認：帶入給（改派後的）負責人、延後給目前負責人
    for c in carried:
        confirmer = c.assignee_id if c.carry is False else (c.carry_assignee_id or c.assignee_id)
        c.carry_status = "pending"
        store.notify(confirmer, "invite", c.id, me.id, carry_invite_text(c))
    if draft.sprint_id in store.sprints:
        store.sprints[draft.sprint_id].step = 5
    return len(tasks)
