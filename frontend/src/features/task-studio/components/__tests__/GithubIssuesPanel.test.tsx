import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Task } from '@/types';
import { GithubIssuesPanel } from '../GithubIssuesPanel';

const TASK = { id: 'S-221', title: '狀態由 GitHub 決定' } as unknown as Task;
const REPO = 'https://github.com/chenni416/Group-14';

describe('GithubIssuesPanel（任務詳情的 Issue 與 Discussion）', () => {
  it('Issue 與 Discussion 各一格，各有「查看」與「新增」，連結在新分頁開啟並預填任務編號', () => {
    render(<GithubIssuesPanel task={TASK} repoUrl={REPO} />);
    const issue = within(screen.getByLabelText('Issue'));
    const discussion = within(screen.getByLabelText('Discussion'));

    const view = issue.getByRole('link', { name: '在 GitHub 查看 S-221 的 Issue' });
    expect(view).toHaveAttribute('href', `${REPO}/issues?q=S-221`);
    expect(view).toHaveAttribute('target', '_blank');
    expect(view).toHaveAttribute('rel', expect.stringContaining('noreferrer'));
    expect(issue.getByRole('link', { name: '在 GitHub 新增 Issue' })).toHaveAttribute('href', `${REPO}/issues/new?title=S-221%20`);

    expect(discussion.getByRole('link', { name: '在 GitHub 查看 S-221 的 Discussion' })).toHaveAttribute('href', `${REPO}/discussions?discussions_q=S-221`);
    expect(discussion.getByRole('link', { name: '在 GitHub 新增 Discussion' })).toHaveAttribute(
      'href',
      `${REPO}/discussions/new?category=general&title=S-221%20`,
    );
  });

  it('目前不假裝知道數量：沒有資料時顯示說明，不顯示任何項目', () => {
    render(<GithubIssuesPanel task={TASK} repoUrl={REPO} />);
    expect(screen.getAllByText(/目前不會顯示 GitHub 上有幾個/)).toHaveLength(2);
    expect(screen.queryByRole('list')).toBeNull();
  });

  it('傳入 issues 時列在 Issue 那一格，可以點開', () => {
    render(<GithubIssuesPanel task={TASK} repoUrl={REPO} issues={[{ title: 'S-221 登入失敗', url: `${REPO}/issues/7`, state: 'open' }]} />);
    const link = within(screen.getByLabelText('Issue')).getByRole('link', { name: 'S-221 登入失敗' });
    expect(link).toHaveAttribute('href', `${REPO}/issues/7`);
  });

  it('專案沒有連結 repo 時不顯示連結', () => {
    render(<GithubIssuesPanel task={TASK} repoUrl="" />);
    expect(screen.getByText('還沒有連結 GitHub repo')).toBeInTheDocument();
    expect(screen.queryByRole('link')).toBeNull();
  });
});
