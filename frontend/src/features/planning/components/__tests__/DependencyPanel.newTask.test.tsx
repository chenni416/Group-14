/**
 * 「依賴與平行」檢視遇到新增任務之後的資料：
 * 手動新增的任務沒有任何前置任務；新增時可以指定前置任務，或 AI 建議的前置任務已存成依賴
 */
import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { Dependency, Member, Task } from '@/types';
import { DependencyPanel } from '../DependencyPanel';

vi.mock('@/features/planning/hooks/usePlanning', () => ({
  usePlanningMutations: () => ({ deferTask: { isPending: false, mutate: vi.fn() } }),
}));

const task = (id: string, over: Partial<Task> = {}): Task =>
  ({ id, title: `任務 ${id}`, state: 'TODO', assigneeId: 'm1', storyPoints: 2, dependsOn: [], ...over }) as unknown as Task;

const ME = { id: 'm1', name: '小明', role: 'Member' } as unknown as Member;
const memberMap = new Map([[ME.id, ME]]);

function renderPanel(tasks: Task[], dependencies: Dependency[]) {
  const taskMap = new Map(tasks.map((t) => [t.id, t]));
  return render(<DependencyPanel tasks={tasks} dependencies={dependencies} taskMap={taskMap} memberMap={memberMap} isLead={false} context="board" />);
}

describe('依賴與平行：新增任務之後', () => {
  it('新增的任務沒有任何前置任務：全部都在「可平行」，不會出錯', () => {
    renderPanel([task('S-101'), task('S-301', { title: '手動新增的任務' })], []);
    const parallel = within(screen.getByRole('region', { name: '可平行' }));
    expect(parallel.getByText('手動新增的任務')).toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: '需等待' })).getByText('沒有任務')).toBeInTheDocument();
    expect(screen.queryByRole('img', { name: '任務依賴圖' })).toBeNull(); // 沒有依賴時不畫圖
  });

  it('新增時指定了前置任務：新任務在「需等待」，前置任務在「可平行」，依賴圖會畫出來', () => {
    const base = task('S-101', { title: '登入 API' });
    const added = task('S-301', { title: '登入頁面', dependsOn: [{ id: 'S-101', reason: '新增任務時指定' }] });
    renderPanel([base, added], [{ scope: 'same', taskId: 'S-301', dependsOnId: 'S-101', reason: '新增任務時指定', risk: 'mid' }]);
    expect(within(screen.getByRole('region', { name: '需等待' })).getByText('登入頁面')).toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: '可平行' })).getByText('登入 API')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: '任務依賴圖' })).toBeInTheDocument();
    expect(screen.getByText(/新增任務時指定/)).toBeInTheDocument();
  });

  it('別的任務依賴剛新增的任務（AI 建議存成的依賴）：兩個任務都顯示，且前置任務已完成時算「已滿足」', () => {
    const added = task('S-301', { title: '剛新增的任務', state: 'DONE' });
    const waiting = task('S-102', { title: '依賴它的任務', dependsOn: [{ id: 'S-301', reason: 'AI 建議' }] });
    renderPanel([added, waiting], [{ scope: 'same', taskId: 'S-102', dependsOnId: 'S-301', reason: 'AI 建議', risk: 'ok' }]);
    const parallel = within(screen.getByRole('region', { name: '可平行' }));
    expect(parallel.getByText('依賴它的任務')).toBeInTheDocument();
    expect(parallel.getByText('剛新增的任務')).toBeInTheDocument();
    expect(screen.getAllByText('已滿足').length).toBeGreaterThan(0);
  });

  it('依賴指向不在目前清單裡的任務（例如剛被刪除或在別的 Sprint）也不會讓畫面壞掉', () => {
    const lone = task('S-301', { title: '孤單的任務' });
    renderPanel([lone], [{ scope: 'prev', taskId: 'S-301', dependsOnId: 'S-050', reason: 'AI 建議', risk: 'mid' }]);
    expect(within(screen.getByRole('region', { name: '需等待' })).getByText('孤單的任務')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: '任務依賴圖' })).toBeInTheDocument();
  });
});
