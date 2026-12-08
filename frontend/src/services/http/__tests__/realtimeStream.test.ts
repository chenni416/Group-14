/**
 * S-242：即時更新的前端連線（SSE 解析、只在變化時通知、斷線重連、帶上目前專案）
 * 用假的 fetch 控制串流內容，不會連到後端。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { parseSse, retryDelay, subscribeRealtime } from '../realtimeStream';

vi.mock('@/lib/supabase', () => ({ getAccessToken: vi.fn(async () => 'token-123') }));

const PROJECT_ID = '6a2727cb-4c0a-4be3-9390-9de5fc15898d';
const encoder = new TextEncoder();
const notes = (total: number) => `event: notifications\ndata: {"total": ${total}, "pending": ${total}, "latest": "t${total}"}\n\n`;
const project = (v: string) => `event: project\ndata: {"version": "${v}"}\n\n`;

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
    const { events, rest } = parseSse(`retry: 3000\n\n: ping\n\n${notes(1)}event: project\ndata: {"ver`);
    expect(events).toEqual([{ event: 'notifications', data: '{"total": 1, "pending": 1, "latest": "t1"}' }]);
    expect(rest).toBe('event: project\ndata: {"ver');
  });

  it('接受 \\r\\n 換行', () => {
    expect(parseSse('event: project\r\ndata: x\r\n\r\n').events).toEqual([{ event: 'project', data: 'x' }]);
  });
});

describe('retryDelay', () => {
  it('1、2、4、8… 秒，最多 30 秒', () => {
    expect([1, 2, 3, 4, 10].map(retryDelay)).toEqual([1000, 2000, 4000, 8000, 30_000]);
  });
});

describe('subscribeRealtime', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('帶登入 token 與目前專案連線；第一個摘要只記下，之後有變化才通知對應的畫面', async () => {
    const s = controllableStream();
    const fetchImpl = vi.fn(async () => s.response);
    const onNotifications = vi.fn();
    const onProject = vi.fn();
    const stop = subscribeRealtime({ onNotifications, onProject }, { projectId: PROJECT_ID, fetchImpl, baseUrl: '/api' });
    await flush();

    expect(fetchImpl).toHaveBeenCalledWith(
      '/api/realtime',
      expect.objectContaining({ headers: expect.objectContaining({ Authorization: 'Bearer token-123', 'X-Project-Id': PROJECT_ID }) }),
    );
    s.push('retry: 3000\n\n' + notes(1) + project('v1'));
    await flush();
    expect(onNotifications).not.toHaveBeenCalled(); // 剛連上：畫面剛讀過資料
    expect(onProject).not.toHaveBeenCalled();

    s.push(project('v2')); // 別人移動了看板上的任務
    await flush();
    expect(onProject).toHaveBeenCalledTimes(1);
    expect(onNotifications).not.toHaveBeenCalled();

    const next = notes(2); // 事件被切成兩段也能接起來
    s.push(next.slice(0, 15));
    await flush();
    s.push(next.slice(15) + ': ping\n\n');
    await flush();
    expect(onNotifications).toHaveBeenCalledTimes(1);
    stop();
  });

  it('示範專案（不是 uuid）不送 X-Project-Id', async () => {
    const s = controllableStream();
    const fetchImpl = vi.fn(async () => s.response);
    const stop = subscribeRealtime({}, { projectId: 'taskline', fetchImpl });
    await flush();
    const init = (fetchImpl.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(init.headers).not.toHaveProperty('X-Project-Id');
    stop();
  });

  it('伺服器結束連線後馬上重連；斷線期間的變動在重連後補上', async () => {
    const first = controllableStream();
    const second = controllableStream();
    const fetchImpl = vi.fn().mockResolvedValueOnce(first.response).mockResolvedValueOnce(second.response);
    const onNotifications = vi.fn();
    const onProject = vi.fn();
    const stop = subscribeRealtime({ onNotifications, onProject }, { fetchImpl });
    await flush();
    first.push(notes(1) + project('v1'));
    first.close();
    await flush();
    await vi.advanceTimersByTimeAsync(0);
    expect(fetchImpl).toHaveBeenCalledTimes(2);

    second.push(notes(3) + project('v1')); // 重連後的第一個摘要：通知變了、專案沒變
    await flush();
    expect(onNotifications).toHaveBeenCalledTimes(1);
    expect(onProject).not.toHaveBeenCalled();
    stop();
  });

  it('連線失敗時逐步延後重試，網路恢復時立刻重連', async () => {
    const ok = controllableStream();
    const fetchImpl = vi
      .fn()
      .mockRejectedValueOnce(new TypeError('offline'))
      .mockRejectedValueOnce(new TypeError('offline'))
      .mockResolvedValueOnce(ok.response);
    const stop = subscribeRealtime({}, { fetchImpl });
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
    const stop = subscribeRealtime({}, { fetchImpl });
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
    const stop = subscribeRealtime({}, { fetchImpl });
    await flush();
    stop();
    expect(signal?.aborted).toBe(true);
    window.dispatchEvent(new Event('online'));
    await vi.advanceTimersByTimeAsync(60_000);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });
});
