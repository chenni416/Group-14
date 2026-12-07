"""GitHub webhook：記錄事件（規格見 docs/github.md 3.8、9.1）。

每次通知先寫入 github_webhook_events 再處理：
- 以 X-GitHub-Delivery 為主鍵，GitHub 重送同一個通知時不會重複處理
- 會影響任務的事件（HANDLED_EVENTS）記為 received，等待處理；其他事件（例如設定 webhook 時的 ping）記為 ignored
"""

from typing import Any, Literal

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import GithubWebhookEvent

HANDLED_EVENTS = frozenset({"push", "pull_request", "pull_request_review", "check_run"})
"""會觸發同步的事件；GitHub App 的 Subscribe to events 也要勾選這幾個"""


def _id(payload: dict[str, Any], key: str) -> int | None:
    value = payload.get(key)
    return value.get("id") if isinstance(value, dict) and isinstance(value.get("id"), int) else None


def record(
    db: Session, delivery_id: str, event: str, payload: dict[str, Any]
) -> Literal["received", "ignored", "duplicate"]:
    """寫入事件並 commit，回傳 received、ignored；同一個 delivery 已經收過時回傳 duplicate"""
    status: Literal["received", "ignored"] = "received" if event in HANDLED_EVENTS else "ignored"
    action = payload.get("action")
    inserted = db.execute(
        insert(GithubWebhookEvent)
        .values(
            delivery_id=delivery_id,
            event=event,
            action=action if isinstance(action, str) else None,
            installation_id=_id(payload, "installation"),
            repo_id=_id(payload, "repository"),
            payload=payload,
            status=status,
        )
        .on_conflict_do_nothing(index_elements=["delivery_id"])
        .returning(GithubWebhookEvent.delivery_id)
    ).scalar()
    db.commit()
    return status if inserted else "duplicate"
