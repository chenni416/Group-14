"""Sprint 回顧（資料庫版）：個人回顧、改善行動、結束回顧。

規則移植自前端 services/mock/collab.ts 的 retros。回顧是獨立的資料表（retros、retro_entries、retro_actions），
不經過 MemoryStore，所以和 sprints.py、collab.py 一樣直接讀寫資料庫。

- 回顧在第一次寫入時才建立（讀取不會寫資料）；沒有建立過的 Sprint 讀到「進行中、沒有內容」的回顧
- 前端的 Retro.sprintId、RetroAction.fromSprintId 是 Sprint 編號（sprints.number）
- 寫入時鎖住該 Sprint 的資料列，同一個 Sprint 的回顧寫入依序進行（一人一份回顧的唯一約束不會被同時寫入打破）

與前端 mock 不同的地方（mock 沒有檢查，這裡補上）：
- 還在規劃中的 Sprint 還沒執行，不能建立回顧
- 改善行動的負責人必須是專案成員
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.models import Retro as RetroRow
from app.models import RetroAction as ActionRow
from app.models import RetroEntry as EntryRow
from app.models import Sprint as SprintRow
from app.schemas.collab import AddRetroActionInput, Retro, RetroAction, RetroEntry, SubmitRetroEntryInput
from app.schemas.member import Member
from app.services import projects


def _sprint(db: Session, project_id: uuid.UUID, number: int, *, lock: bool = False) -> SprintRow:
    query = select(SprintRow).where(SprintRow.project_id == project_id, SprintRow.number == number)
    row = db.scalars(query.with_for_update() if lock else query).one_or_none()
    if row is None:
        raise ApiError("找不到這個 Sprint", status=404, code="NOT_FOUND")
    return row


def _to_schema(db: Session, sprint: SprintRow, retro: RetroRow | None) -> Retro:
    if retro is None:
        return Retro(sprint_id=sprint.number, status="open", entries=[], actions=[])
    entries = db.scalars(
        select(EntryRow).where(EntryRow.sprint_id == sprint.id).order_by(EntryRow.created_at, EntryRow.id)
    ).all()
    actions = db.scalars(
        select(ActionRow).where(ActionRow.from_sprint_id == sprint.id).order_by(ActionRow.created_at, ActionRow.id)
    ).all()
    used = {a.used_in_sprint_id for a in actions if a.used_in_sprint_id}
    number_of = dict(db.execute(select(SprintRow.id, SprintRow.number).where(SprintRow.id.in_(used)))) if used else {}
    return Retro(
        sprint_id=sprint.number,
        status=retro.status,  # type: ignore[arg-type]
        entries=[
            RetroEntry(
                id=str(e.id),
                by_id=str(e.author_member_id) if e.author_member_id else "",
                well=e.well,
                hard=e.hard,
                improve=e.improve,
            )
            for e in entries
        ],
        actions=[
            RetroAction(
                id=str(a.id),
                text=a.text,
                owner_id=str(a.owner_member_id) if a.owner_member_id else "",
                done=a.done,
                from_sprint_id=sprint.number,
                used_in_sprint_id=number_of.get(a.used_in_sprint_id) if a.used_in_sprint_id else None,
            )
            for a in actions
        ],
    )


def _invalid(cond: bool, message: str) -> None:
    if not cond:
        raise ApiError(message, status=422, code="VALIDATION_ERROR")


def _writable(db: Session, sprint: SprintRow) -> RetroRow:
    """取得（沒有就建立）可以寫入的回顧：Sprint 已開始、回顧還沒結束"""
    if sprint.status == "planning":
        raise ApiError("這個 Sprint 還沒開始，不能建立回顧", status=409, code="SPRINT_NOT_STARTED")
    retro = db.get(RetroRow, sprint.id)
    if retro is None:
        retro = RetroRow(sprint_id=sprint.id, status="open")
        db.add(retro)
        db.flush()
    if retro.status == "closed":
        raise ApiError("這份回顧已經結束，內容唯讀", status=409, code="RETRO_CLOSED")
    return retro


# ---------- 讀取 ----------


def get_retro(db: Session, project_id: uuid.UUID, number: int) -> Retro:
    sprint = _sprint(db, project_id, number)
    return _to_schema(db, sprint, db.get(RetroRow, sprint.id))


def list_retros(db: Session, project_id: uuid.UUID) -> list[Retro]:
    """這個專案已經建立的回顧（Sprint 編號小的在前）"""
    rows = db.execute(
        select(SprintRow, RetroRow)
        .join(RetroRow, RetroRow.sprint_id == SprintRow.id)
        .where(SprintRow.project_id == project_id)
        .order_by(SprintRow.number)
    ).all()
    return [_to_schema(db, sprint, retro) for sprint, retro in rows]


# ---------- 寫入 ----------


def submit_entry(
    db: Session, project_id: uuid.UUID, member_id: uuid.UUID, number: int, body: SubmitRetroEntryInput
) -> Retro:
    """送出我的回顧；每人每個 Sprint 一份，再送出會取代原本的"""
    well, hard, improve = body.well.strip(), body.hard.strip(), body.improve.strip()
    _invalid(bool(well or hard or improve), "至少填寫一個欄位")
    sprint = _sprint(db, project_id, number, lock=True)
    retro = _writable(db, sprint)
    entry = db.scalars(
        select(EntryRow).where(EntryRow.sprint_id == sprint.id, EntryRow.author_member_id == member_id)
    ).one_or_none()
    if entry is None:
        now = datetime.now(UTC)  # 由程式寫入含微秒的時間：同一個交易內資料庫的 now() 固定不變，排序會不穩定
        db.add(
            EntryRow(
                sprint_id=sprint.id,
                author_member_id=member_id,
                well=well,
                hard=hard,
                improve=improve,
                created_at=now,
                updated_at=now,
            )
        )
    else:
        entry.well, entry.hard, entry.improve = well, hard, improve
        entry.updated_at = datetime.now(UTC)
    db.commit()
    return _to_schema(db, sprint, retro)


def add_action(db: Session, project_id: uuid.UUID, number: int, body: AddRetroActionInput) -> Retro:
    text = body.text.strip()
    _invalid(bool(text), "請輸入改善行動")
    owner = projects.parse_uuid(body.owner_id)
    if owner is None or owner not in {projects.parse_uuid(m.id) for m in projects.list_project_members(db, project_id)}:
        raise ApiError("找不到這位成員", status=404, code="NOT_FOUND")
    sprint = _sprint(db, project_id, number, lock=True)
    retro = _writable(db, sprint)
    db.add(
        ActionRow(from_sprint_id=sprint.id, text=text, owner_member_id=owner, done=False, created_at=datetime.now(UTC))
    )
    db.commit()
    return _to_schema(db, sprint, retro)


def toggle_action(
    db: Session, project_id: uuid.UUID, me: Member, member_id: uuid.UUID, number: int, action_id: str
) -> Retro:
    """切換完成狀態：負責人或 Leader；回顧結束後仍可更新（行動會帶到下一個 Sprint 追蹤）"""
    sprint = _sprint(db, project_id, number, lock=True)
    retro = db.get(RetroRow, sprint.id)
    key = projects.parse_uuid(action_id)
    action = db.get(ActionRow, key) if key and retro is not None else None
    if action is None or action.from_sprint_id != sprint.id:
        raise ApiError("找不到改善行動", status=404, code="NOT_FOUND")
    if action.owner_member_id != member_id and me.role != "Leader":
        raise ApiError("只有負責人或 Leader 可以更新", status=403, code="FORBIDDEN")
    action.done = not action.done
    db.commit()
    return _to_schema(db, sprint, retro)


def close_retro(db: Session, project_id: uuid.UUID, number: int) -> Retro:
    sprint = _sprint(db, project_id, number, lock=True)
    retro = _writable(db, sprint)
    retro.status = "closed"
    retro.closed_at = datetime.now(UTC)
    db.commit()
    return _to_schema(db, sprint, retro)
