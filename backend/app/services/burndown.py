"""燃盡圖：每個工作日結束時，這個 Sprint 還剩下多少 Story Points。

- 任務的範圍：看板上的任務（待辦、進行中、審查中、完成），不含草稿與延後
- 範圍會隨日期增加：每一天的總點數只算「那天已經在這個 Sprint 裡」的任務（`tasks.created_at` 的當地日期，
  Sprint 開始前就有的任務、上一輪帶入的任務、沒有建立時間的資料都從第一天算起）。所以 Sprint 進行中新增任務
  （手動新增、依 branch 建立）不會回頭改寫已經過去的日子，而是在新增那天讓「剩餘」往上跳一格（範圍增加）
- 理想線：從第一個工作日的總點數（只算第一天就有的任務），直線降到最後一個工作日的 0；中途新增的任務不會改變理想線，
  新增的工作量就看得出來
- 實際線：每天結束時 當天的總點數 − 當天（含）以前完成的點數；還沒到的日子是 null
- 日期以 `utc_offset_hours`（預設 +8，台灣）的當地時間為準，Sprint 的起訖日也是當地日期
- 工作日是星期一到五；Sprint 剛好沒有工作日（例如只跨週末）時改用每一天

完成時間：任務變成完成時，`repo/db_store.py` 寫入 `tasks.completed_at`。這個欄位上線前就完成的任務沒有完成時間，
用最後修改時間代替（資料庫）；示範身分的假資料沒有任何時間，這些任務只算進「今天」的點。

限制：
- 任務延續到下一個 Sprint 時 `sprint_id` 會改成新的 Sprint，之後再看舊 Sprint 的燃盡圖，總點數會少了延續出去的任務
- 系統沒有記錄「Sprint 實際啟動的時間」：在 Sprint 第一天之後、啟動之前（還在規劃）建立的任務，也會被當成中途新增
- 任務的建立時間晚於 Sprint 結束日（例如舊資料）時，當作第一天就有，避免總點數少算
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError
from app.models import Sprint as SprintRow
from app.models import Task as TaskRow
from app.repo.memory import MemoryStore
from app.schemas.sprint import BurndownPoint
from app.services.sprint_flow import month_day

BOARD_STATES = ("TODO", "IN_PROGRESS", "IN_REVIEW", "DONE")


@dataclass(frozen=True)
class Item:
    """一個看板上的任務：點數、是否完成、完成的日期（不知道時為 None）、加入這個 Sprint 的日期（不知道時為 None）"""

    points: int
    done: bool
    completed: date | None
    added: date | None = None
    """None：從第一天算起（示範資料、舊資料、上一輪帶入的任務）"""


def local_today() -> date:
    return (datetime.now(UTC) + timedelta(hours=get_settings().utc_offset_hours)).date()


def local_date(moment: datetime) -> date:
    return (moment.astimezone(UTC) + timedelta(hours=get_settings().utc_offset_hours)).date()


def workdays(start: date, end: date) -> list[date]:
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return [d for d in days if d.weekday() < 5] or days


def joined_on(item: Item, first: date, end: date) -> date:
    """這個任務從哪一天開始算進範圍：Sprint 開始前就有的、不知道的、或晚於 Sprint 結束日的，都從第一天算起"""
    if item.added is None or item.added > end:
        return first
    return max(item.added, first)


def compute(start: date, end: date, status: str, items: list[Item], today: date) -> list[BurndownPoint]:
    days = workdays(start, end)
    first = days[0]
    # 規劃中的 Sprint 還沒有「中途新增」可言：目前計畫裡的任務全部算進範圍
    joined = [(i, first if status == "planning" else joined_on(i, first, end)) for i in items]
    # 理想線以第一天的範圍為準：中途新增的任務不改變它
    total = sum(i.points for i, j in joined if j <= first)
    n = len(days)
    # 還沒開始的 Sprint 沒有實際線；進行中到今天為止（至少顯示第一天）；已結束到最後一天
    if status == "planning":
        last: date | None = None
    elif status == "closed":
        last = end
    else:
        last = max(min(today, end), days[0])
    points = []
    for index, day in enumerate(days):
        actual: float | None = None
        if last is not None and day <= last:
            scope = sum(i.points for i, j in joined if j <= day)
            done = sum(
                i.points
                for i, j in joined
                if j <= day and i.done and (i.completed <= day if i.completed is not None else day >= last)
            )
            actual = float(scope - done)
        points.append(
            BurndownPoint(
                label=month_day(day.isoformat()),
                ideal=float(total) if n == 1 else round(total * (1 - index / (n - 1)), 1),
                actual=actual,
            )
        )
    return points


def for_store(store: MemoryStore, sprint_id: int, today: date | None = None) -> list[BurndownPoint]:
    """示範身分（記憶體假資料）：任務沒有完成時間"""
    sprint = store.find_sprint(sprint_id)
    items = [
        Item(points=t.story_points, done=t.state == "DONE", completed=None)
        for t in store.sprint_tasks(sprint_id)
        if t.state in BOARD_STATES
    ]
    return compute(
        date.fromisoformat(sprint.start_date),
        date.fromisoformat(sprint.end_date),
        sprint.status,
        items,
        today or local_today(),
    )


def for_database(db: Session, project_id: uuid.UUID, number: int, today: date | None = None) -> list[BurndownPoint]:
    sprint = db.scalars(
        select(SprintRow).where(SprintRow.project_id == project_id, SprintRow.number == number)
    ).one_or_none()
    if sprint is None:
        raise ApiError("找不到這個 Sprint", status=404, code="NOT_FOUND")
    rows = db.scalars(select(TaskRow).where(TaskRow.sprint_id == sprint.id, TaskRow.state.in_(BOARD_STATES)))
    items = [
        Item(
            points=t.story_points,
            done=t.state == "DONE",
            completed=local_date(t.completed_at or t.updated_at) if t.state == "DONE" else None,
            added=local_date(t.created_at),
        )
        for t in rows
    ]
    return compute(sprint.start_date, sprint.end_date, sprint.status, items, today or local_today())
