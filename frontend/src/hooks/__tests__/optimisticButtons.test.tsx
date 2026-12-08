/**
 * S-243：納入本輪（延續事項／上輪帶入）與交付按鈕即時回饋；
 * 之後延伸到協商退回、退回後重新派工、上輪決定重新發送、確認派工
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
import { ApiError, type BacklogItem, type Notification, type PlanningDraft, type Task } from '@/types';

vi.mock('@/services', () => ({
  USE_MOCK: true,
  api: {
    tasks: { setCarry: vi.fn(), submitForReview: vi.fn(), negotiate: vi.fn(), revise: vi.fn(), resendCarry: vi.fn() },
    sprints: { decideBacklog: vi.fn() },
    planning: { submitPlan: vi.fn() },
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
  carryStatus: null,
  negotiation: null,
  returnSnapshot: null,
  edited: false,
  acceptanceCriteria: ['可以新增'],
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

const note = (type: Notification['type']) =>
  ({ id: `n-${type}`, toId: 'm1', fromId: 'm0', type, taskId: 'S-101', text: '', createdAt: '', status: 'pending' }) as Notification;

function setup(start: Partial<Task> = {}, notes: Notification[] = []) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } } });
  qc.setQueryData(queryKeys.tasks, [{ ...TASK, ...start }]);
  qc.setQueryData(queryKeys.notifications, notes);
  qc.setQueryData(queryKeys.backlog, [BACKLOG]);
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  );
  return { qc, wrapper };
}

const task = (qc: QueryClient) => qc.getQueryData<Task[]>(queryKeys.tasks)![0]!;
const noteStatus = (qc: QueryClient) => qc.getQueryData<Notification[]>(queryKeys.notifications)![0]!.status;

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

describe('協商退回（成員）', () => {
  it('按下去立即顯示已退回、邀請標成已處理，成功後以後端回傳為準', async () => {
    const { qc, wrapper } = setup({ state: 'PENDING_MEMBER' }, [note('invite')]);
    const req = deferred<Task>();
    vi.mocked(api.tasks.negotiate).mockReturnValue(req.promise);
    const { result } = renderHook(() => useTaskActions(), { wrapper });

    act(() => result.current.negotiate.mutate({ id: 'S-101', input: { reason: ' 本週時間不足 ', suggestId: 'm2', target: 'points' } }));
    await waitFor(() => expect(task(qc).state).toBe('RETURNED'));
    expect(task(qc).negotiation).toEqual({ byId: 'm1', reason: '本週時間不足', suggestId: 'm2', target: 'points' });
    expect(noteStatus(qc)).toBe('done');

    await act(async () => req.resolve({ ...TASK, state: 'RETURNED', negotiation: { byId: 'm1', reason: '伺服器', suggestId: null } }));
    await waitFor(() => expect(task(qc).negotiation?.reason).toBe('伺服器'));
    expect(useToastStore.getState().message).toBe('已退回 Leader 重新指派');
  });

  it('上輪帶入的確認被退回只改 carryStatus；失敗時還原並顯示錯誤', async () => {
    const { qc, wrapper } = setup({ state: 'IN_PROGRESS', carry: true, carryStatus: 'pending' }, [note('invite')]);
    const req = deferred<Task>();
    vi.mocked(api.tasks.negotiate).mockReturnValue(req.promise);
    const { result } = renderHook(() => useTaskActions(), { wrapper });

    act(() => result.current.negotiate.mutate({ id: 'S-101', input: { reason: '太忙', suggestId: null } }));
    await waitFor(() => expect(task(qc).carryStatus).toBe('returned'));
    expect(task(qc).state).toBe('IN_PROGRESS');

    await act(async () => req.reject(new ApiError('只有被指派的成員可以協商', 403)));
    await waitFor(() => expect(task(qc).carryStatus).toBe('pending'));
    expect(task(qc).negotiation).toBeNull();
    expect(noteStatus(qc)).toBe('pending');
    expect(useToastStore.getState().message).toContain('只有被指派的成員可以協商');
  });
});

describe('協商退回後重新派工（Leader）', () => {
  const NEGOTIATION = { byId: 'm1', reason: '太忙', suggestId: 'm2' };
  const INPUT = { title: '建立資料表 v2', storyPoints: 2, acceptanceCriteria: ['可以新增'], assigneeId: 'm2', policy: TASK.policy };

  it('按下去立即顯示修改後內容與待確認，失敗時還原', async () => {
    const { qc, wrapper } = setup({ state: 'RETURNED', negotiation: NEGOTIATION }, [note('returned')]);
    const req = deferred<Task>();
    vi.mocked(api.tasks.revise).mockReturnValue(req.promise);
    const { result } = renderHook(() => usePlanningMutations(), { wrapper });

    act(() => result.current.revise.mutate({ id: 'S-101', input: INPUT }));
    await waitFor(() => expect(task(qc).state).toBe('PENDING_MEMBER'));
    expect(task(qc)).toMatchObject({ title: '建立資料表 v2', storyPoints: 2, assigneeId: 'm2', negotiation: null, edited: true });
    expect(noteStatus(qc)).toBe('done');

    await act(async () => req.reject(new ApiError('點數只能是 1、2、3、5、8', 422)));
    await waitFor(() => expect(task(qc).state).toBe('RETURNED'));
    expect(task(qc)).toMatchObject({ title: '建立資料表', assigneeId: 'm1', negotiation: NEGOTIATION });
    expect(noteStatus(qc)).toBe('pending');
    expect(useToastStore.getState().message).toContain('點數只能是');
  });

  it('上輪決定重新發送：立即顯示新的決定與待確認，成功後以後端回傳為準', async () => {
    const { qc, wrapper } = setup({ carry: true, carryStatus: 'returned', negotiation: NEGOTIATION }, [note('returned')]);
    const req = deferred<Task>();
    vi.mocked(api.tasks.resendCarry).mockReturnValue(req.promise);
    const { result } = renderHook(() => usePlanningMutations(), { wrapper });

    act(() => result.current.resendCarry.mutate({ id: 'S-101', input: { carry: true, assigneeId: 'm2', points: 2 } }));
    await waitFor(() => expect(task(qc).carryStatus).toBe('pending'));
    expect(task(qc)).toMatchObject({ carryAssigneeId: 'm2', carryPoints: 2, negotiation: null });
    expect(noteStatus(qc)).toBe('done');

    await act(async () => req.resolve({ ...TASK, carry: true, carryStatus: 'pending', carryAssigneeId: 'm2', carryPoints: 2 }));
    await waitFor(() => expect(useToastStore.getState().message).toBe('已更新 S-101 的決定並重新發送通知'));
  });

  it('上輪決定重新發送失敗時還原成退回狀態', async () => {
    const { qc, wrapper } = setup({ carry: true, carryStatus: 'returned', negotiation: NEGOTIATION }, [note('returned')]);
    const req = deferred<Task>();
    vi.mocked(api.tasks.resendCarry).mockReturnValue(req.promise);
    const { result } = renderHook(() => usePlanningMutations(), { wrapper });

    act(() => result.current.resendCarry.mutate({ id: 'S-101', input: { carry: false } }));
    await waitFor(() => expect(task(qc).carry).toBe(false));

    await act(async () => req.reject(new ApiError('請先改為延後、改派其他成員或調整點數，再重新發送', 422)));
    await waitFor(() => expect(task(qc).carryStatus).toBe('returned'));
    expect(task(qc)).toMatchObject({ carry: true, negotiation: NEGOTIATION });
    expect(noteStatus(qc)).toBe('pending');
  });
});

describe('確認派工並發送通知', () => {
  it('後端成功就結束（跳轉、提示），不等重新抓取', async () => {
    const { qc, wrapper } = setup();
    vi.mocked(api.planning.submitPlan).mockResolvedValue({ count: 3 });
    // 重新抓取永遠不回來：如果還要等它，按鈕會一直轉
    vi.spyOn(qc, 'invalidateQueries').mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => usePlanningMutations(), { wrapper });

    act(() => result.current.submit.mutate({ sprintId: 1 } as unknown as PlanningDraft));
    await waitFor(() => expect(result.current.submit.isSuccess).toBe(true));
    expect(useToastStore.getState().message).toContain('共 3 張任務');
  });
});
