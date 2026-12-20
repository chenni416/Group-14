/**
 * 驗收條件的勾選：任何成員都可以勾，勾了之後文字反灰，AI 的判斷照樣顯示。
 *
 * 用真正的 useSetAcTick（與 DeliveryTab 相同的接法）搭配 AcceptanceCriteria，
 * 只把 api.acceptance.setTick 換成可控制的假回應，不會呼叫後端。
 */
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useSetAcTick } from '@/hooks/useCollab';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { deferred } from '@/test/deferred';
import { ApiError, EMPTY_ITEM, type Task } from '@/types';
import { AcceptanceCriteria } from '../AcceptanceCriteria';

vi.mock('@/services', () => ({
  USE_MOCK: true,
  api: { acceptance: { setTick: vi.fn() } },
}));

const setTick = vi.mocked(api.acceptance.setTick);

const TASK = {
  id: 'S-200',
  title: '登入 API',
  acceptanceCriteria: ['可以用帳號密碼登入', '密碼錯誤回傳 401'],
  acceptanceItems: [{ ...EMPTY_ITEM, ai: 'unclear', aiReason: '找不到測試' }, EMPTY_ITEM],
} as unknown as Task;

const NAMES: Record<string, string> = { m1: '林念慈' };

/** 假的後端資料：成功時更新，重新讀取任務清單時回傳它 */
let server: Task = TASK;

/** 與 DeliveryTab 相同的接法：狀態從任務清單的快取讀，勾選呼叫 mutation */
function Harness() {
  const tick = useSetAcTick(TASK.id, 'm1');
  const { data } = useQuery({ queryKey: queryKeys.tasks, queryFn: async () => [server], initialData: [TASK] });
  const task = data[0]!;
  const items = task.acceptanceCriteria.map((_, i) => task.acceptanceItems?.[i] ?? EMPTY_ITEM);
  return (
    <AcceptanceCriteria
      task={task}
      showDescription={false}
      review={{ items, canAsk: false, asking: false, onAsk: () => {}, stale: false }}
      tick={{ items, onToggle: (index, checked) => tick.mutate({ index, checked }), nameOf: (id) => NAMES[id] }}
    />
  );
}

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <Harness />
    </QueryClientProvider>,
  );
}

describe('驗收條件勾選', () => {
  beforeEach(() => {
    setTick.mockReset();
    server = TASK;
  });

  it('勾選後立刻反灰並顯示誰勾的，AI 判斷仍在', async () => {
    const pending = deferred<Task>();
    setTick.mockReturnValue(pending.promise);
    setup();

    const box = screen.getByRole('checkbox', { name: /第 1 條：\s*可以用帳號密碼登入/ });
    expect(box).not.toBeChecked();
    expect(screen.getByText(/已勾選 0 \/ 2 條/)).toBeInTheDocument();

    await userEvent.click(box);
    // 樂觀更新：還沒等後端回應就已經打勾、反灰
    expect(setTick).toHaveBeenCalledWith('S-200', 0, true);
    expect(box).toBeChecked();
    expect(screen.getByText('可以用帳號密碼登入').closest('label')).toHaveClass('text-gray-400');
    expect(screen.getByText('可以用帳號密碼登入').closest('label')).not.toHaveClass('line-through');
    expect(screen.getByText(/林念慈 已勾選/)).toBeInTheDocument();
    expect(screen.getByText(/已勾選 1 \/ 2 條/)).toBeInTheDocument();
    // AI 的「無法確認」不受影響
    expect(screen.getByText('無法確認')).toBeInTheDocument();
    expect(screen.getByText('密碼錯誤回傳 401').closest('label')).not.toHaveClass('text-gray-400');

    server = {
      ...TASK,
      acceptanceItems: [{ ...TASK.acceptanceItems![0]!, checked: true, byId: 'm1', at: '2026-12-20T07:00:00Z' }, EMPTY_ITEM],
    };
    pending.resolve(server);
    await waitFor(() => expect(setTick).toHaveBeenCalledTimes(1));
    expect(box).toBeChecked();
  });

  it('點文字也能勾', async () => {
    setTick.mockReturnValue(new Promise(() => {}));
    setup();
    await userEvent.click(screen.getByText('密碼錯誤回傳 401'));
    expect(setTick).toHaveBeenCalledWith('S-200', 1, true);
  });

  it('後端失敗時取消打勾', async () => {
    setTick.mockRejectedValue(new ApiError('找不到這條驗收條件', 404, 'NOT_FOUND'));
    setup();
    const box = screen.getByRole('checkbox', { name: /第 1 條/ });
    await userEvent.click(box);
    await waitFor(() => expect(box).not.toBeChecked());
    expect(screen.queryByText(/林念慈 已勾選/)).not.toBeInTheDocument();
  });
});
