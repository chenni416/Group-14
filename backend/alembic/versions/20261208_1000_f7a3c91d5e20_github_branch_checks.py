"""github_branch_checks: 沒有對應任務的 branch 與 AI 檢查結果

Revision ID: f7a3c91d5e20
Revises: f7a2c4d9e1b6
Create Date: 2026-12-08 10:00:00.000000

新增一張資料表，並在 task_acceptance_items 新增一個有預設值的欄位 ai_added（標示「AI 新增」的驗收條件）。
不改、不刪既有的欄位，舊版程式碼仍然能正常運作。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f7a3c91d5e20"
down_revision: str | None = "f7a2c4d9e1b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "github_branch_checks",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("repo_id", sa.BigInteger(), nullable=False),
        sa.Column("branch", sa.Text(), nullable=False),
        sa.Column("head_sha", sa.Text(), nullable=False),
        sa.Column("author_login", sa.Text(), nullable=True),
        sa.Column("author_member_id", sa.Uuid(), nullable=True),
        sa.Column("pr_number", sa.Integer(), nullable=True),
        sa.Column("pr_title", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("matched_task_id", sa.Uuid(), nullable=True),
        sa.Column(
            "added_criteria",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "conflict_task_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("ai_verdict", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'linked', 'criteria_added', 'conflict', 'needs_attention', "
            "'unassigned', 'failed', 'unclear', 'task_created')",
            name=op.f("ck_github_branch_checks_status"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_github_branch_checks_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["author_member_id"],
            ["members.id"],
            name=op.f("fk_github_branch_checks_author_member_id_members"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["matched_task_id"],
            ["tasks.id"],
            name=op.f("fk_github_branch_checks_matched_task_id_tasks"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_github_branch_checks")),
        sa.UniqueConstraint("repo_id", "branch", name="uq_github_branch_checks_repo_id_branch"),
    )
    op.create_index(
        "ix_github_branch_checks_project_id_created_at",
        "github_branch_checks",
        ["project_id", sa.literal_column("created_at DESC")],
        unique=False,
    )
    op.add_column(
        "task_acceptance_items", sa.Column("ai_added", sa.Boolean(), server_default=sa.text("false"), nullable=False)
    )


def downgrade() -> None:
    op.drop_column("task_acceptance_items", "ai_added")
    op.drop_index("ix_github_branch_checks_project_id_created_at", table_name="github_branch_checks")
    op.drop_table("github_branch_checks")
