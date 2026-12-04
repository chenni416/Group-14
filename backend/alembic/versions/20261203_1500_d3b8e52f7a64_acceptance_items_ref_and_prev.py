"""task_acceptance_items: AI 引用的程式碼位置與上一次的判斷

Revision ID: d3b8e52f7a64
Revises: c2a7d41e9b15
Create Date: 2026-12-03 15:00:00.000000

只新增欄位（皆可為空），舊資料與舊版程式碼不受影響：
- ai_ref：AI 判斷時引用的「檔案:行號」，畫面上可以點到 GitHub 對應的那一行
- ai_prev_verdict：重新判斷之前的結論，用來標示「比上次差」（原本符合、現在可能不符）
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d3b8e52f7a64"
down_revision: str | None = "c2a7d41e9b15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("task_acceptance_items", sa.Column("ai_ref", sa.Text(), nullable=True))
    op.add_column("task_acceptance_items", sa.Column("ai_prev_verdict", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_task_acceptance_items_ai_prev_verdict"),
        "task_acceptance_items",
        "ai_prev_verdict IN ('met', 'unclear', 'mismatch')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_task_acceptance_items_ai_prev_verdict"), "task_acceptance_items", type_="check")
    op.drop_column("task_acceptance_items", "ai_prev_verdict")
    op.drop_column("task_acceptance_items", "ai_ref")
