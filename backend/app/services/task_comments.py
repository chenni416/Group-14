"""任務留言區（資料庫版）：列出、新增（@ 標注會通知）、把我的 @ 通知標為已處理。

規則移植自前端 services/mock/collab.ts 的 comments。留言是獨立的資料表（task_comments），
不經過 MemoryStore，和 retros.py 一樣直接讀寫資料庫。前端的任務 id 是任務編號（tasks.code）。

- 標注只保留「確實出現在內容裡（@名稱）、不是自己」的成員，重複的只算一次
- 標注的成員會收到通知（type = mention，ref_id = 留言 id，內容超過 60 字時截斷）

與前端 mock 不同的地方：標注的成員必須是專案成員（mock 用成員清單檢查，不存在時 404，這裡同樣回 404）。
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.models import Notification as NotificationRow
from app.models import Task as TaskRow
from app.models import TaskComment as CommentRow
from app.schemas.collab import AddCommentInput, TaskComment
from app.services import notifications, projects

NOTE_LENGTH = 60


def _task(db: Session, project_id: uuid.UUID, code: str) -> TaskRow:
    row = db.scalars(select(TaskRow).where(TaskRow.project_id == project_id, TaskRow.code == code)).one_or_none()
    if row is None:
        raise ApiError("找不到這個任務", status=404, code="NOT_FOUND")
    return row


def _schema(row: CommentRow, code: str) -> TaskComment:
    return TaskComment(
        id=str(row.id),
        task_id=code,
        by_id=str(row.author_member_id) if row.author_member_id else "",
        text=row.text,
        mentions=[str(m) for m in row.mentions],
        at=row.created_at.isoformat(),
    )


def list_comments(db: Session, project_id: uuid.UUID, code: str) -> list[TaskComment]:
    """舊的在前"""
    task = _task(db, project_id, code)
    rows = db.scalars(
        select(CommentRow).where(CommentRow.task_id == task.id).order_by(CommentRow.created_at, CommentRow.id)
    )
    return [_schema(r, code) for r in rows]


def add_comment(
    db: Session, project_id: uuid.UUID, member_id: uuid.UUID, code: str, body: AddCommentInput
) -> TaskComment:
    task = _task(db, project_id, code)
    text = body.text.strip()
    if not text:
        raise ApiError("請輸入留言", status=422, code="VALIDATION_ERROR")
    members = {uuid.UUID(m.id): m for m in projects.list_project_members(db, project_id)}
    mentions: list[uuid.UUID] = []
    for raw in dict.fromkeys(body.mentions):  # 去除重複，保持順序
        key = projects.parse_uuid(raw)
        if key is None or key not in members:
            raise ApiError("找不到這位成員", status=404, code="NOT_FOUND")
        if key != member_id and f"@{members[key].name}" in text:
            mentions.append(key)
    row = CommentRow(
        task_id=task.id, author_member_id=member_id, text=text, mentions=mentions, created_at=datetime.now(UTC)
    )
    db.add(row)
    db.flush()
    note = text if len(text) <= NOTE_LENGTH else f"{text[:NOTE_LENGTH]}…"
    for target in mentions:
        notifications.add_for_task(db, target, member_id, "mention", task.id, row.id, note)
    db.commit()
    return _schema(row, code)


def mark_read(db: Session, project_id: uuid.UUID, member_id: uuid.UUID, code: str) -> None:
    """把我在這項任務的 @ 通知標為已處理"""
    task = _task(db, project_id, code)
    db.execute(
        update(NotificationRow)
        .where(
            NotificationRow.type == "mention",
            NotificationRow.task_id == task.id,
            NotificationRow.recipient_member_id == member_id,
            NotificationRow.status == "pending",
        )
        .values(status="done")
    )
    db.commit()
