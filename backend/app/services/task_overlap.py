"""新增任務前的 AI 重複檢查：準備新增的任務，是不是和這個 Sprint 已經有的任務重複、重疊或衝突。

- 只是提醒：不會新增、也不會修改任何任務，新增與否由使用者自己決定
- **AI 的輸出不被信任**：任務編號必須真的在這個 Sprint 裡、重複的編號只留一個、最多 MAX_FINDINGS 項、
  理由有長度限制（依 branch 建立任務時的 `overlaps` 也用同一套檢查，見 services/branch_task.py）
- 沒有檢查（`checked = false`，不是錯誤）的情況：Sprint 沒有其他任務、AI 無法使用或呼叫失敗、這位成員一分鐘內檢查太多次
  （services/ai_limits.py）。這時仍然可以新增
- 前置任務：每個任務的那一行都帶著它的前置任務與狀態，AI 可以建議「這個新任務可能要等哪些任務先完成」
  （`suggested_prerequisites`）。同樣不被信任：編號必須是真的、不能是已完成或已延後的任務、最多 MAX_PREREQUISITES 個。
  只是建議，要不要加入由使用者決定（新增任務時的 `dependsOn`）
- 依 branch 整理驗收條件：新增任務時填了 branch、而且讀得到它的 commit 時（services/new_task_branch.py），
  整理好的 `<branch>` 一起給 AI，同一次呼叫多回 `suggested_criteria`（1–5 條，說明這個 branch 實際做的事）。
  同樣不被信任：清掉空白、過短過長、和使用者已經寫的或彼此重複的，最多 MAX_SUGGESTED_CRITERIA 條；
  沒有 `<branch>` 時一律忽略。讀不到 branch 的原因寫在 `branch_note`（不是錯誤）
- AI 呼叫期間不持有專案的鎖、也不佔用資料庫連線：路由先讀取並整理（`prepare`），關掉連線，再呼叫 AI（`ask`）
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass

from app.ai import audit
from app.ai.llm import LlmClient, get_llm
from app.ai.prompts import load_prompt
from app.ai.schemas import LlmOverlap, LlmOverlapFinding, LlmPrerequisite
from app.core.errors import ApiError
from app.repo.memory import MemoryStore
from app.schemas.task import AddSprintTaskInput, SuggestedPrerequisite, Task, TaskOverlapCheck, TaskOverlapFinding
from app.services import task_edit_flow
from app.services._render import block

log = logging.getLogger(__name__)

MAX_FINDINGS = 5
MAX_PREREQUISITES = 5
MAX_SUGGESTED_CRITERIA = 5
MIN_CRITERION = 2
MAX_CRITERION = 200
MAX_REASON = 300
MAX_TASKS = 40
"""最多給 AI 比對幾個任務"""
SKIP_STATES = ("DEFERRED", "AI_DRAFT", "DRAFT", "RETURNED", "PENDING_MEMBER")
"""不比對的狀態：已延後與還沒確認派工的草稿"""


def _name(store: MemoryStore, member_id: str) -> str:
    return next((m.name for m in store.members if m.id == member_id), "成員")


def sprint_tasks(store: MemoryStore, sprint_id: int) -> dict[str, Task]:
    """Sprint 裡可以比對的任務（編號 → 任務），最多 MAX_TASKS 個"""
    tasks = [t for t in store.sprint_tasks(sprint_id) if t.state not in SKIP_STATES]
    return {t.id: t for t in tasks[:MAX_TASKS]}


def prerequisites_text(store: MemoryStore, t: Task) -> str:
    """這個任務的前置任務與它們現在的狀態，例如「S-215（TODO）、S-216（DONE）」；沒有（或前置任務已被刪除）時是「（無）」"""
    parts = [f"{d.id}（{store.tasks[d.id].state}）" for d in t.depends_on if d.id in store.tasks]
    return "、".join(parts) or "（無）"


def task_line(store: MemoryStore, t: Task) -> str:
    criteria = "；".join(t.acceptance_criteria[:3])
    return (
        f"{t.id} | {_name(store, t.assignee_id)} | {t.state} | {t.title} | 條件：{criteria or '（無）'}"
        f" | 前置：{prerequisites_text(store, t)}"
    )


def clean_findings(
    raw: Iterable[LlmOverlapFinding], tasks: dict[str, Task], *, exclude: str | None = None
) -> list[TaskOverlapFinding]:
    """AI 指出的重複或衝突：編號必須真的存在、同一個編號只留一個、最多 MAX_FINDINGS 項"""
    out: list[TaskOverlapFinding] = []
    seen: set[str] = set()
    for f in raw:
        task = tasks.get(f.task_id)
        if task is None or f.task_id == exclude:
            audit.note("overlap_unknown_task", f"AI 指到不存在的任務：{f.task_id}", task_id=f.task_id)
            continue
        if f.task_id in seen:
            continue
        seen.add(f.task_id)
        reason = " ".join(f.reason.split())[:MAX_REASON] or "（AI 沒有說明原因）"
        out.append(
            TaskOverlapFinding(
                task_id=task.id, title=task.title, assignee_id=task.assignee_id, relation=f.relation, reason=reason
            )
        )
        if len(out) >= MAX_FINDINGS:
            break
    return out


def clean_prerequisites(
    raw: Iterable[LlmPrerequisite], tasks: dict[str, Task], *, exclude: Iterable[str] = ()
) -> list[SuggestedPrerequisite]:
    """AI 建議的前置任務：編號必須是真的（在給 AI 看的任務裡）、不能是已完成或已延後的任務、
    不能是已經選了（exclude）的，同一個編號只留一個、最多 MAX_PREREQUISITES 個"""
    skip = set(exclude)
    out: list[SuggestedPrerequisite] = []
    seen: set[str] = set()
    for p in raw:
        task = tasks.get(p.task_id)
        if task is None:
            audit.note("prerequisite_unknown_task", f"AI 建議了不存在的前置任務：{p.task_id}", task_id=p.task_id)
            continue
        if task.state in task_edit_flow.UNFINISHED_ONLY:
            audit.note(
                "prerequisite_finished_task", f"AI 建議了已完成或已延後的前置任務：{p.task_id}", task_id=p.task_id
            )
            continue
        if p.task_id in seen or p.task_id in skip:
            continue
        seen.add(p.task_id)
        reason = " ".join(p.reason.split())[:MAX_REASON] or "（AI 沒有說明原因）"
        out.append(
            SuggestedPrerequisite(
                task_id=task.id, title=task.title, assignee_id=task.assignee_id, state=task.state, reason=reason
            )
        )
        if len(out) >= MAX_PREREQUISITES:
            break
    return out


def clean_suggested_criteria(raw: Iterable[str], existing: Iterable[str]) -> list[str]:
    """AI 整理的驗收條件：去掉前後與多餘的空白、長度 MIN_CRITERION–MAX_CRITERION 字、
    和使用者已經寫的（existing）或彼此重複的（不分大小寫與空白）都不要，最多 MAX_SUGGESTED_CRITERIA 條"""

    def key(text: str) -> str:
        return "".join(text.split()).lower()

    seen = {key(c) for c in existing}
    out: list[str] = []
    for text in raw:
        clean = " ".join(str(text).split())
        if not MIN_CRITERION <= len(clean) <= MAX_CRITERION:
            audit.note("criteria_bad_length", f"AI 整理的驗收條件長度不合規定，不採用：{clean[:30]}", length=len(clean))
            continue
        if key(clean) in seen:
            continue
        seen.add(key(clean))
        out.append(clean)
        if len(out) >= MAX_SUGGESTED_CRITERIA:
            break
    return out


def unchecked(summary: str, branch_note: str = "") -> TaskOverlapCheck:
    return TaskOverlapCheck(
        checked=False, summary=summary, findings=[], suggested_prerequisites=[], branch_note=branch_note
    )


@dataclass
class Prepared:
    user: str
    tasks: dict[str, Task]
    chosen: tuple[str, ...] = ()
    """使用者已經指定的前置任務（AI 不用再建議）"""
    own_criteria: tuple[str, ...] = ()
    """使用者自己寫的驗收條件（AI 整理的條件不能和它們重複）"""
    has_branch: bool = False
    """有給 AI 看這個 branch 的 commit 與檔案：只有這時才採用 `suggested_criteria`"""
    branch_note: str = ""


def render_user(
    store: MemoryStore, body: AddSprintTaskInput, tasks: dict[str, Task], branch_text: str | None = None
) -> str:
    criteria = [c.strip() for c in body.acceptance_criteria if c.strip()]
    new_task = (
        f"標題：{body.title.strip()}\n"
        f"說明：{body.description.strip() or '（未填）'}\n"
        f"領域：{body.domain}\n"
        "驗收條件：\n" + ("\n".join(f"  {i + 1}. {c}" for i, c in enumerate(criteria)) or "  （未填）") + "\n"
        f"branch：{(body.branch or '').strip() or '（未指定）'}\n"
        f"已指定的前置任務：{'、'.join(i.strip() for i in body.depends_on if i.strip()) or '（無）'}"
    )
    text = block("new_task", new_task)
    if branch_text:
        text += "\n\n" + block("branch", branch_text)
    return text + "\n\n" + block("sprint_tasks", "\n".join(task_line(store, t) for t in tasks.values()))


def prepare(
    store: MemoryStore,
    sprint_id: int,
    body: AddSprintTaskInput,
    *,
    default_branch: str | None = None,
    branch_text: str | None = None,
    branch_note: str = "",
) -> Prepared | TaskOverlapCheck:
    """驗證輸入、整理要給 AI 的資料；沒有東西可以比對時直接回傳「沒有檢查」。
    `branch_text` 是讀到的 branch 內容（services/new_task_branch.py），`branch_note` 是讀不到時的說明"""
    store.find_sprint(sprint_id)
    if not body.title.strip():
        raise ApiError("請輸入標題", status=422, code="VALIDATION_ERROR")
    if body.branch and body.branch.strip():
        task_edit_flow.validate_branch_name(store, body.branch, default_branch=default_branch)
    tasks = sprint_tasks(store, sprint_id)
    if not tasks and not branch_text:
        return unchecked("這個 Sprint 還沒有其他任務可以比對。", branch_note)
    chosen = tuple(i.strip() for i in body.depends_on if i.strip())
    own = tuple(c.strip() for c in body.acceptance_criteria if c.strip())
    return Prepared(render_user(store, body, tasks, branch_text), tasks, chosen, own, bool(branch_text), branch_note)


def ask(prepared: Prepared, llm: LlmClient | None = None) -> TaskOverlapCheck:
    """請 AI 比對。AI 無法使用或失敗時回傳「沒有檢查」，不會拋錯（仍然可以新增）"""
    try:
        client = llm or get_llm()
        result = client.generate_json(system=load_prompt("task_overlap_check"), user=prepared.user, schema=LlmOverlap)
    except ApiError as exc:
        log.warning("新增任務前的重複檢查：AI 無法使用（%s）", exc.message)
        return unchecked("AI 目前無法使用，沒有檢查重複，仍然可以新增。", _note_after_failure(prepared))
    except Exception:  # noqa: BLE001 - 這只是提醒：任何錯誤都不能擋住新增
        log.exception("新增任務前的重複檢查失敗")
        return unchecked("AI 檢查失敗，沒有檢查重複，仍然可以新增。", _note_after_failure(prepared))
    findings = clean_findings(result.findings, prepared.tasks)
    prerequisites = clean_prerequisites(result.suggested_prerequisites, prepared.tasks, exclude=prepared.chosen)
    summary = " ".join(result.summary.split())[:MAX_REASON]
    if not summary:
        summary = (
            f"可能和 {'、'.join(f.task_id for f in findings)} 有關，建議先確認。"
            if findings
            else "沒有看到重複或衝突。"
        )
    criteria = clean_suggested_criteria(result.suggested_criteria, prepared.own_criteria) if prepared.has_branch else []
    note = prepared.branch_note
    if prepared.has_branch and not criteria:
        note = note or "AI 沒有整理出可以新增的驗收條件（可能和你寫的重複，或 branch 的內容還不夠）。"
    return TaskOverlapCheck(
        checked=True,
        summary=summary,
        findings=findings,
        suggested_prerequisites=prerequisites,
        suggested_criteria=criteria,
        branch_note=note,
    )


def _note_after_failure(prepared: Prepared) -> str:
    """AI 失敗時，如果原本打算依 branch 整理驗收條件，說明沒有整理成"""
    if prepared.branch_note:
        return prepared.branch_note
    return "AI 沒有成功，所以沒有依 branch 整理驗收條件。" if prepared.has_branch else ""


def check_new_task(
    store: MemoryStore,
    sprint_id: int,
    body: AddSprintTaskInput,
    llm: LlmClient | None = None,
    *,
    default_branch: str | None = None,
) -> TaskOverlapCheck:
    """prepare + ask（示範資料與測試用；正式的路由為了不持有連線，把兩步分開）"""
    prepared = prepare(store, sprint_id, body, default_branch=default_branch)
    return prepared if isinstance(prepared, TaskOverlapCheck) else ask(prepared, llm)
