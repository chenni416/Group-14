"""任務層級的 AI 流程：執行計畫建議、驗收檢查、Prompt AI 助理與 Living Prompt（資料層 ↔ AI 引擎）"""

from datetime import date

from app.ai.llm import LlmClient
from app.core.errors import ApiError
from app.repo import MemoryStore
from app.repo.memory import PromptThread, PromptVersion
from app.schemas.acceptance import AcceptanceCheck
from app.schemas.collab import ChatMessage, ExecutionPlan, PromptMeta, PromptState
from app.schemas.member import Member
from app.schemas.task import Task
from app.services import acceptance_ai, acceptance_state, chat_ai, execution_ai
from app.services.chat_ai import MAX_PROMPT_CHARS, MAX_PROMPT_LINES, trim_blank_edges
from app.services.code_context import CodeContext


def _owner_only(task: Task, member: Member, action: str) -> None:
    if member.id != task.assignee_id:
        raise ApiError(f"只有任務負責人可以{action}", status=403, code="FORBIDDEN")


# ---------- G3：執行計畫 ----------


def suggest_execution_plan(
    store: MemoryStore, task_id: str, member: Member, llm: LlmClient, today: date
) -> ExecutionPlan:
    task = store.find_task(task_id)
    if member.id != task.assignee_id and member.role != "Leader":
        raise ApiError("只有任務負責人或 Leader 可以產生執行計畫", status=403, code="FORBIDDEN")
    existing = store.plans.get(task_id)
    if existing and existing.confirmed_at:
        raise ApiError("執行計畫已確認，不能重新產生", status=409, code="CONFLICT")

    sprint = store.find_sprint(task.sprint_id)
    end = date.fromisoformat(sprint.end_date)
    start = min(max(today, date.fromisoformat(sprint.start_date)), end)
    deps = [store.tasks[d.id] for d in task.depends_on if d.id in store.tasks]
    plan = execution_ai.suggest_plan(task, deps, store.docs, start, end, llm)
    store.plans[task_id] = plan
    return plan


# ---------- G5：驗收檢查 ----------


def check_acceptance(
    store: MemoryStore, task_id: str, llm: LlmClient, code: CodeContext | None = None, code_note: str = ""
) -> AcceptanceCheck:
    task = store.find_task(task_id)
    result = acceptance_ai.check_delivery(task, llm, code, code_note)
    acceptance_state.record_ai_check(task, result)  # 結論存下來，重新整理後還在；也用來判斷之後是否過期
    return result


# ---------- Living Prompt 與 Prompt AI 助理（僅任務負責人） ----------


def build_prompt(task: Task, version: PromptVersion) -> list[str]:
    """Living Prompt：任務規格 + 這一版要完成的驗收條件 + 對話中累積的釐清結論。

    沒有指定範圍時列出全部驗收條件；指定範圍時只列出要完成的，編號維持原本的條件編號，
    並註明已經完成、不用再做的條件，避免 Coding Agent 重做"""
    if version.lines is not None:  # 負責人編輯過、或套用了 AI 建議：這一版就是這份文字
        return list(version.lines)
    total = len(task.acceptance_criteria)
    focused = version.scope is not None
    chosen = [i for i in (version.scope if version.scope is not None else range(total)) if 0 <= i < total]
    # 開頭寫明在哪個 branch 上做哪個任務（branch 名稱讓 Coding Agent 知道要在哪裡提交，任務標題用中文說明在做什麼）
    where = f" branch「{task.branch}」上" if task.branch else ""
    intro = f"你正在{where}協助完成任務 {task.id}：{task.title}"
    lines = [
        intro,
        f"任務目標：{task.description}",
        f"工作範圍：{task.scope}",
        "這次要完成的驗收條件：" if focused else "驗收條件：",
        *[f"{i + 1}. {task.acceptance_criteria[i]}" for i in chosen],
    ]
    finished = [i for i in version.done if 0 <= i < total and i not in chosen]
    if finished:
        lines.append("已經完成、不用再做：" + "、".join(f"第 {i + 1} 條" for i in finished))
    if version.additions:
        lines += ["已釐清的決定與限制：", *[f"- {a}" for a in version.additions]]
    return lines


def _prompt_state(task: Task, thread: PromptThread) -> PromptState:
    return PromptState(
        versions=[build_prompt(task, v) for v in thread.clarifications],
        current=thread.cursor,
        meta=[PromptMeta(scope=v.scope, done=v.done, edited=v.lines is not None) for v in thread.clarifications],
    )


def set_prompt_text(store: MemoryStore, task_id: str, lines: list[str], member: Member) -> PromptState:
    """負責人直接修改整份 Prompt（或套用 AI 建議的修改）：存成新版本，原本的版本保留，可以還原。
    從目前版本往後長出新版本，捨棄被還原版本之後的舊版本；內容沒有變時不會多一個版本"""
    task = store.find_task(task_id)
    _owner_only(task, member, "修改 Prompt")
    cleaned = trim_blank_edges(lines)
    if not cleaned:
        raise ApiError("Prompt 不能是空的", status=422, code="VALIDATION_ERROR")
    if len(cleaned) > MAX_PROMPT_LINES or sum(len(line) for line in cleaned) > MAX_PROMPT_CHARS:
        raise ApiError("Prompt 太長了，請精簡後再存", status=422, code="VALIDATION_ERROR")
    thread = store.thread(task_id)
    current = thread.clarifications[thread.cursor]
    if cleaned != build_prompt(task, current):
        thread.clarifications = [
            *thread.clarifications[: thread.cursor + 1],
            PromptVersion(
                additions=list(current.additions), scope=current.scope, done=list(current.done), lines=cleaned
            ),
        ]
        thread.cursor = len(thread.clarifications) - 1
    return _prompt_state(task, thread)


def generate_prompt(store: MemoryStore, task_id: str, criteria: list[int] | None, member: Member) -> PromptState:
    """依選擇的驗收條件產生新版本的 Prompt（沿用目前版本的釐清結論），並記下產生當下已完成的條件。
    從目前版本往後長出新版本，捨棄被還原版本之後的舊版本"""
    task = store.find_task(task_id)
    _owner_only(task, member, "產生 Prompt")
    total = len(task.acceptance_criteria)
    scope: list[int] | None = None
    if criteria is not None:
        chosen = sorted(set(criteria))
        if not chosen or any(not 0 <= i < total for i in chosen):
            raise ApiError("請至少選一條存在的驗收條件", status=422, code="VALIDATION_ERROR")
        scope = None if chosen == list(range(total)) else chosen
    # 已完成＝AI 最近一次檢查認為符合（沒有人工確認了）；AI 沒檢查過的條件視為還沒完成
    done = [i for i, item in enumerate(acceptance_state.normalized_items(task)) if item.ai == "met"]
    thread = store.thread(task_id)
    current = thread.clarifications[thread.cursor]
    thread.clarifications = [
        *thread.clarifications[: thread.cursor + 1],
        PromptVersion(additions=list(current.additions), scope=scope, done=done),
    ]
    thread.cursor = len(thread.clarifications) - 1
    return _prompt_state(task, thread)


def get_prompt(store: MemoryStore, task_id: str, member: Member) -> PromptState:
    task = store.find_task(task_id)
    _owner_only(task, member, "查看 Prompt")
    return _prompt_state(task, store.thread(task_id))


def set_prompt_version(store: MemoryStore, task_id: str, version: int, member: Member) -> PromptState:
    task = store.find_task(task_id)
    _owner_only(task, member, "切換 Prompt 版本")
    thread = store.thread(task_id)
    thread.cursor = max(0, min(len(thread.clarifications) - 1, version))
    return _prompt_state(task, thread)


def _ensure_greeting(store: MemoryStore, task: Task) -> PromptThread:
    thread = store.thread(task.id)
    if not thread.chat:
        thread.chat.append(
            ChatMessage(
                id="greeting",
                role="assistant",
                text=(
                    f"我已讀取 {task.id} 的規格與 {len(store.docs)} 份專案文件。"
                    "有任何需要釐清的地方都可以直接問，不用重打背景；我會把結論更新到左側的 Prompt。"
                ),
            )
        )
    return thread


def get_chat(store: MemoryStore, task_id: str, member: Member) -> list[ChatMessage]:
    task = store.find_task(task_id)
    _owner_only(task, member, "查看對話紀錄")
    return _ensure_greeting(store, task).chat


def ask(store: MemoryStore, task_id: str, question: str, member: Member, llm: LlmClient) -> ChatMessage:
    task = store.find_task(task_id)
    _owner_only(task, member, "使用 Prompt AI 助理")
    thread = _ensure_greeting(store, task)
    current = build_prompt(task, thread.clarifications[thread.cursor])
    # 失敗時不會留下半截對話。AI 如果建議修改 Prompt，回覆裡帶著新版整份 Prompt，
    # 由負責人看過差異後決定要不要套用，不會自動改
    reply = chat_ai.ask(task, question, store.docs, thread.chat, llm, current_prompt=current)
    thread.chat.append(ChatMessage(id=f"m-{len(thread.chat)}-u", role="user", text=question.strip()))
    thread.chat.append(reply)
    return reply
