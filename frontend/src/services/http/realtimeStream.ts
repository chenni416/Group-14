import { isRealProjectId } from '@/lib/projectRecovery';
import { getAccessToken } from '@/lib/supabase';

/**
 * 即時更新（S-242）：訂閱後端的 GET /realtime（Server-Sent Events）。
 *
 * 瀏覽器內建的 EventSource 不能帶 Authorization 標頭，所以用 fetch 讀串流。
 * - `event: notifications`：我的通知新增或狀態改變（內容是 {total, pending, latest}）
 * - `event: project`：目前專案的任務、Sprint、延續事項有變動（內容是 {version}）
 * - 內容和上一次不同才通知畫面重新抓資料；剛連上的第一個摘要只記下來（畫面剛讀過資料）
 * - 後端每條連線約 55 秒就結束：馬上重新連線，連上後的第一個摘要和之前不同，就補抓斷線期間錯過的變動
 * - 連不上或連線中斷：1、2、4、8… 秒後重試（最多 30 秒）；網路恢復（online）時立刻重連
 */

const BASE_URL: string = import.meta.env.VITE_API_URL ?? '/api';
export const MAX_RETRY_MS = 30_000;

/** 第 attempt 次失敗後要等多久再重試 */
export const retryDelay = (attempt: number) => Math.min(1000 * 2 ** Math.max(attempt - 1, 0), MAX_RETRY_MS);

export interface SseEvent {
  event: string;
  data: string;
}

/** 解析 SSE 文字：回傳已完整的事件，以及還沒收完、要和下一段資料接起來的部分 */
export function parseSse(text: string): { events: SseEvent[]; rest: string } {
  const blocks = text.replace(/\r\n?/g, '\n').split('\n\n');
  const rest = blocks.pop() ?? '';
  const events: SseEvent[] = [];
  for (const block of blocks) {
    let event = 'message';
    const data: string[] = [];
    for (const line of block.split('\n')) {
      // 空行與以冒號開頭的註解（後端的 ": ping" 心跳）略過
      if (!line || line.startsWith(':')) continue;
      const i = line.indexOf(':');
      const field = i < 0 ? line : line.slice(0, i);
      const value = i < 0 ? '' : line.slice(i + 1).replace(/^ /, '');
      if (field === 'event') event = value;
      else if (field === 'data') data.push(value);
    }
    if (data.length) events.push({ event, data: data.join('\n') });
  }
  return { events, rest };
}

export interface RealtimeHandlers {
  /** 我的通知有變動 */
  onNotifications?: () => void;
  /** 目前專案的任務、Sprint、延續事項有變動 */
  onProject?: () => void;
}

export interface StreamOptions {
  /** 目前選擇的專案；不是真正的專案 id（示範專案或空字串）時不送，後端使用最近加入的專案 */
  projectId?: string | null;
  fetchImpl?: typeof fetch;
  baseUrl?: string;
}

/** 開始訂閱；回傳取消訂閱的函式（關閉連線、停止重試） */
export function subscribeRealtime(handlers: RealtimeHandlers, options: StreamOptions = {}): () => void {
  const fetchImpl = options.fetchImpl ?? ((input, init) => fetch(input, init));
  const baseUrl = options.baseUrl ?? BASE_URL;
  let stopped = false;
  let attempt = 0;
  /** 每種事件上一次的內容；undefined 表示還沒收過 */
  const last: Record<string, string | undefined> = {};
  const callbacks: Record<string, (() => void) | undefined> = {
    notifications: handlers.onNotifications,
    project: handlers.onProject,
  };
  let controller: AbortController | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const schedule = (delay: number) => {
    clearTimeout(timer);
    if (!stopped) timer = setTimeout(() => void connect(), delay);
  };

  async function connect() {
    if (stopped) return;
    const ctrl = new AbortController();
    controller = ctrl;
    let received = false;
    try {
      const token = await getAccessToken();
      if (stopped || ctrl.signal.aborted) return;
      const headers: Record<string, string> = { Accept: 'text/event-stream' };
      if (token) headers.Authorization = `Bearer ${token}`;
      if (isRealProjectId(options.projectId)) headers['X-Project-Id'] = options.projectId;
      const res = await fetchImpl(`${baseUrl}/realtime`, { headers, signal: ctrl.signal, cache: 'no-store' });
      if (!res.ok || !res.body) throw new Error(`即時更新連線失敗（${res.status}）`);
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const { events, rest } = parseSse(buffer);
        buffer = rest;
        for (const e of events) {
          if (!(e.event in callbacks)) continue;
          received = true;
          attempt = 0;
          const before = last[e.event];
          last[e.event] = e.data;
          if (before !== undefined && before !== e.data) callbacks[e.event]?.();
        }
      }
      if (stopped || ctrl.signal.aborted) return;
      // 伺服器正常結束這次連線：收過事件就馬上重連；什麼都沒收到視為失敗，避免不停重連
      if (received) return schedule(0);
      attempt += 1;
      schedule(retryDelay(attempt));
    } catch {
      if (stopped || ctrl.signal.aborted) return;
      attempt += 1;
      schedule(retryDelay(attempt));
    }
  }

  // 網路恢復：不等重試時間，立刻重新連線
  const onOnline = () => {
    if (stopped) return;
    controller?.abort();
    attempt = 0;
    schedule(0);
  };
  window.addEventListener('online', onOnline);
  void connect();

  return () => {
    stopped = true;
    clearTimeout(timer);
    controller?.abort();
    window.removeEventListener('online', onOnline);
  };
}
