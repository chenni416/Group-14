"""task_criteria_changes：驗收條件的修改紀錄與修改建議。

驗收條件在核准派工之後，只有 Leader 可以直接修改（立刻生效）；其他人（負責人、審查者）
只能「建議修改」，等 Leader 接受或婉拒。每一次都留下紀錄：誰、什麼時候、改了什麼、為什麼，
作為稽核紀錄，也讓負責人與審查者知道條件變過。
- kind：edit＝Leader 直接修改；suggestion＝成員的建議
- status：pending＝等 Leader 決定；applied＝已生效；declined＝已婉拒
- revision：每次生效就加 1（每個任務各自計算），pending 與 declined 為 NULL
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class TaskCriteriaChange(Base):
    __tablename__ = "task_criteria_changes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=func.gen_random_uuid())
    task_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tasks.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    op: Mapped[str] = mapped_column(Text)
    """replace（改寫一條）、add（新增一條）、remove（刪除一條）"""
    position: Mapped[int | None] = mapped_column(Integer)
    """replace、remove 的是第幾條（0 起算）；add 為 NULL"""
    old_text: Mapped[str] = mapped_column(Text, server_default="")
    """修改前的內容（add 為空）；套用建議時用它確認那一條沒有在這之間被改過"""
    new_text: Mapped[str] = mapped_column(Text, server_default="")
    """修改後的內容（remove 為空）"""
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    requested_by_member_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("members.id", ondelete="SET NULL")
    )
    decided_by_member_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("members.id", ondelete="SET NULL"))
    decided_note: Mapped[str] = mapped_column(Text, server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revision: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        CheckConstraint("kind IN ('edit', 'suggestion')", name="kind"),
        CheckConstraint("op IN ('replace', 'add', 'remove')", name="op"),
        CheckConstraint("status IN ('pending', 'applied', 'declined')", name="status"),
        Index("ix_task_criteria_changes_task_id_created_at", "task_id", "created_at"),
    )
