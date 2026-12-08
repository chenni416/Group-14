"""資料庫測試共用：任務狀態現在只由 GitHub 同步決定，沒有 API 可以改，測試直接改資料列來模擬"""

from datetime import UTC, datetime

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import Task as TaskRow


def force_state(db: Session, code: str, state: str, *, merged: bool = False) -> None:
    """把任務直接設成某個狀態（相當於 GitHub 同步的結果）；merged=True 時一併記錄 PR 合併完成"""
    values: dict = {"state": state}
    if merged:
        values.update(completed_at=datetime.now(UTC), completion_source="github_merge")
    db.execute(update(TaskRow).where(TaskRow.code == code).values(**values))
    db.flush()
