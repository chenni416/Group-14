"""task_acceptance_items: 每條驗收條件的勾選與 AI 判斷

Revision ID: c2a7d41e9b15
Revises: bca953c0d611
Create Date: 2026-12-03 10:00:00.000000

只新增資料表，不改既有的資料表與欄位（舊版程式碼仍然能正常運作）。
先前版本把勾選存在 tasks.delivery 的 JSON（acTicks）裡，這裡把已經勾選的搬進新資料表。
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c2a7d41e9b15"
down_revision: str | None = "bca953c0d611"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# 搬移：先前存在 delivery JSON（acTicks）的勾選，只搬已經勾選的
BACKFILL_SQL = """
        INSERT INTO task_acceptance_items (task_id, position, checked, checked_by_member_id, checked_at)
        SELECT t.id,
               (e.ord - 1)::int,
               true,
               m.id,
               NULLIF(e.tick->>'at', '')::timestamptz
        FROM tasks t
        CROSS JOIN LATERAL jsonb_array_elements(t.delivery->'acTicks') WITH ORDINALITY AS e(tick, ord)
        LEFT JOIN members m ON m.id::text = e.tick->>'byId'
        WHERE jsonb_typeof(t.delivery->'acTicks') = 'array'
          AND (e.tick->>'checked')::boolean IS TRUE
          AND (e.ord - 1) < COALESCE(array_length(t.acceptance_criteria, 1), 0)
        """


def upgrade() -> None:
    op.create_table(
        "task_acceptance_items",
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("checked", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("checked_by_member_id", sa.Uuid(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ai_verdict", sa.Text(), nullable=True),
        sa.Column("ai_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("ai_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ai_commit_sha", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("position >= 0", name=op.f("ck_task_acceptance_items_position")),
        sa.CheckConstraint(
            "ai_verdict IN ('met', 'unclear', 'mismatch')", name=op.f("ck_task_acceptance_items_ai_verdict")
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], name=op.f("fk_task_acceptance_items_task_id_tasks"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["checked_by_member_id"],
            ["members.id"],
            name=op.f("fk_task_acceptance_items_checked_by_member_id_members"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("task_id", "position", name=op.f("pk_task_acceptance_items")),
    )
    op.execute(BACKFILL_SQL)


def downgrade() -> None:
    op.drop_table("task_acceptance_items")
