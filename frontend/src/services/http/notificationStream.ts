import { getAccessToken } from '@/lib/supabase';

/**
 * 通知即時推播（S-242）：訂閱後端的 GET /notifications/stream（Server-Sent Events）。
 *
 * 瀏覽器內建的 EventSource 不能帶 Authorization 標頭，所以用 fetch 讀串流。
 * - 後端在通知新增或狀態改變時送出 `event: notifications`，內容是 {total, pending, latest}
 * - 內容和上一次不同才通知畫面重新抓通知，避免重複請求
 * - 後端每條連線約 55 秒就結束：馬上重新連線，連上後的第一個事件會補上斷線期間錯過的通知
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

export interface StreamOptions {
  fetchImpl?: typeof fetch;
  baseUrl?: string;
}

/** 開始訂閱；回傳取消訂閱的函式（關閉連線、停止重試） */
export function subscribeNotifications(onChange: () => void, options: StreamOptions = {}): () => void {
  const fetchImpl = options.fetchImpl ?? ((input, init) => fetch(input, init));
  const baseUrl = options.baseUrl ?? BASE_URL;
  let stopped = false;
  let attempt = 0;
  let last: string | null = null;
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
      const res = await fetchImpl(`${baseUrl}/notifications/stream`, { headers, signal: ctrl.signal, cache: 'no-store' });
      if (!res.ok || !res.body) throw new Error(`通知串流連線失敗（${res.status}）`);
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
          if (e.event !== 'notifications') continue;
          received = true;
          attempt = 0;
          if (e.data !== last) {
            last = e.data;
            onChange();
          }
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
