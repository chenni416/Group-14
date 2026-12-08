import { create } from 'zustand';

/**
 * 待處理的通知「看過了」的紀錄（只存在這台瀏覽器）。
 * 後端的通知只有 pending（待處理）／done（已處理）一個狀態，沒有「已讀」：
 * 待處理的通知不能為了標已讀就改成 done（「確認與認領」頁會把它當成已處理、隱藏接受按鈕），
 * 所以通知鈴與「確認與認領」頁共用這份紀錄來顯示未讀。換電腦或瀏覽器會重新變成未讀。
 */
const SEEN_KEY = 'taskline.seenNotifications';
const SEEN_LIMIT = 200;

function loadSeen(): string[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(SEEN_KEY) ?? '[]');
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : [];
  } catch {
    return [];
  }
}

function saveSeen(ids: string[]) {
  try {
    localStorage.setItem(SEEN_KEY, JSON.stringify(ids.slice(-SEEN_LIMIT)));
  } catch {
    // 無法寫入（例如無痕模式）時只在這次瀏覽有效
  }
}

interface SeenState {
  seenIds: string[];
  markSeen: (ids: string[]) => void;
}

export const useNotificationSeenStore = create<SeenState>()((set) => ({
  seenIds: loadSeen(),
  markSeen: (ids) =>
    set((s) => {
      if (!ids.length) return s;
      const next = [...s.seenIds.filter((id) => !ids.includes(id)), ...ids].slice(-SEEN_LIMIT);
      saveSeen(next);
      return { seenIds: next };
    }),
}));
