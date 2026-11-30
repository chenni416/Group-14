"""github_commits：任務 branch 上的 commit。

規格見 docs/github.md 3.7。同步時讀取每個任務 branch 相對於預設 branch 多出的 commit（compare），
用來判斷任務是否開始開發（TODO → IN_PROGRESS），並在「交付與驗收」列出這個 branch 的 commit。
同一個 commit 可能出現在多個 branch（例如從另一個任務 branch 切出來），所以唯一鍵包含 branch。
"""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, Text, UniqueConstraint, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class GithubCommit(Base):
    __tablename__ = "github_commits"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=func.gen_random_uuid())
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"))
    repo_id: Mapped[int] = mapped_column(BigInteger)
    sha: Mapped[str] = mapped_column(Text)
    """commit SHA"""
    branch: Mapped[str] = mapped_column(Text)
    """所在的任務 branch，例如 feat/S221-planning-split"""
    message: Mapped[str] = mapped_column(Text)
    """commit 訊息第一行"""
    author_login: Mapped[str | None] = mapped_column(Text)
    """GitHub 帳號；作者沒有綁定 GitHub 時為空"""
    author_name: Mapped[str] = mapped_column(Text)
    """git 設定的作者名稱"""
    author_github_id: Mapped[int | None] = mapped_column(BigInteger)
    """對應 members.github_id"""
    url: Mapped[str] = mapped_column(Text)
    pull_request_number: Mapped[int | None] = mapped_column(Integer)
    """由 PR 合併產生時記錄"""
    task_code: Mapped[str | None] = mapped_column(Text)
    """從 branch 名稱解析的任務編號，例如 S-221"""
    task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("tasks.id", ondelete="CASCADE", use_alter=True))
    """對應的任務；任務刪除時一起刪除"""
    committed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("repo_id", "branch", "sha", name="uq_github_commits_repo_id_branch_sha"),
        # 依專案列出最近的 commit（新的在前）
        Index("ix_github_commits_project_id_committed_at", "project_id", text("committed_at DESC")),
        # 「交付與驗收」依任務列出 commit
        Index("ix_github_commits_task_id_committed_at", "task_id", text("committed_at DESC")),
    )
