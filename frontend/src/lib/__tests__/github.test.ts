import { describe, expect, it } from 'vitest';
import { branchGithubUrl, taskGithubLinks } from '../github';

describe('taskGithubLinks', () => {
  it('以 repo 網址與任務編號組出 Issue 與 Discussion 的查看、新增連結', () => {
    expect(taskGithubLinks('https://github.com/chenni416/Group-14', 'S-221')).toEqual({
      issues: 'https://github.com/chenni416/Group-14/issues?q=S-221',
      issuesByBranch: null,
      newIssue: 'https://github.com/chenni416/Group-14/issues/new?title=S-221%20&body=%E4%BB%BB%E5%8B%99%EF%BC%9AS-221%0A%0A',
      newBlocker:
        'https://github.com/chenni416/Group-14/issues/new?title=%5BBlocked%5D%20S-221%20&body=%E4%BB%BB%E5%8B%99%EF%BC%9AS-221%0A%0A&labels=blocked',
      discussions: 'https://github.com/chenni416/Group-14/discussions?discussions_q=S-221',
      discussionsByBranch: null,
      newDiscussion:
        'https://github.com/chenni416/Group-14/discussions/new?category=general&title=S-221%20&body=%E4%BB%BB%E5%8B%99%EF%BC%9AS-221%0A%0A',
    });
  });

  it('任務有 branch 時，也提供用 branch 名稱搜尋的連結，新增時內文預填任務編號與 branch', () => {
    const links = taskGithubLinks('https://github.com/o/r', 'S-307', 'feat/login-page');
    expect(links?.issuesByBranch).toBe('https://github.com/o/r/issues?q=%22feat%2Flogin-page%22');
    expect(links?.discussionsByBranch).toBe('https://github.com/o/r/discussions?discussions_q=%22feat%2Flogin-page%22');
    const body = new URL(links!.newIssue).searchParams.get('body');
    expect(body).toBe('任務：S-307\nbranch：feat/login-page\n\n');
    expect(new URL(links!.newBlocker).searchParams.get('labels')).toBe('blocked');
    expect(new URL(links!.newDiscussion).searchParams.get('body')).toBe(body);
  });

  it('branch 是空白字串時視為沒有 branch', () => {
    expect(taskGithubLinks('https://github.com/o/r', 'S-1', '  ')?.issuesByBranch).toBeNull();
  });

  it('容許結尾的 .git 與斜線', () => {
    expect(taskGithubLinks('https://github.com/o/r.git', 'S-1')?.issues).toBe('https://github.com/o/r/issues?q=S-1');
    expect(new URL(taskGithubLinks('https://github.com/o/r/', 'S-1')!.newIssue).searchParams.get('title')).toBe('S-1 ');
  });

  it('沒有連結 repo 或格式不對時回傳 null', () => {
    expect(taskGithubLinks('', 'S-1')).toBeNull();
    expect(taskGithubLinks(undefined, 'S-1')).toBeNull();
    expect(taskGithubLinks('https://example.com/o/r', 'S-1')).toBeNull();
    expect(taskGithubLinks('owner/name', 'S-1')).toBeNull();
  });
});

describe('branchGithubUrl', () => {
  it('組出 branch 在 GitHub 上的網址，保留路徑的斜線並編碼其他字元', () => {
    expect(branchGithubUrl('https://github.com/o/r', 'feat/S221-planning-split')).toBe('https://github.com/o/r/tree/feat/S221-planning-split');
    expect(branchGithubUrl('https://github.com/o/r.git', 'fix/a b#c')).toBe('https://github.com/o/r/tree/fix/a%20b%23c');
  });

  it('沒有 repo 網址、格式不對或沒有 branch 時回傳 null', () => {
    expect(branchGithubUrl('', 'feat/x')).toBeNull();
    expect(branchGithubUrl('https://example.com/o/r', 'feat/x')).toBeNull();
    expect(branchGithubUrl('https://github.com/o/r', '')).toBeNull();
    expect(branchGithubUrl('https://github.com/o/r', undefined)).toBeNull();
  });
});
