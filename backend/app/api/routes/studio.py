"""Prompt 與對話 API，對應前端 contracts.ts 的 studio。

前端 mock 實作（規則可直接當規格移植）：
- frontend/src/services/mock/tasks.ts
- frontend/src/mocks/handlers/prompt.ts
- frontend/src/mocks/handlers/chat.ts

各端點是否已實作、資料來源（資料庫或記憶體）與是否需要登入，見 docs/api-status.md（由 scripts/route_status.py 產生）。
"""

from fastapi import APIRouter

from app.ai.llm import Llm
from app.api.deps import ProjectStore
from app.core.auth import CurrentMember
from app.schemas.collab import (
    AskBody,
    ChatMessage,
    GeneratePromptBody,
    PromptState,
    PromptVersionBody,
    SetPromptTextBody,
)
from app.services import task_flow

router = APIRouter(tags=["Prompt 與對話"])


@router.get(
    "/tasks/{task_id}/prompt",
    operation_id="studio.getPrompt",
    summary="Living Prompt（僅任務負責人）",
    response_model=PromptState,
)
async def get_prompt(task_id: str, store: ProjectStore, me: CurrentMember) -> PromptState:
    return task_flow.get_prompt(store, task_id, me)


@router.put(
    "/tasks/{task_id}/prompt/current",
    operation_id="studio.setPromptVersion",
    summary="切換 Prompt 版本（僅任務負責人）",
    response_model=PromptState,
)
async def set_prompt_version(
    task_id: str, body: PromptVersionBody, store: ProjectStore, me: CurrentMember
) -> PromptState:
    return task_flow.set_prompt_version(store, task_id, body.version, me)


@router.put(
    "/tasks/{task_id}/prompt/text",
    operation_id="studio.setPromptText",
    summary="修改整份 Prompt，存成新版本（僅任務負責人）",
    response_model=PromptState,
)
def set_prompt_text(task_id: str, body: SetPromptTextBody, store: ProjectStore, me: CurrentMember) -> PromptState:
    return task_flow.set_prompt_text(store, task_id, body.lines, me)


@router.post(
    "/tasks/{task_id}/prompt/generate",
    operation_id="studio.generatePrompt",
    summary="依選擇的驗收條件產生新版本的 Prompt（僅任務負責人）",
    response_model=PromptState,
)
def generate_prompt(task_id: str, body: GeneratePromptBody, store: ProjectStore, me: CurrentMember) -> PromptState:
    return task_flow.generate_prompt(store, task_id, body.criteria, me)


@router.get(
    "/tasks/{task_id}/chat",
    operation_id="studio.getChat",
    summary="Prompt AI 助理對話紀錄（僅任務負責人）",
    response_model=list[ChatMessage],
)
async def get_chat(task_id: str, store: ProjectStore, me: CurrentMember) -> list[ChatMessage]:
    return task_flow.get_chat(store, task_id, me)


@router.post(
    "/tasks/{task_id}/chat",
    operation_id="studio.ask",
    summary="詢問 Prompt AI 助理（僅任務負責人）",
    response_model=ChatMessage,
)
def ask(task_id: str, body: AskBody, store: ProjectStore, me: CurrentMember, llm: Llm) -> ChatMessage:
    return task_flow.ask(store, task_id, body.question, me, llm)
