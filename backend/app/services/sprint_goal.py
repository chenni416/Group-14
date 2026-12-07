"""S-251：Sprint Goal 沒有填寫時，由 AI 依本輪的 Story 與 Task 產生一句，並寫回 Sprint。

規則：
- 只在 Sprint Goal 是空白時產生，已經填寫（Leader 手動填寫或先前產生）的不覆蓋
- 本輪的 Task 太少時不呼叫 AI：輸入太少，產生的句子會很空泛，改請 Leader 手動填寫
- AI 呼叫失敗或回覆格式不對時，Sprint Goal 保持空白並回傳錯誤（呼叫端用 ProjectStore，
  發生錯誤時整個請求不寫回資料庫）

呼叫時機：前端在核准規劃（planning.submitPlan）之後，若 Sprint Goal 是空白就呼叫一次；
失敗時 Leader 可以在 Sprint 總覽重新產生或手動填寫。
"""

import re

from app.ai import audit
from app.ai.llm import LlmClient
from app.ai.prompts import load_prompt
from app.ai.schemas import LlmSprintGoal
from app.core.errors import ApiError
from app.repo.memory import MemoryStore
from app.schemas.sprint import Sprint
from app.schemas.task import Task
from app.services._render import block

MIN_TASKS = 2
"""本輪至少要有幾張 Task 才呼叫 AI（少於這個數量時輸入太少，句子會很空泛）"""
MAX_GOAL_CHARS = 80
"""提示詞要求 50 字以內；超過這個長度視為格式不對"""

_QUOTES = "「」『』\"'“”"


def _work(store: MemoryStore, sprint_id: int) -> list[Task]:
    """本輪要做的 Task（延後的不算）"""
    return [t for t in store.sprint_tasks(sprint_id) if t.state != "DEFERRED"]


def stories_and_tasks_text(tasks: list[Task]) -> str:
    """依 Story 分組：`Story：標題` 下列出 `- 編號 標題（領域，點數 點）`"""
    groups: dict[str, list[Task]] = {}
    for t in tasks:
        groups.setdefault(t.story.strip() or "（未分 Story）", []).append(t)
    return "\n\n".join(
        f"Story：{story}\n" + "\n".join(f"- {t.id} {t.title}（{t.domain}，{t.story_points} 點）" for t in items)
        for story, items in groups.items()
    )


def clean_goal(text: str) -> str:
    """整理模型的回覆：合併成一行、去掉引號、開頭的「Sprint Goal：」與結尾的句號"""
    goal = re.sub(r"\s+", " ", text).strip()
    goal = re.sub(r"^(sprint\s*goal|目標)\s*[:：]\s*", "", goal, flags=re.IGNORECASE)
    return goal.strip(_QUOTES).rstrip("。.").strip(_QUOTES).strip()


def generate(store: MemoryStore, sprint_id: int, llm: LlmClient) -> Sprint:
    sprint = store.find_sprint(sprint_id)
    if sprint.goal.strip():
        raise ApiError("Sprint Goal 已經填寫，不會由 AI 覆蓋", status=409, code="GOAL_ALREADY_SET")
    tasks = _work(store, sprint_id)
    if len(tasks) < MIN_TASKS:
        audit.note(
            "goal_insufficient_input", f"Sprint {sprint_id} 只有 {len(tasks)} 張 Task，不呼叫 AI", tasks=len(tasks)
        )
        raise ApiError(
            f"本輪只有 {len(tasks)} 張 Task，內容太少，AI 產生的 Sprint Goal 會很空泛，請直接手動填寫",
            status=422,
            code="AI_INSUFFICIENT_INPUT",
        )
    result = llm.generate_json(
        system=load_prompt("sprint_goal"),
        user=block("project_goal", store.project_goal)
        + "\n\n"
        + block("sprint", f"{sprint.name}（{sprint.start_date} ～ {sprint.end_date}）")
        + "\n\n"
        + block("stories_and_tasks", stories_and_tasks_text(tasks)),
        schema=LlmSprintGoal,
    )
    goal = clean_goal(result.goal)
    if not goal or len(goal) > MAX_GOAL_CHARS:
        audit.note("goal_bad_output", f"AI 回傳的 Sprint Goal 不可用：{result.goal!r}", raw=result.goal)
        raise ApiError("AI 回傳的 Sprint Goal 格式不正確，請重試或手動填寫", status=502, code="AI_BAD_OUTPUT")
    sprint.goal = goal
    return sprint
