"""最新動態（Dashboard），對應前端 types/activity.ts"""

from typing import Literal

from app.schemas.base import ApiModel

ActivityType = Literal["done", "pr", "review", "claim"]


class Activity(ApiModel):
    id: str
    """同一件事每次回傳都一樣（例如 done-<任務 id>），前端當 key 用"""
    member_id: str | None
    """做這件事的專案成員；PR 作者不是專案成員時為 None，名字放在 actor_name"""
    actor_name: str
    type: ActivityType
    task_id: str
    """任務編號（例如 S-101）；PR 沒有對應任務時為空字串"""
    text: str
    at: str
    """發生時間（ISO 8601）"""
