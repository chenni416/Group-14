"""github_branch_checks：同步時發現「沒有對應任務」的 branch，以及 AI 對它做的檢查結果。

規格見 docs/github.md 的「新 branch 的 AI 檢查」。branch 名稱符合 `feat/S221-xxx` 的會直接對應任務；
名稱對不上的（成員自己開的 branch）以前會被忽略，現在每個 branch 記錄一筆，讓 AI 判斷它是：
- same_as_task：就是某個既有任務的工作（是自己的任務時，把任務的 branch 設成這個 branch，之後照常追蹤）
- new_scope：任務以外的新增範圍（新的驗收條件加到作者自己最相關的任務，標示「AI 新增」）
- conflict：和別人的任務重複或衝突（只提醒相關的人，不改任何任務）
每個 branch 只自動檢查一次（head_sha 記錄當時的 commit）；失敗最多重試 attempts 次，成員也可以手動重新檢查。
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

STATUSES = (
    "pending",
    "linked",
    "criteria_added",
    "conflict",
    "needs_attention",
    "unassigned",
    "failed",
    "unclear",
    "task_created",
)


class GithubBranchCheck(Base):
    __tablename__ = "github_branch_checks"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=func.gen_random_uuid())
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"))
    repo_id: Mapped[int] = mapped_column(BigInteger)
    branch: Mapped[str] = mapped_column(Text)
    head_sha: Mapped[str] = mapped_column(Text)
    """發現時 branch 最新的 commit；每個 branch 只自動檢查一次"""
    author_login: Mapped[str | None] = mapped_column(Text)
    """branch 作者的 GitHub 帳號（PR 作者，沒有 PR 時取 commit 最多的作者）"""
    author_member_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("members.id", ondelete="SET NULL"))
    """對應到的專案成員；找不到時為空"""
    pr_number: Mapped[int | None] = mapped_column(Integer)
    pr_title: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    matched_task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("tasks.id", ondelete="SET NULL"))
    """same_as_task 對應的任務、new_scope 加了條件的任務"""
    added_criteria: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    """這次加進任務的驗收條件"""
    conflict_task_ids: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    """衝突或重複的任務編號（例如 S-221）"""
    ai_verdict: Mapped[str | None] = mapped_column(Text)
    """AI 原本的判斷（same_as_task、new_scope、conflict、unclear）；status 是程式依規則處理後的結果"""
    reason: Mapped[str] = mapped_column(Text, server_default="")
    """給成員看的說明：AI 的理由，或程式為什麼沒有套用（例如那是別人的任務）"""
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    """AI 呼叫失敗的次數"""
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("repo_id", "branch", name="uq_github_branch_checks_repo_id_branch"),
        CheckConstraint(
            "status IN ('pending', 'linked', 'criteria_added', 'conflict', 'needs_attention', "
            "'unassigned', 'failed', 'unclear', 'task_created')",
            name="status",
        ),
        Index("ix_github_branch_checks_project_id_created_at", "project_id", text("created_at DESC")),
    )
