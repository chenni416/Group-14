"""task_acceptance_items：每個任務、每一條驗收條件的目前狀態（成員的勾選＋AI 最近一次的判斷）。

- 一列對應一條驗收條件，用位置（position，0 起算）對應 tasks.acceptance_criteria 的順序
- checked、checked_by_member_id、checked_at：成員的勾選（任何專案成員都可以勾），記錄最後是誰、何時勾的；
  只是「我確認這條做到了」的標記，不改變任務狀態
- AI 判斷：最近一次「請 AI 幫我看」的結果與當時 PR 的 commit（ai_commit_sha），
  PR 之後出現新的 commit 時，用它判斷 AI 的結果是不是已經過期
- 驗收條件被修改後要怎麼對應（穩定 id、版本）是之後「Leader 修改驗收條件」的事，這裡先用位置
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, Text, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class TaskAcceptanceItem(Base):
    __tablename__ = "task_acceptance_items"

    task_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    """第幾條驗收條件（0 起算）"""

    checked: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    checked_by_member_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("members.id", ondelete="SET NULL"))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    ai_verdict: Mapped[str | None] = mapped_column(Text)
    """met／unclear／mismatch；還沒檢查過為 null"""
    ai_reason: Mapped[str] = mapped_column(Text, server_default="")
    """AI 給的一句理由"""
    ai_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_commit_sha: Mapped[str | None] = mapped_column(Text)
    """AI 檢查時 PR 的 head commit"""
    ai_ref: Mapped[str | None] = mapped_column(Text)
    """AI 判斷時引用的「檔案:行號」"""
    ai_prev_verdict: Mapped[str | None] = mapped_column(Text)
    """重新判斷之前的結論，用來標示「比上次差」"""

    ai_added: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    """這條驗收條件是新 branch 的 AI 檢查加的（畫面標示「AI 新增」）。
    這種條件還沒有 AI 驗收判斷，所以 ai_verdict 可以是 null"""

    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("position >= 0", name="position"),
        CheckConstraint("ai_verdict IN ('met', 'unclear', 'mismatch')", name="ai_verdict"),
        CheckConstraint("ai_prev_verdict IN ('met', 'unclear', 'mismatch')", name="ai_prev_verdict"),
    )
