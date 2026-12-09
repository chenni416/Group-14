"""新增任務的保護：短時間內重複送出同樣的任務（連點兩下、網路逾時後重試、重複送出的請求）只會新增一次。

規則：同一個 Sprint、同一位負責人、標題相同（去掉前後空白、連續空白當成一個、不分大小寫）的任務，
如果 DUPLICATE_WINDOW_SECONDS 秒內已經新增過，再新增就回 409 `DUPLICATE_TASK`。
標題不同、負責人不同（Leader 把同一件事分給兩個人）、或超過時間視窗，都不受影響。

資料來源：
- 資料庫的專案：用 `tasks.created_at` 判斷（路由已經鎖住專案，兩個同時送出的請求會依序處理，第二個一定看得到第一個），
  所以有多個行程也有效
- 示範資料（只在記憶體）：沒有 created_at，用這個行程的記憶體記錄（`demo_recent`）

只有「新增」會經過這裡（手動新增任務、依 branch 建立任務），修改既有任務不受影響。
"""

import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.models import Task as TaskRow
from app.repo.memory import MemoryStore

DUPLICATE_WINDOW_SECONDS = 15


def normalize_title(title: str) -> str:
    """比對用的標題：去掉前後空白、連續空白當成一個、不分大小寫"""
    return " ".join(title.split()).casefold()


@dataclass(frozen=True)
class RecentAdd:
    """最近新增的一個任務"""

    sprint_id: int
    assignee_id: str
    title: str
    """已經 normalize_title"""
    code: str


def ensure_not_duplicate(sprint_id: int, assignee_id: str, title: str, recent: Sequence[RecentAdd]) -> None:
    key = normalize_title(title)
    hit = next((r for r in recent if (r.sprint_id, r.assignee_id, r.title) == (sprint_id, assignee_id, key)), None)
    if hit is not None:
        raise ApiError(
            f"{DUPLICATE_WINDOW_SECONDS} 秒內已經新增過同樣標題的任務 {hit.code}，這次沒有重複新增。"
            "如果真的要再新增一個，請稍後再試，或換一個標題",
            status=409,
            code="DUPLICATE_TASK",
        )


def recent_from_db(
    db: Session, project_id, store: MemoryStore, window: int = DUPLICATE_WINDOW_SECONDS
) -> list[RecentAdd]:
    """專案裡 window 秒內建立的任務（用資料庫的時間判斷，不受各行程時鐘影響）"""
    rows = db.execute(
        select(TaskRow.code, TaskRow.title).where(
            TaskRow.project_id == project_id, TaskRow.created_at > func.now() - timedelta(seconds=window)
        )
    ).all()
    out: list[RecentAdd] = []
    for code, title in rows:
        task = store.tasks.get(code)
        if task is not None:
            out.append(RecentAdd(task.sprint_id, task.assignee_id, normalize_title(title), code))
    return out


class DemoRecent:
    """示範資料沒有資料庫：在這個行程的記憶體裡記住最近新增的任務（時間來源可以注入，測試用）"""

    def __init__(self, window: float = DUPLICATE_WINDOW_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        self.window = window
        self._clock = clock
        self._lock = threading.Lock()
        self._items: deque[tuple[float, RecentAdd]] = deque()

    def _prune(self, now: float) -> None:
        while self._items and now - self._items[0][0] >= self.window:
            self._items.popleft()

    def recent(self) -> list[RecentAdd]:
        with self._lock:
            self._prune(self._clock())
            return [r for _, r in self._items]

    def record(self, sprint_id: int, assignee_id: str, title: str, code: str) -> None:
        with self._lock:
            now = self._clock()
            self._prune(now)
            self._items.append((now, RecentAdd(sprint_id, assignee_id, normalize_title(title), code)))

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


demo_recent = DemoRecent()
