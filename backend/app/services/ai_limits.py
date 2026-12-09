"""成員自己按下去才會呼叫 AI 的功能的頻率限制：每位成員每分鐘最多 AI_CALLS_PER_MINUTE 次。

適用於「新增任務前的重複檢查」、「依 branch 建立任務」與「重新檢查 branch」。
目的是避免連續按鈕（或腳本）讓 AI 費用沒有上限；
同步與 webhook 自動觸發的 AI 檢查有各自的上限（每次最多 3 個 branch），不經過這裡。

- 滑動視窗：只計算最近 WINDOW_SECONDS 秒內的呼叫，視窗滑過之後自動恢復
- 資料放在這個行程的記憶體裡（不寫資料庫）：重新啟動會歸零；有多個行程時，每個行程各自計算，
  實際上限最多是「行程數 × 10」，對控制費用已經足夠，不值得為它多一個資料表或 Redis
- 超過時的處理由各功能自己決定（都不能因為限制而讓使用者做不了事）：
  新增前檢查回傳「沒有檢查」、依 branch 建立任務改用不經過 AI 的草稿、重新檢查回 429
- 時間來源可以注入（測試用），執行緒安全
"""

import threading
import time
from collections import deque
from collections.abc import Callable

AI_CALLS_PER_MINUTE = 10
WINDOW_SECONDS = 60.0

LIMIT_TEXT = f"AI 檢查太頻繁了（每位成員每分鐘最多 {AI_CALLS_PER_MINUTE} 次），請稍後再試。"


class SlidingWindowLimiter:
    def __init__(
        self,
        limit: int = AI_CALLS_PER_MINUTE,
        window: float = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit = limit
        self.window = window
        self._clock = clock
        self._lock = threading.Lock()
        self._calls: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        """還有額度就記一次並回傳 True；已經用完回傳 False（不記）"""
        now = self._clock()
        with self._lock:
            calls = self._calls.setdefault(key, deque())
            while calls and now - calls[0] >= self.window:
                calls.popleft()
            if len(calls) >= self.limit:
                return False
            calls.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._calls.clear()


ai_limiter = SlidingWindowLimiter()


def allow_ai(member_id: str) -> bool:
    """這位成員這一分鐘還可以再呼叫 AI 嗎？可以的話同時記一次"""
    return ai_limiter.allow(member_id)
