"""Prompt AI 助理：依任務規格與專案文件回答，並建議可加入 Living Prompt 的指令"""

from uuid import uuid4

from app.ai import audit
from app.ai.context import DocSnippet
from app.ai.llm import LlmClient
from app.ai.prompts import load_prompt
from app.ai.schemas import LlmChat
from app.core.errors import ApiError
from app.schemas.collab import ChatMessage
from app.schemas.task import Task
from app.services._render import block, task_text
from app.services._secrets import find_secrets, mask
from app.services.execution_ai import docs_text

HISTORY_TURNS = 6
MAX_PROMPT_LINES = 200
MAX_PROMPT_CHARS = 20_000
"""整份 Prompt 的大小上限（負責人自己編輯與 AI 建議的修改都適用）"""


def trim_blank_edges(lines: list[str]) -> list[str]:
    cleaned = [line.rstrip() for line in lines]
    while cleaned and not cleaned[0].strip():
        cleaned.pop(0)
    while cleaned and not cleaned[-1].strip():
        cleaned.pop()
    return cleaned


def ask(
    task: Task,
    question: str,
    docs: list[DocSnippet],
    history: list[ChatMessage],
    llm: LlmClient,
    current_prompt: list[str] | None = None,
) -> ChatMessage:
    q = question.strip()
    if not q:
        raise ApiError("請輸入問題")
    recent = "\n".join(f"{'成員' if m.role == 'user' else '助理'}：{m.text}" for m in history[-HISTORY_TURNS * 2 :])
    user = block("task", task_text(task)) + "\n\n" + block("project_docs", docs_text(docs))
    if current_prompt is not None:
        user += "\n\n" + block("current_prompt", "\n".join(current_prompt))
    user += "\n\n" + block("conversation_history", recent) + "\n\n" + block("question", q)
    result = llm.generate_json(system=load_prompt("context_chat"), user=user, schema=LlmChat)
    known = {d.name for d in docs}
    sources = [s for s in dict.fromkeys(result.sources) if s in known]  # 只保留真的提供過的文件
    fake_sources = [s for s in dict.fromkeys(result.sources) if s not in known]
    if fake_sources:
        audit.note("drop_unknown_sources", f"捨棄沒有提供過的文件名稱：{fake_sources}", dropped=fake_sources)
    # [v0.3.2 修改] 回答中若仍出現金鑰值，由程式遮蔽（C15，R7）
    secrets = find_secrets(d.text for d in docs)
    answer = mask(result.answer.strip(), secrets)
    revision = _revision(result.revised_prompt, current_prompt, secrets)
    if answer != result.answer.strip():
        audit.note("mask_secret", "回答中出現金鑰值，已遮蔽")
    return ChatMessage(
        id=f"m-{uuid4().hex[:8]}",
        role="assistant",
        text=answer,
        sources=sources or None,
        prompt_revision=revision,
    )


def _revision(proposed: list[str] | None, current: list[str] | None, secrets: set[str]) -> list[str] | None:
    """AI 建議的新版整份 Prompt：整理格式、遮蔽金鑰，沒有真的改動、太大或沒有現在的 Prompt 可比較時不採用"""
    if proposed is None or current is None:
        return None
    lines = trim_blank_edges([mask(line, secrets) for line in proposed])
    if not lines or lines == current:
        return None
    if len(lines) > MAX_PROMPT_LINES or sum(len(line) for line in lines) > MAX_PROMPT_CHARS:
        audit.note("drop_oversized_revision", "AI 建議的 Prompt 太長，不採用", lines=len(lines))
        return None
    return lines
