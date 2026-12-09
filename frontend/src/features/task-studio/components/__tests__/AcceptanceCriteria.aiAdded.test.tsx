import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Task } from '@/types';
import { AcceptanceCriteria } from '../AcceptanceCriteria';

const task = (aiAddedCriteria?: string[]) =>
  ({
    id: 'S-213',
    title: '知識庫文件索引 Pipeline',
    acceptanceCriteria: ['文件能被索引', 'AI 呼叫超過速率限制時回傳 429'],
    aiAddedCriteria,
  }) as unknown as Task;

describe('驗收條件的「AI 新增」標示', () => {
  it('只有新 branch 的 AI 檢查加上的那一條有標示', () => {
    render(<AcceptanceCriteria task={task(['AI 呼叫超過速率限制時回傳 429'])} showDescription={false} />);
    const rows = screen.getAllByRole('listitem');
    expect(within(rows[0]!).queryByText('AI 新增')).not.toBeInTheDocument();
    expect(within(rows[1]!).getByText('AI 新增')).toBeInTheDocument();
  });

  it('沒有 AI 新增的條件時，不顯示任何標示', () => {
    render(<AcceptanceCriteria task={task(undefined)} showDescription={false} />);
    expect(screen.queryByText('AI 新增')).not.toBeInTheDocument();
  });

  it('條件已被人改掉（文字不同）就不再標示', () => {
    render(<AcceptanceCriteria task={task(['舊的條件文字'])} showDescription={false} />);
    expect(screen.queryByText('AI 新增')).not.toBeInTheDocument();
  });
});
