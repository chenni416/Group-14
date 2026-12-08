"""task_carry_remove: 上輪未完成任務可以決定「移除」（啟動 Sprint 時刪除）

Revision ID: f7a2c4d9e1b6
Revises: e5c91a27b3d8
Create Date: 2026-12-07 10:00:00.000000

只新增有預設值的欄位，不改既有的欄位（舊版程式碼仍然能正常運作）。
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f7a2c4d9e1b6"
down_revision: str | None = "e5c91a27b3d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("carry_remove", sa.Boolean(), server_default=sa.text("false"), nullable=False))


def downgrade() -> None:
    op.drop_column("tasks", "carry_remove")
