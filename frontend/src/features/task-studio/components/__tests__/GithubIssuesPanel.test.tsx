import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Task } from '@/types';
import { GithubIssuesPanel } from '../GithubIssuesPanel';

const TASK = { id: 'S-221', title: '狀態由 GitHub 決定' } as unknown as Task;
const REPO = 'https://github.com/chenni416/Group-14';

describe('GithubIssuesPanel（任務詳情的 Issue、Discussion 兩個分頁）', () => {
  it('Issue 分頁有「查看」與「新增」，連結在新分頁開啟並預填任務編號', () => {
    render(<GithubIssuesPanel kind="issue" task={TASK} repoUrl={REPO} />);
    expect(screen.queryByLabelText('Discussion')).toBeNull();
    const issue = within(screen.getByLabelText('Issue'));
    const view = issue.getByRole('link', { name: '在 GitHub 查看 S-221 的 Issue' });
    expect(view).toHaveAttribute('href', `${REPO}/issues?q=S-221`);
    expect(view).toHaveAttribute('target', '_blank');
    expect(view).toHaveAttribute('rel', expect.stringContaining('noreferrer'));
    const created = new URL(issue.getByRole('link', { name: '在 GitHub 新增 Issue' }).getAttribute('href')!);
    expect(created.pathname).toBe('/chenni416/Group-14/issues/new');
    expect(created.searchParams.get('title')).toBe('S-221 ');
    expect(created.searchParams.get('body')).toBe('任務：S-221\n\n');
  });

  it('Issue 分頁的「回報阻礙」預填 [Blocked] 標題並加上 blocked 標籤；Discussion 沒有這個按鈕', () => {
    const { unmount } = render(<GithubIssuesPanel kind="issue" task={TASK} repoUrl={REPO} />);
    const blocker = new URL(screen.getByRole('link', { name: /回報 S-221 的阻礙/ }).getAttribute('href')!);
    expect(blocker.searchParams.get('title')).toBe('[Blocked] S-221 ');
    expect(blocker.searchParams.get('labels')).toBe('blocked');
    unmount();
    render(<GithubIssuesPanel kind="discussion" task={TASK} repoUrl={REPO} />);
    expect(screen.queryByRole('link', { name: /阻礙/ })).toBeNull();
  });

  it('Discussion 分頁有「查看」與「新增」', () => {
    render(<GithubIssuesPanel kind="discussion" task={TASK} repoUrl={REPO} />);
    expect(screen.queryByLabelText('Issue')).toBeNull();
    const discussion = within(screen.getByLabelText('Discussion'));
    expect(discussion.getByRole('link', { name: '在 GitHub 查看 S-221 的 Discussion' })).toHaveAttribute('href', `${REPO}/discussions?discussions_q=S-221`);
    const created = new URL(discussion.getByRole('link', { name: '在 GitHub 新增 Discussion' }).getAttribute('href')!);
    expect(created.pathname).toBe('/chenni416/Group-14/discussions/new');
    expect(created.searchParams.get('category')).toBe('general');
    expect(created.searchParams.get('title')).toBe('S-221 ');
  });

  it('任務有 branch 時，「查看」是同一個連結：搜尋任務編號 OR branch 名稱；新增時內文預填編號與 branch', () => {
    const withBranch = { ...TASK, branch: 'feat/login-page' } as unknown as Task;
    const { unmount } = render(<GithubIssuesPanel kind="issue" task={withBranch} repoUrl={REPO} />);
    expect(screen.queryByText('用 branch 搜尋')).toBeNull();
    const view = screen.getByRole('link', { name: /在 GitHub 查看 S-221 或 branch feat\/login-page 的 Issue/ });
    expect(new URL(view.getAttribute('href')!).searchParams.get('q')).toBe('S-221 OR "feat/login-page"');
    expect(new URL(screen.getByRole('link', { name: '在 GitHub 新增 Issue' }).getAttribute('href')!).searchParams.get('body')).toBe(
      '任務：S-221\nbranch：feat/login-page\n\n',
    );
    unmount();
    render(<GithubIssuesPanel kind="discussion" task={withBranch} repoUrl={REPO} />);
    const dview = screen.getByRole('link', { name: /在 GitHub 查看 S-221 或 branch feat\/login-page 的 Discussion/ });
    expect(new URL(dview.getAttribute('href')!).searchParams.get('discussions_q')).toBe('S-221 OR "feat/login-page"');
  });

  it('任務沒有 branch 時只搜尋任務編號', () => {
    render(<GithubIssuesPanel kind="issue" task={TASK} repoUrl={REPO} />);
    expect(new URL(screen.getByRole('link', { name: '在 GitHub 查看 S-221 的 Issue' }).getAttribute('href')!).searchParams.get('q')).toBe('S-221');
  });

  it('目前不假裝知道數量：沒有資料時顯示說明，不顯示任何項目', () => {
    render(<GithubIssuesPanel kind="issue" task={TASK} repoUrl={REPO} />);
    expect(screen.getByText(/目前不會顯示 GitHub 上有幾個/)).toBeInTheDocument();
    expect(screen.queryByRole('list')).toBeNull();
  });

  it('傳入 issues 時列在 Issue 分頁，可以點開', () => {
    render(<GithubIssuesPanel kind="issue" task={TASK} repoUrl={REPO} issues={[{ title: 'S-221 登入失敗', url: `${REPO}/issues/7`, state: 'open' }]} />);
    const link = within(screen.getByLabelText('Issue')).getByRole('link', { name: 'S-221 登入失敗' });
    expect(link).toHaveAttribute('href', `${REPO}/issues/7`);
  });

  it('專案沒有連結 repo 時不顯示連結', () => {
    render(<GithubIssuesPanel kind="issue" task={TASK} repoUrl="" />);
    expect(screen.getByText('還沒有連結 GitHub repo')).toBeInTheDocument();
    expect(screen.queryByRole('link')).toBeNull();
  });
});
