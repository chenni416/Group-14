/**
 * S-242：收到即時更新後重新讀取對應的資料（看板、任務、通知），不用重新整理網頁；切換專案時重新訂閱
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api, type RealtimeHandlers } from '@/services';
import { useProjectStore } from '@/stores/project.store';
import { useRealtime } from '../useRealtime';

vi.mock('@/lib/supabase', () => ({ AUTH_ENABLED: true, getAccessToken: async () => 'token' }));
vi.mock('@/services', () => ({ USE_MOCK: false, api: { realtime: { subscribe: vi.fn() } } }));

const subscribe = vi.mocked(api.realtime.subscribe);
const P1 = '6a2727cb-4c0a-4be3-9390-9de5fc15898d';
const P2 = '982ced18-9d21-44a0-91d5-dc34297a307c';

function setup() {
  const qc = new QueryClient();
  const invalidate = vi.spyOn(qc, 'invalidateQueries');
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  const view = renderHook(() => useRealtime(), { wrapper });
  const keys = () => invalidate.mock.calls.map(([f]) => JSON.stringify(f?.queryKey));
  return { qc, invalidate, view, keys };
}

describe('useRealtime', () => {
  let handlers: RealtimeHandlers = {};
  const unsubscribe = vi.fn();

  beforeEach(() => {
    subscribe.mockReset();
    unsubscribe.mockReset();
    subscribe.mockImplementation((h) => {
      handlers = h;
      return unsubscribe;
    });
    act(() => useProjectStore.getState().setCurrentId(P1));
  });

  it('專案有變動：重新讀取看板、任務、Sprint、延續事項與動態', () => {
    const { keys } = setup();
    expect(subscribe).toHaveBeenCalledWith(expect.any(Object), P1);
    act(() => handlers.onProject?.());
    expect(keys()).toEqual(['["tasks"]', '["sprints"]', '["backlog"]', '["activity"]']);
  });

  it('通知有變動：只重新讀取通知', () => {
    const { keys } = setup();
    act(() => handlers.onNotifications?.());
    expect(keys()).toEqual(['["notifications"]']);
  });

  it('自己正在送出修改時先不抓，避免蓋掉樂觀更新', () => {
    const { qc, invalidate } = setup();
    vi.spyOn(qc, 'isMutating').mockReturnValue(1);
    act(() => handlers.onProject?.());
    expect(invalidate).not.toHaveBeenCalled();
  });

  it('切換專案時取消舊的訂閱、訂閱新的專案；離開時取消', () => {
    const { view } = setup();
    act(() => useProjectStore.getState().setCurrentId(P2));
    expect(unsubscribe).toHaveBeenCalledTimes(1);
    expect(subscribe).toHaveBeenLastCalledWith(expect.any(Object), P2);
    view.unmount();
    expect(unsubscribe).toHaveBeenCalledTimes(2);
  });
});
