"""github sync: commits per task branch, PR body and changed file paths

Revision ID: bca953c0d611
Revises: 932fcf383a8a
Create Date: 2026-11-30 14:00:00.000000

github_commits 原本只打算快取預設 branch 的 commit；改為記錄任務 branch 的 commit：
- 唯一鍵加上 branch（同一個 commit 可能出現在多個任務 branch）
- 新增 task_id，「交付與驗收」依任務列出 commit
github_pull_requests 新增 body 與 changed_file_paths，給 AI 驗收檢查當作 PR 摘要與變更檔案。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "bca953c0d611"
down_revision: str | None = "932fcf383a8a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("github_commits", sa.Column("task_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_github_commits_task_id_tasks"), "github_commits", "tasks", ["task_id"], ["id"], ondelete="CASCADE"
    )
    op.create_index(
        "ix_github_commits_task_id_committed_at",
        "github_commits",
        ["task_id", sa.literal_column("committed_at DESC")],
        unique=False,
    )
    op.drop_constraint("uq_github_commits_repo_id_sha", "github_commits", type_="unique")
    op.create_unique_constraint("uq_github_commits_repo_id_branch_sha", "github_commits", ["repo_id", "branch", "sha"])

    op.add_column("github_pull_requests", sa.Column("body", sa.Text(), server_default="", nullable=False))
    op.add_column(
        "github_pull_requests",
        sa.Column("changed_file_paths", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("github_pull_requests", "changed_file_paths")
    op.drop_column("github_pull_requests", "body")

    # 退回舊的唯一鍵前，同一個 commit 只能留一筆
    op.execute(
        "DELETE FROM github_commits a USING github_commits b "
        "WHERE a.repo_id = b.repo_id AND a.sha = b.sha AND a.id > b.id"
    )
    op.drop_constraint("uq_github_commits_repo_id_branch_sha", "github_commits", type_="unique")
    op.create_unique_constraint("uq_github_commits_repo_id_sha", "github_commits", ["repo_id", "sha"])
    op.drop_index("ix_github_commits_task_id_committed_at", table_name="github_commits")
    op.drop_constraint(op.f("fk_github_commits_task_id_tasks"), "github_commits", type_="foreignkey")
    op.drop_column("github_commits", "task_id")
