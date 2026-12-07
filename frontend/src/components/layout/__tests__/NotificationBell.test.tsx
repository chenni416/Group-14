/**
 * S-242：通知鈴收到即時推播後，不用重新整理頁面，未讀數字就會增加
 * 把 api.notifications 換成假的服務，推播由測試手動觸發。
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/services';
import type { Notification } from '@/types';
import { NotificationBell } from '../NotificationBell';

vi.mock('@/lib/supabase', () => ({ AUTH_ENABLED: true, getAccessToken: async () => 'token' }));
vi.mock('@/services', () => ({
  USE_MOCK: false,
  api: { notifications: { list: vi.fn(), markRead: vi.fn(), markAllRead: vi.fn(), subscribe: vi.fn() } },
}));

const list = vi.mocked(api.notifications.list);
const subscribe = vi.mocked(api.notifications.subscribe);

const notice = (id: string): Notification => ({
  id,
  toId: 'me',
  fromId: 'leader',
  type: 'invite',
  taskId: 'S-1',
  text: `通知 ${id}`,
  createdAt: new Date().toISOString(),
  status: 'pending',
});

function renderBell() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <NotificationBell />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('NotificationBell 即時推播', () => {
  beforeEach(() => {
    localStorage.clear();
    list.mockReset();
    subscribe.mockReset();
  });

  it('收到推播後重新抓通知，未讀數字增加', async () => {
    let push: () => void = () => undefined;
    const unsubscribe = vi.fn();
    subscribe.mockImplementation((onChange) => {
      push = onChange;
      return unsubscribe;
    });
    list.mockResolvedValueOnce([notice('a')]).mockResolvedValue([notice('a'), notice('b')]);

    const view = renderBell();
    const bell = screen.getByRole('button', { name: '通知' });
    expect(await screen.findByText('1')).toBeInTheDocument();
    expect(subscribe).toHaveBeenCalledTimes(1);

    act(() => push());
    expect(await screen.findByText('2')).toBeInTheDocument();
    expect(bell).toHaveTextContent('2');
    expect(list).toHaveBeenCalledTimes(2);

    view.unmount();
    expect(unsubscribe).toHaveBeenCalled();
  });
});
