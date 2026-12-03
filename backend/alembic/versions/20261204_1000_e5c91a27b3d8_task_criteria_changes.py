"""task_criteria_changes: 驗收條件的修改紀錄與修改建議

Revision ID: e5c91a27b3d8
Revises: d3b8e52f7a64
Create Date: 2026-12-04 10:00:00.000000

只新增資料表，不改既有的資料表與欄位（舊版程式碼仍然能正常運作）。
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e5c91a27b3d8"
down_revision: str | None = "d3b8e52f7a64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_criteria_changes",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("op", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=True),
        sa.Column("old_text", sa.Text(), server_default="", nullable=False),
        sa.Column("new_text", sa.Text(), server_default="", nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("requested_by_member_id", sa.Uuid(), nullable=True),
        sa.Column("decided_by_member_id", sa.Uuid(), nullable=True),
        sa.Column("decided_note", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=True),
        sa.CheckConstraint("kind IN ('edit', 'suggestion')", name=op.f("ck_task_criteria_changes_kind")),
        sa.CheckConstraint("op IN ('replace', 'add', 'remove')", name=op.f("ck_task_criteria_changes_op")),
        sa.CheckConstraint(
            "status IN ('pending', 'applied', 'declined')", name=op.f("ck_task_criteria_changes_status")
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], name=op.f("fk_task_criteria_changes_task_id_tasks"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_member_id"],
            ["members.id"],
            name=op.f("fk_task_criteria_changes_requested_by_member_id_members"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by_member_id"],
            ["members.id"],
            name=op.f("fk_task_criteria_changes_decided_by_member_id_members"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_task_criteria_changes")),
    )
    op.create_index(
        "ix_task_criteria_changes_task_id_created_at", "task_criteria_changes", ["task_id", "created_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_task_criteria_changes_task_id_created_at", table_name="task_criteria_changes")
    op.drop_table("task_criteria_changes")
