import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { TaskGithubLinks } from '../TaskGithubLinks';

describe('TaskGithubLinks（任務卡上的 Issues / Discussions 連結）', () => {
  it('連結到 GitHub 上該任務的搜尋頁，並在新分頁開啟', () => {
    render(<TaskGithubLinks repoUrl="https://github.com/chenni416/Group-14" taskId="S-221" />);
    const issues = screen.getByRole('link', { name: '在 GitHub 查看 S-221 的 Issues' });
    const discussions = screen.getByRole('link', { name: '在 GitHub 查看 S-221 的 Discussions' });
    expect(issues).toHaveAttribute('href', 'https://github.com/chenni416/Group-14/issues?q=S-221');
    expect(discussions).toHaveAttribute('href', 'https://github.com/chenni416/Group-14/discussions?discussions_q=S-221');
    expect(issues).toHaveAttribute('target', '_blank');
    expect(issues).toHaveAttribute('rel', expect.stringContaining('noreferrer'));
  });

  it('專案沒有連結 repo 時不顯示', () => {
    const { container } = render(<TaskGithubLinks repoUrl="" taskId="S-221" />);
    expect(container).toBeEmptyDOMElement();
  });
});
