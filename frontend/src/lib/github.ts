/** 任務在 GitHub 上對應的 Issue 與 Discussion 搜尋頁（只瀏覽；問題與討論都在 GitHub 上進行） */
export interface TaskGithubLinks {
  issues: string;
  discussions: string;
}

/**
 * 以專案連結的 repo 網址與任務編號（例如 S-221）組出搜尋連結。
 * repo 網址不是 https://github.com/owner/name（尚未連結 repo、或格式不對）時回傳 null，畫面上就不顯示連結
 */
export function taskGithubLinks(repoUrl: string | null | undefined, taskId: string): TaskGithubLinks | null {
  const match = repoUrl?.trim().match(/^https:\/\/github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/);
  if (!match) return null;
  const base = `https://github.com/${match[1]}/${match[2]}`;
  const q = encodeURIComponent(taskId);
  return { issues: `${base}/issues?q=${q}`, discussions: `${base}/discussions?discussions_q=${q}` };
}
