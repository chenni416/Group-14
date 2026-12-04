"""驗收條件的修改與建議。對應 frontend/src/types/criteria.ts"""

from typing import Literal

from app.schemas.base import ApiModel

CriteriaOp = Literal["replace", "add", "remove"]
CriteriaChangeKind = Literal["edit", "suggestion"]
CriteriaChangeStatus = Literal["pending", "applied", "declined"]


class CriteriaChange(ApiModel):
    id: str
    task_id: str
    kind: CriteriaChangeKind
    """edit＝Leader 直接修改；suggestion＝負責人或審查者的建議"""
    op: CriteriaOp
    position: int | None = None
    """replace、remove 的是第幾條（0 起算）；add 為 null"""
    old_text: str = ""
    new_text: str = ""
    reason: str
    status: CriteriaChangeStatus
    requested_by: str
    decided_by: str | None = None
    decided_note: str = ""
    created_at: str
    decided_at: str | None = None
    revision: int | None = None
    """生效時的修改次數（每個任務各自計算）；pending 與 declined 為 null"""


class CriteriaChangeInput(ApiModel):
    op: CriteriaOp
    position: int | None = None
    text: str = ""
    """replace、add 的新內容"""
    reason: str
    """為什麼要改（一定要寫）：留在紀錄裡，也會通知相關的人"""


class DecideCriteriaChangeInput(ApiModel):
    accept: bool
    note: str = ""
