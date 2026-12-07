/**
 * S-242：通知即時推播的前端連線（SSE 解析、只在變化時通知、斷線重連）
 * 用假的 fetch 控制串流內容，不會連到後端。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { parseSse, retryDelay, subscribeNotifications } from '../notificationStream';

vi.mock('@/lib/supabase', () => ({ getAccessToken: vi.fn(async () => 'token-123') }));

const encoder = new TextEncoder();
const state = (total: number, pending = total) =>
  `event: notifications\ndata: {"total": ${total}, "pending": ${pending}, "latest": "t${total}"}\n\n`;

/** 可以從測試裡推資料、結束或中斷的串流 */
function controllableStream() {
  let ctrl!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({ start: (c) => void (ctrl = c) });
  return {
    response: { ok: true, status: 200, body } as Response,
    push: (text: string) => ctrl.enqueue(encoder.encode(text)),
    close: () => ctrl.close(),
    fail: () => ctrl.error(new TypeError('network error')),
  };
}

const flush = async () => {
  for (let i = 0; i < 10; i += 1) await Promise.resolve();
};

describe('parseSse', () => {
  it('解析完整事件，略過心跳，保留還沒收完的部分', () => {
    const { events, rest } = parseSse(`retry: 3000\n\n: ping\n\n${state(1)}event: notifications\ndata: {"to`);
    expect(events).toEqual([{ event: 'notifications', data: '{"total": 1, "pending": 1, "latest": "t1"}' }]);
    expect(rest).toBe('event: notifications\ndata: {"to');
  });

  it('接受 \\r\\n 換行', () => {
    expect(parseSse('event: notifications\r\ndata: x\r\n\r\n').events).toEqual([{ event: 'notifications', data: 'x' }]);
  });
});

describe('retryDelay', () => {
  it('1、2、4、8… 秒，最多 30 秒', () => {
    expect([1, 2, 3, 4, 10].map(retryDelay)).toEqual([1000, 2000, 4000, 8000, 30_000]);
  });
});

describe('subscribeNotifications', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('帶登入 token 連線，通知有變化才呼叫 onChange（事件被切成兩段也能接起來）', async () => {
    const s = controllableStream();
    const fetchImpl = vi.fn(async () => s.response);
    const onChange = vi.fn();
    const stop = subscribeNotifications(onChange, { fetchImpl, baseUrl: '/api' });
    await flush();

    expect(fetchImpl).toHaveBeenCalledWith(
      '/api/notifications/stream',
      expect.objectContaining({ headers: expect.objectContaining({ Authorization: 'Bearer token-123' }) }),
    );
    s.push('retry: 3000\n\n' + state(1));
    await flush();
    expect(onChange).toHaveBeenCalledTimes(1);

    s.push(': ping\n\n' + state(1)); // 心跳與相同的狀態：不重新抓
    await flush();
    expect(onChange).toHaveBeenCalledTimes(1);

    const next = state(2);
    s.push(next.slice(0, 15));
    await flush();
    s.push(next.slice(15));
    await flush();
    expect(onChange).toHaveBeenCalledTimes(2);
    stop();
  });

  it('伺服器結束連線後馬上重連；斷線期間的新通知在重連後補上', async () => {
    const first = controllableStream();
    const second = controllableStream();
    const fetchImpl = vi.fn().mockResolvedValueOnce(first.response).mockResolvedValueOnce(second.response);
    const onChange = vi.fn();
    const stop = subscribeNotifications(onChange, { fetchImpl });
    await flush();
    first.push(state(1));
    first.close();
    await flush();
    await vi.advanceTimersByTimeAsync(0);
    expect(fetchImpl).toHaveBeenCalledTimes(2);

    second.push(state(3)); // 重連後第一個事件就是最新狀態
    await flush();
    expect(onChange).toHaveBeenCalledTimes(2);
    stop();
  });

  it('連線失敗時逐步延後重試，網路恢復時立刻重連', async () => {
    const ok = controllableStream();
    const fetchImpl = vi
      .fn()
      .mockRejectedValueOnce(new TypeError('offline'))
      .mockRejectedValueOnce(new TypeError('offline'))
      .mockResolvedValueOnce(ok.response);
    const stop = subscribeNotifications(vi.fn(), { fetchImpl });
    await flush();
    expect(fetchImpl).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(999);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(fetchImpl).toHaveBeenCalledTimes(2); // 1 秒後第一次重試

    // 第二次失敗後要等 2 秒；網路恢復時不用等
    window.dispatchEvent(new Event('online'));
    await vi.advanceTimersByTimeAsync(0);
    expect(fetchImpl).toHaveBeenCalledTimes(3);
    stop();
  });

  it('串流中斷也會重連', async () => {
    const first = controllableStream();
    const second = controllableStream();
    const fetchImpl = vi.fn().mockResolvedValueOnce(first.response).mockResolvedValueOnce(second.response);
    const stop = subscribeNotifications(vi.fn(), { fetchImpl });
    await flush();
    first.fail();
    await flush();
    await vi.advanceTimersByTimeAsync(1000);
    expect(fetchImpl).toHaveBeenCalledTimes(2);
    stop();
  });

  it('取消訂閱後關閉連線，不再重連', async () => {
    const s = controllableStream();
    let signal: AbortSignal | undefined;
    const fetchImpl = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
      signal = init?.signal ?? undefined;
      return s.response;
    });
    const stop = subscribeNotifications(vi.fn(), { fetchImpl });
    await flush();
    stop();
    expect(signal?.aborted).toBe(true);
    window.dispatchEvent(new Event('online'));
    await vi.advanceTimersByTimeAsync(60_000);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });
});
