/**
 * Task 拆解：AI 產生或手動新增的 Task 都可以刪除。
 * 指派後卡片會自動收合，收合的卡片也要有刪除按鈕，並先確認避免誤刪。
 */
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { TaskDraft } from '@/types';
import { TaskDraftCard } from '../TaskDraftCard';

// 相依標籤要讀整個 Sprint 的資料，和刪除無關，換成空元件
vi.mock('../DependencyChips', () => ({ DependencyChips: () => null }));

const TASK: TaskDraft = {
  id: 'd-1',
  storyId: 'st-1',
  no: 1,
  code: 'S-311',
  title: 'AI 產生的 Task',
  domain: 'BE',
  branchPrefix: 'feat',
  branchSlug: 'ai-task',
  storyPoints: 3,
  acceptanceCriteria: [],
  assigneeId: 'm2',
  suggestedAssigneeId: 'm2',
  reviewer: { mode: 'pool', memberId: null },
  analysis: '',
  assignReason: '',
  dependsOn: [],
};

function renderCard(task: TaskDraft, collapsed = true) {
  const handlers = { onToggle: vi.fn(), onSelect: vi.fn(), onRemove: vi.fn() };
  render(
    <TaskDraftCard
      task={task}
      branch="feat/S311-ai-task"
      members={[]}
      load={{}}
      selected={false}
      collapsed={collapsed}
      onChange={vi.fn()}
      onAssign={vi.fn()}
      {...handlers}
    />,
  );
  return handlers;
}

describe('TaskDraftCard 刪除', () => {
  it('收合的卡片可以刪除，確認後才移除，不會順便展開', async () => {
    const h = renderCard(TASK);
    await userEvent.click(screen.getByRole('button', { name: '移除 S-311' }));
    expect(h.onRemove).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: '移除' }));
    expect(h.onRemove).toHaveBeenCalledTimes(1);
    expect(h.onToggle).not.toHaveBeenCalled();
  });

  it('取消就不刪除', async () => {
    const h = renderCard(TASK);
    await userEvent.click(screen.getByRole('button', { name: '移除 S-311' }));
    await userEvent.click(screen.getByRole('button', { name: '取消' }));
    expect(h.onRemove).not.toHaveBeenCalled();
  });

  it('已延後的卡片也可以刪除', async () => {
    const h = renderCard({ ...TASK, deferred: true });
    await userEvent.click(screen.getByRole('button', { name: '移除 S-311' }));
    await userEvent.click(screen.getByRole('button', { name: '移除' }));
    expect(h.onRemove).toHaveBeenCalledTimes(1);
  });
});
