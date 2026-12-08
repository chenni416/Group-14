/**
 * 收件匣「全部已讀」與未讀標示：待處理的通知只記在瀏覽器（不能改成 done，否則接受按鈕會不見），
 * 純資訊（info）的通知才在後端標成 done。通知鈴與收件匣共用同一份紀錄。
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { isInboxNotice, useNotificationRead } from '@/hooks/useNotificationRead';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { useNotificationSeenStore } from '@/stores/notificationSeen.store';
import type { Notification } from '@/types';

vi.mock('@/services', () => ({ api: { notifications: { markRead: vi.fn() } } }));

const note = (id: string, type: Notification['type'], status: Notification['status'] = 'pending'): Notification => ({
  id,
  toId: 'm1',
  fromId: 'm0',
  type,
  taskId: 'S-101',
  text: '',
  createdAt: '2026-12-08T10:00:00Z',
  status,
});

function setup(list: Notification[]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  qc.setQueryData(queryKeys.notifications, list);
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  const view = renderHook(() => useNotificationRead(), { wrapper });
  const status = (id: string) => qc.getQueryData<Notification[]>(queryKeys.notifications)!.find((n) => n.id === id)!.status;
  return { qc, view, status };
}

beforeEach(() => {
  vi.mocked(api.notifications.markRead).mockReset().mockResolvedValue(undefined);
  useNotificationSeenStore.setState({ seenIds: [] });
});

describe('useNotificationRead', () => {
  it('待處理的通知是未讀；已處理的一律算已讀', () => {
    const { view } = setup([]);
    expect(view.result.current.isUnread(note('a', 'invite'))).toBe(true);
    expect(view.result.current.isUnread(note('b', 'invite', 'done'))).toBe(false);
  });

  it('全部已讀：指派邀請只記在瀏覽器、仍是待處理；資訊通知在後端標成已處理', async () => {
    const list = [note('invite', 'invite'), note('info', 'info'), note('old', 'review', 'done')];
    const { view, status } = setup(list);

    await act(() => view.result.current.markRead(list));

    expect(useNotificationSeenStore.getState().seenIds).toEqual(['invite']);
    expect(status('invite')).toBe('pending'); // 接受按鈕還在
    expect(status('info')).toBe('done');
    expect(api.notifications.markRead).toHaveBeenCalledTimes(1);
    expect(api.notifications.markRead).toHaveBeenCalledWith('info');
    await waitFor(() => expect(view.result.current.isUnread(note('invite', 'invite'))).toBe(false));
  });

  it('看過的紀錄存在瀏覽器，重新整理後還在', async () => {
    const list = [note('invite', 'invite')];
    const { view } = setup(list);
    await act(() => view.result.current.markRead(list));
    expect(JSON.parse(localStorage.getItem('taskline.seenNotifications') ?? '[]')).toContain('invite');
  });

  it('沒有未讀時不呼叫後端', async () => {
    const list = [note('done', 'info', 'done')];
    const { view } = setup(list);
    await act(() => view.result.current.markRead(list));
    expect(api.notifications.markRead).not.toHaveBeenCalled();
  });
});

describe('isInboxNotice：側邊欄收件匣橘點與「確認與認領」頁看的是同一批通知', () => {
  const P1 = 'p1';
  it('只算目前專案的任務通知與問題、提案', () => {
    expect(isInboxNotice({ ...note('a', 'invite'), projectId: P1 }, P1)).toBe(true);
    expect(isInboxNotice({ ...note('b', 'invite'), projectId: 'p2' }, P1)).toBe(false); // 別的專案
    expect(isInboxNotice({ ...note('c', 'invite'), taskId: '' }, P1)).toBe(false); // 專案邀請（帳號層級）
    expect(isInboxNotice({ ...note('d', 'proposal'), taskId: '' }, P1)).toBe(true); // 沒有任務的提案
  });
});
