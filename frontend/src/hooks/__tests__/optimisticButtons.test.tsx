/**
 * S-243：納入本輪（延續事項／上輪帶入）與交付按鈕即時回饋
 * 1. 按下去畫面立即更新（請求還沒回來就看得到結果）
 * 2. 請求失敗時畫面回復原狀並顯示錯誤
 * 3. 請求進行中可以知道是哪一筆在送出（按鈕停用用）
 *
 * 用真正的 mutation hook，只把 api 換成可控制的假回應，不會呼叫後端。
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { usePlanningMutations } from '@/features/planning/hooks/usePlanning';
import { useTaskActions } from '@/hooks/useTaskActions';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { useToastStore } from '@/stores/toast.store';
import { deferred } from '@/test/deferred';
import { ApiError, type BacklogItem, type Task } from '@/types';

vi.mock('@/services', () => ({
  USE_MOCK: true,
  api: {
    tasks: { setCarry: vi.fn(), submitForReview: vi.fn() },
    sprints: { decideBacklog: vi.fn() },
  },
}));

const TASK = {
  id: 'S-101',
  title: '建立資料表',
  state: 'IN_PROGRESS',
  assigneeId: 'm1',
  storyPoints: 3,
  carry: null,
  carryAssigneeId: null,
  carryPoints: null,
  delivery: null,
  policy: { mode: 'pool', targets: [], rule: 'any' },
} as unknown as Task;

const BACKLOG: BacklogItem = {
  id: 'b1',
  text: '照片上傳',
  fromSprint: 'Sprint 1',
  kind: 'deferred',
  taskId: null,
  usedInSprintId: null,
  decision: null,
};

const DELIVERY = { prUrl: 'https://github.com/x/y/pull/1', deliverables: [], testNote: '', unfinished: '', questions: '' };

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } } });
  qc.setQueryData(queryKeys.tasks, [TASK]);
  qc.setQueryData(queryKeys.backlog, [BACKLOG]);
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  );
  return { qc, wrapper };
}

const task = (qc: QueryClient) => qc.getQueryData<Task[]>(queryKeys.tasks)![0]!;

beforeEach(() => {
  vi.clearAllMocks();
  useToastStore.setState({ message: null });
});

describe('納入本輪：上輪任務帶入／延後', () => {
  it('按下去立即顯示帶入本輪與改派，請求進行中可以知道是哪一筆', async () => {
    const { qc, wrapper } = setup();
    const req = deferred<Task>();
    vi.mocked(api.tasks.setCarry).mockReturnValue(req.promise);
    const { result } = renderHook(() => usePlanningMutations(), { wrapper });

    act(() => result.current.setCarry.mutate({ id: 'S-101', input: { carry: true, assigneeId: 'm2' } }));
    await waitFor(() => expect(task(qc).carry).toBe(true));
    expect(task(qc).carryAssigneeId).toBe('m2');
    expect(result.current.setCarry.isPending).toBe(true);
    expect(result.current.setCarry.variables?.id).toBe('S-101');

    await act(async () => req.resolve({ ...TASK, carry: true, carryAssigneeId: 'm2' }));
    await waitFor(() => expect(result.current.setCarry.isPending).toBe(false));
  });

  it('失敗時還原成原本的決定並顯示錯誤', async () => {
    const { qc, wrapper } = setup();
    const req = deferred<Task>();
    vi.mocked(api.tasks.setCarry).mockReturnValue(req.promise);
    const { result } = renderHook(() => usePlanningMutations(), { wrapper });

    act(() => result.current.setCarry.mutate({ id: 'S-101', input: { carry: false } }));
    await waitFor(() => expect(task(qc).carry).toBe(false));

    await act(async () => req.reject(new ApiError('只有上一輪未完成的任務可以帶入或延後', 422)));
    await waitFor(() => expect(task(qc).carry).toBeNull());
    expect(useToastStore.getState().message).toContain('只有上一輪未完成的任務可以帶入或延後');
  });
});

describe('納入本輪：延續事項', () => {
  it('按下去立即顯示決定，失敗時還原', async () => {
    const { qc, wrapper } = setup();
    const req = deferred<BacklogItem>();
    vi.mocked(api.sprints.decideBacklog).mockReturnValue(req.promise);
    const { result } = renderHook(() => usePlanningMutations(), { wrapper });
    const decision = () => qc.getQueryData<BacklogItem[]>(queryKeys.backlog)![0]!.decision;

    act(() => result.current.decideBacklog.mutate({ id: 'b1', decision: 'include' }));
    await waitFor(() => expect(decision()).toBe('include'));

    await act(async () => req.reject(new ApiError('連線失敗', 500)));
    await waitFor(() => expect(decision()).toBeNull());
    expect(useToastStore.getState().message).toBeTruthy();
  });
});

describe('交付送審', () => {
  it('按下去立即顯示為審查中，成功後以後端回傳為準', async () => {
    const { qc, wrapper } = setup();
    const req = deferred<Task>();
    vi.mocked(api.tasks.submitForReview).mockReturnValue(req.promise);
    const { result } = renderHook(() => useTaskActions(), { wrapper });

    act(() => result.current.submitReview.mutate({ id: 'S-101', delivery: DELIVERY }));
    await waitFor(() => expect(task(qc).state).toBe('IN_REVIEW'));
    expect(task(qc).delivery?.prUrl).toBe(DELIVERY.prUrl);

    const server = { ...TASK, state: 'IN_REVIEW', reviewerId: null, delivery: { ...DELIVERY, submittedAt: '2026-12-07T10:00:00Z' } };
    await act(async () => req.resolve(server as unknown as Task));
    await waitFor(() => expect(task(qc).delivery?.submittedAt).toBe('2026-12-07T10:00:00Z'));
    expect(useToastStore.getState().message).toBe('已推送到團隊 Review 公共池');
  });

  it('失敗時還原成開發中並顯示錯誤', async () => {
    const { qc, wrapper } = setup();
    const req = deferred<Task>();
    vi.mocked(api.tasks.submitForReview).mockReturnValue(req.promise);
    const { result } = renderHook(() => useTaskActions(), { wrapper });

    act(() => result.current.submitReview.mutate({ id: 'S-101', delivery: DELIVERY }));
    await waitFor(() => expect(task(qc).state).toBe('IN_REVIEW'));

    await act(async () => req.reject(new ApiError('請填寫 PR 連結', 422)));
    await waitFor(() => expect(task(qc).state).toBe('IN_PROGRESS'));
    expect(task(qc).delivery).toBeNull();
    expect(useToastStore.getState().message).toContain('請填寫 PR 連結');
  });
});
