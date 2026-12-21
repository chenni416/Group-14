/**
 * Task 總覽的「依賴與平行」：Sprint 結束、下一個 Sprint 開始後，Active Board 只顯示新的 Sprint，
 * 舊 Sprint 的依賴圖要能從 Task 總覽（/sprints/:id/brief）看到
 */
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useDependencies } from '@/hooks/queries';
import type { Dependency, Member, Sprint, Task } from '@/types';
import { BriefPage } from '../BriefPage';

const ME = { id: 'm1', name: '小明', role: 'Member' } as unknown as Member;

const task = (id: string, sprintId: number, over: Partial<Task> = {}): Task =>
  ({
    id,
    sprintId,
    title: `任務 ${id}`,
    state: 'DONE',
    assigneeId: 'm1',
    storyPoints: 2,
    dependsOn: [],
    acceptanceCriteria: [],
    planConfirms: [],
    description: '',
    scope: '',
    responsibility: '',
    ...over,
  }) as unknown as Task;

const SPRINTS = [
  { id: 2, name: 'Sprint 2', start: '11/24', end: '12/05', status: 'closed' },
  { id: 3, name: 'Sprint 3', start: '12/08', end: '12/19', status: 'active' },
  { id: 4, name: 'Sprint 4', start: '12/22', end: '01/02', status: 'planning' },
] as unknown as Sprint[];

// Sprint 2 已結束：S-202 依賴 S-201，S-201 在 Sprint 結束時還沒完成
const TASKS = [
  task('S-201', 2, { title: '登入 API', state: 'IN_PROGRESS' }),
  task('S-202', 2, { title: '登入頁面', state: 'TODO', dependsOn: [{ id: 'S-201', reason: '要先有 API' }] }),
  task('S-301', 3, { title: '下一輪的任務' }),
];
const DEPS: Dependency[] = [{ scope: 'same', taskId: 'S-202', dependsOnId: 'S-201', reason: '要先有 API', risk: 'mid' }];

vi.mock('@/hooks/queries', () => ({
  useCurrentUser: () => ({ data: ME }),
  useSprints: () => ({ data: SPRINTS }),
  useMemberMap: () => new Map([[ME.id, ME]]),
  useSprintContext: () => ({ allTasks: TASKS, isLoading: false }),
  useDependencies: vi.fn(),
}));
vi.mock('@/hooks/useTaskDrawer', () => ({ useTaskDrawer: () => ({ open: vi.fn() }) }));
vi.mock('@/hooks/useTaskActions', () => ({ useTaskActions: () => ({ confirmPlan: { isPending: false, mutate: vi.fn() } }) }));
vi.mock('@/features/planning/hooks/usePlanning', () => ({
  usePlanningMutations: () => ({ deferTask: { isPending: false, mutate: vi.fn() } }),
}));
vi.mock('../components/SprintGoalCard', () => ({ SprintGoalCard: () => null }));
vi.mock('../components/SprintTimeInfo', () => ({ SprintTimeInfo: () => null }));

const deps = vi.mocked(useDependencies);

function renderBrief(sprintId: number, search = '') {
  return render(
    <MemoryRouter initialEntries={[`/sprints/${sprintId}/brief${search}`]}>
      <Routes>
        <Route path="/sprints/:id/brief" element={<BriefPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('Task 總覽：已結束的 Sprint 也看得到依賴與平行', () => {
  beforeEach(() => {
    deps.mockReset();
    deps.mockReturnValue({ data: DEPS } as unknown as ReturnType<typeof useDependencies>);
  });

  it('預設顯示任務；讀取的是這個 Sprint 的相依，不是目前進行中的 Sprint', () => {
    renderBrief(2);
    expect(screen.getByText('登入 API')).toBeInTheDocument();
    expect(screen.queryByText('下一輪的任務')).toBeNull();
    expect(deps).toHaveBeenCalledWith(2);
    expect(screen.getByRole('radio', { name: '依賴與平行（1）' })).toBeInTheDocument();
  });

  it('切換到「依賴與平行」：畫出依賴圖，Sprint 結束時沒完成的前置任務讓後續任務留在「需等待」', async () => {
    renderBrief(2);
    await userEvent.click(screen.getByRole('radio', { name: '依賴與平行（1）' }));

    expect(screen.getByRole('img', { name: '任務依賴圖' })).toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: '需等待' })).getByText('登入頁面')).toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: '可平行' })).getByText('登入 API')).toBeInTheDocument();
    // 唯讀回顧：沒有 Leader 才有的「延後此任務」按鈕
    expect(screen.queryByRole('button', { name: '延後此任務' })).toBeNull();
    // 說明改成回顧用的文字
    await userEvent.click(screen.getByRole('button', { name: 'AI 相依性分析說明' }));
    expect(screen.getByText(/這個 Sprint 已結束/)).toBeInTheDocument();
  });

  it('進行中的 Sprint 用看板的說明，不是回顧的說明', async () => {
    renderBrief(3);
    await userEvent.click(screen.getByRole('radio', { name: '依賴與平行（1）' }));
    await userEvent.click(screen.getByRole('button', { name: 'AI 相依性分析說明' }));
    expect(screen.queryByText(/這個 Sprint 已結束/)).toBeNull();
    expect(screen.getByText(/前置任務完成後會自動更新/)).toBeInTheDocument();
  });

  it('從 Sprint 列表的「依賴與平行」按鈕進來（?view=deps）：直接顯示依賴圖', () => {
    renderBrief(2, '?view=deps');
    expect(screen.getByRole('img', { name: '任務依賴圖' })).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: '依賴與平行（1）' })).toHaveAttribute('aria-checked', 'true');
  });

  it('這個 Sprint 沒有任務時不顯示切換', () => {
    deps.mockReturnValue({ data: [] } as unknown as ReturnType<typeof useDependencies>);
    renderBrief(4);
    expect(screen.getByText('還沒有核准的任務')).toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: /依賴與平行/ })).toBeNull();
  });
});
