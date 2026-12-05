"""最新動態：從既有資料整理出團隊最近發生的事，不另外存一張動態表。

| 動態 | 來源 | 時間 |
|---|---|---|
| 完成任務 | tasks | completed_at |
| 發 PR | github_pull_requests（GitHub 同步進來的） | opened_at |
| 認領審查 | tasks（公共池審查） | claimed_at |
| 審查結果 | acceptance_records | created_at |

每種來源各查最新的 limit 筆（共 4 次查詢），合併後依時間排序取前 limit 筆。
"""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AcceptanceRecord as RecordRow
from app.models import GithubPullRequest as PullRequestRow
from app.models import Member as MemberRow
from app.models import Task as TaskRow
from app.schemas.activity import Activity
from app.services import projects


def _iso(value: datetime) -> str:
    return value.isoformat()


def recent(db: Session, project_id: uuid.UUID, limit: int = 20) -> list[Activity]:
    members = {m.id: m for m in projects.list_project_members(db, project_id)}

    def name_of(member_id: uuid.UUID | None) -> str:
        member = members.get(str(member_id)) if member_id else None
        return member.name if member else "已離開的成員"

    def member_id_of(member_id: uuid.UUID | None) -> str | None:
        return str(member_id) if member_id and str(member_id) in members else None

    out: list[tuple[datetime, Activity]] = []

    # 完成任務：完成時的負責人
    for t in db.scalars(
        select(TaskRow)
        .where(TaskRow.project_id == project_id, TaskRow.completed_at.is_not(None))
        .order_by(TaskRow.completed_at.desc())
        .limit(limit)
    ):
        out.append(
            (
                t.completed_at,  # type: ignore[arg-type]
                Activity(
                    id=f"done-{t.id}",
                    member_id=member_id_of(t.assignee_member_id),
                    actor_name=name_of(t.assignee_member_id),
                    type="done",
                    task_id=t.code,
                    text=f"完成了 {t.code}「{t.title}」",
                    at=_iso(t.completed_at),  # type: ignore[arg-type]
                ),
            )
        )

    # 認領公共池審查
    for t in db.scalars(
        select(TaskRow)
        .where(TaskRow.project_id == project_id, TaskRow.claimed_at.is_not(None))
        .order_by(TaskRow.claimed_at.desc())
        .limit(limit)
    ):
        out.append(
            (
                t.claimed_at,  # type: ignore[arg-type]
                Activity(
                    id=f"claim-{t.id}",
                    member_id=member_id_of(t.reviewer_member_id),
                    actor_name=name_of(t.reviewer_member_id),
                    type="review",
                    task_id=t.code,
                    text=f"認領了 {t.code}「{t.title}」的審查",
                    at=_iso(t.claimed_at),  # type: ignore[arg-type]
                ),
            )
        )

    # 審查結果（驗收紀錄）
    for rec, code, title in db.execute(
        select(RecordRow, TaskRow.code, TaskRow.title)
        .join(TaskRow, TaskRow.id == RecordRow.task_id)
        .where(TaskRow.project_id == project_id)
        .order_by(RecordRow.created_at.desc())
        .limit(limit)
    ):
        verb = "通過了" if rec.decision == "approved" else "退回了"
        out.append(
            (
                rec.created_at,
                Activity(
                    id=f"record-{rec.id}",
                    member_id=member_id_of(rec.reviewer_member_id),
                    actor_name=name_of(rec.reviewer_member_id),
                    type="review",
                    task_id=code,
                    text=f"{verb} {code}「{title}」的審查",
                    at=_iso(rec.created_at),
                ),
            )
        )

    # 發 PR：用 GitHub 帳號 id 對回專案成員
    for pr, author_id in db.execute(
        select(PullRequestRow, MemberRow.id)
        .outerjoin(MemberRow, MemberRow.github_id == PullRequestRow.author_github_id)
        .where(PullRequestRow.project_id == project_id)
        .order_by(PullRequestRow.opened_at.desc())
        .limit(limit)
    ):
        member_id = member_id_of(author_id)
        out.append(
            (
                pr.opened_at,
                Activity(
                    id=f"pr-{pr.id}",
                    member_id=member_id,
                    actor_name=name_of(author_id) if member_id else pr.author_login,
                    type="pr",
                    task_id=pr.task_code or "",
                    text=f"發了 PR #{pr.number}「{pr.title}」",
                    at=_iso(pr.opened_at),
                ),
            )
        )

    out.sort(key=lambda pair: pair[0], reverse=True)
    return [activity for _, activity in out[:limit]]
