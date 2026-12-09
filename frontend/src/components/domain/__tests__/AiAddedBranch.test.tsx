import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AiAddedMark } from '../AiAddedMark';
import { TaskBranchLink } from '../TaskBranchLink';

describe('AiAddedMark（AI 新增驗收條件的標示）', () => {
  it('有新增的條件時顯示標示與數量說明', () => {
    render(<AiAddedMark count={2} />);
    const mark = screen.getByText('AI 新增驗收條件');
    expect(mark).toBeInTheDocument();
    expect(mark).toHaveAttribute('title', '新 branch 的 AI 檢查新增了 2 條驗收條件');
  });

  it('沒有新增（0 或 undefined）時不顯示', () => {
    const { container, rerender } = render(<AiAddedMark count={0} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<AiAddedMark count={undefined} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('TaskBranchLink（任務詳情標頭的 branch 連結）', () => {
  it('連到 GitHub 上的 branch，在新分頁開啟', () => {
    render(<TaskBranchLink repoUrl="https://github.com/chenni416/Group-14" branch="feat/S221-planning-split" />);
    const link = screen.getByRole('link', { name: '在 GitHub 查看 branch feat/S221-planning-split' });
    expect(link).toHaveAttribute('href', 'https://github.com/chenni416/Group-14/tree/feat/S221-planning-split');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', expect.stringContaining('noreferrer'));
  });

  it('沒有連結 repo 或沒有 branch 時不顯示', () => {
    const { container, rerender } = render(<TaskBranchLink repoUrl="" branch="feat/x" />);
    expect(container).toBeEmptyDOMElement();
    rerender(<TaskBranchLink repoUrl="https://github.com/o/r" branch="" />);
    expect(container).toBeEmptyDOMElement();
  });
});
