import { describe, expect, it } from 'vitest';
import { taskGithubLinks } from '../github';

describe('taskGithubLinks', () => {
  it('以 repo 網址與任務編號組出 Issues 與 Discussions 搜尋連結', () => {
    expect(taskGithubLinks('https://github.com/chenni416/Group-14', 'S-221')).toEqual({
      issues: 'https://github.com/chenni416/Group-14/issues?q=S-221',
      discussions: 'https://github.com/chenni416/Group-14/discussions?discussions_q=S-221',
    });
  });

  it('容許結尾的 .git 與斜線', () => {
    expect(taskGithubLinks('https://github.com/o/r.git', 'S-1')?.issues).toBe('https://github.com/o/r/issues?q=S-1');
    expect(taskGithubLinks('https://github.com/o/r/', 'S-1')?.issues).toBe('https://github.com/o/r/issues?q=S-1');
  });

  it('沒有連結 repo 或格式不對時回傳 null', () => {
    expect(taskGithubLinks('', 'S-1')).toBeNull();
    expect(taskGithubLinks(undefined, 'S-1')).toBeNull();
    expect(taskGithubLinks('https://example.com/o/r', 'S-1')).toBeNull();
    expect(taskGithubLinks('owner/name', 'S-1')).toBeNull();
  });
});
