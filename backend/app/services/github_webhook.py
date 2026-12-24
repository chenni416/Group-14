"""GitHub webhook：記錄事件，並在背景同步對應的專案（規格見 docs/github.md 3.8、9.1）。

1. record：每次通知先寫入 github_webhook_events
   - 以 X-GitHub-Delivery 為主鍵，GitHub 重送同一個通知時不會重複處理
   - 會影響任務的事件（HANDLED_EVENTS）記為 received，等待處理；其他事件（例如設定 webhook 時的 ping）記為 ignored
2. process：回應 GitHub 之後在背景執行（GitHub 等超過 10 秒就當作失敗）
   - 以事件的 installation 與 repo 找出已連結的專案；找不到 → ignored
   - 每個專案執行一次完整同步（github_sync.sync_project，和補救用的 POST /github/sync 同一套規則）。
     同步可以重複執行、結果不變，所以不必依事件種類分別處理；專案的鎖讓同一專案的事件依序進行
   - 全部成功 → processed；任何一個專案失敗 → failed，原因寫在 error（該專案的變更不寫入）
   - 同步發現 PR 有新 commit 的任務，接著重新判定驗收條件（auto_check，S112；事件狀態先寫好，不等 AI）
   - 同步發現沒有對應任務的新 branch，接著請 AI 檢查（branch_check；事件狀態一樣先寫好）
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.db.session import get_sessionmaker
from app.models import GithubWebhookEvent
from app.models import Project as ProjectRow
from app.repo import db_store
from app.services import auto_check, branch_check, github_sync, scope_check

log = logging.getLogger(__name__)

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


def _linked_projects(db: Session, installation_id: int | None, repo_id: int | None) -> list[uuid.UUID]:
    if installation_id is None or repo_id is None:
        return []
    return list(
        db.scalars(
            select(ProjectRow.id)
            .where(ProjectRow.github_installation_id == installation_id, ProjectRow.github_repo_id == repo_id)
            .where(ProjectRow.git_integration.is_(True), ProjectRow.github_link_status == "linked")
            .order_by(ProjectRow.created_at)
        )
    )


def _sync(db: Session, project_id: uuid.UUID) -> github_sync.SyncResult:
    """和 POST /github/sync 相同：鎖住專案、載入、同步、寫回"""
    store, snap = db_store.load(db, project_id, lock=True)
    result = github_sync.sync_project(db, store, project_id)
    db_store.save(db, store, snap)
    db.commit()
    return result


def sync_now(project_id: uuid.UUID) -> None:
    """新增任務（填了 branch）之後立刻同步一次，不用等下一次 push 或 PR 事件。

    成員填的是「已經存在、已經有 commit 或 PR」的 branch 時，GitHub 不會再送事件，沒有這一步任務會一直停在 To Do。
    和 webhook、補救用的 POST /github/sync 走同一套（同步後續一樣會請 AI 檢查新 branch）。
    背景工作：專案沒有連結 GitHub、
    GitHub 或資料庫暫時有問題都只記錄，不影響已經成功的新增
    """
    session = get_sessionmaker()
    try:
        with session() as db:
            try:
                result = _sync(db, project_id)
            except Exception:
                db.rollback()
                raise
    except ApiError as exc:
        log.info("新增任務後同步 %s 沒有執行：%s", project_id, exc.message)
        return
    except Exception:  # noqa: BLE001 - 背景工作：任何錯誤都只記錄
        log.exception("新增任務後同步專案 %s 失敗", project_id)
        return
    if result.scope_check_tasks:
        scope_check.run(project_id, list(result.scope_check_tasks))  # 先檢查有沒有新範圍，再重新判定驗收條件
    if result.new_commit_tasks:
        auto_check.run(project_id, list(result.new_commit_tasks))
    branch_check.run(project_id)


def _error_text(exc: Exception) -> str:
    return exc.message if isinstance(exc, ApiError) else f"{type(exc).__name__}: {exc}"


def process(delivery_id: str) -> dict[uuid.UUID, github_sync.SyncResult]:
    """處理一個 received 的事件；回傳每個成功同步的專案與同步結果"""
    session = get_sessionmaker()
    with session() as db:
        event = db.get(GithubWebhookEvent, delivery_id)
        if event is None or event.status != "received":
            return {}
        project_ids = _linked_projects(db, event.installation_id, event.repo_id)

    results: dict[uuid.UUID, github_sync.SyncResult] = {}
    errors: list[str] = []
    for project_id in project_ids:
        # 每個專案用自己的 session：一個失敗只會撤銷它自己的變更
        with session() as db:
            try:
                results[project_id] = _sync(db, project_id)
            except Exception as exc:  # noqa: BLE001 - 背景工作：錯誤記在事件上，不往外拋
                db.rollback()
                log.exception("webhook %s：同步專案 %s 失敗", delivery_id, project_id)
                errors.append(f"專案 {project_id}：{_error_text(exc)}")

    with session() as db:
        event = db.get(GithubWebhookEvent, delivery_id)
        if event is not None:
            if not project_ids:
                event.status, event.error = "ignored", "沒有專案連結這個 repo"
            elif errors:
                event.status, event.error = "failed", "\n".join(errors)
            else:
                event.status, event.error = "processed", None
            event.processed_at = datetime.now(UTC)
            db.commit()

    for project_id, result in results.items():
        if result.scope_check_tasks:
            scope_check.run(project_id, list(result.scope_check_tasks))
        if result.new_commit_tasks:
            auto_check.run(project_id, list(result.new_commit_tasks))
        branch_check.run(project_id)  # 新發現、沒有對應任務的 branch：請 AI 檢查（沒有等待中的就直接結束）
    return results
