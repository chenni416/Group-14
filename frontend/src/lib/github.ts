/** GitHub 上表示「被阻礙」的標籤（最常見的慣例名稱） */
export const BLOCKED_LABEL = 'blocked';

/** 任務在 GitHub 上對應的 Issue 與 Discussion 連結（問題與討論都在 GitHub 上進行） */
export interface TaskGithubLinks {
  /** Issue：以任務編號搜尋 */
  issues: string;
  /** Issue：開啟新增頁，標題預填任務編號 */
  newIssue: string;
  /** 回報阻礙：開啟新增 Issue 頁，標題預填 [Blocked] 與任務編號，並加上 blocked 標籤（repo 要有這個標籤；沒有寫入權限的人 GitHub 不會套用標籤） */
  newBlocker: string;
  /** Discussion：以任務編號搜尋 */
  discussions: string;
  /** Discussion：開啟新增頁，標題預填任務編號 */
  newDiscussion: string;
}

/**
 * 以專案連結的 repo 網址與任務編號（例如 S-221）組出連結。
 * repo 網址不是 https://github.com/owner/name（尚未連結 repo、或格式不對）時回傳 null，畫面上就不顯示
 */
export function taskGithubLinks(repoUrl: string | null | undefined, taskId: string): TaskGithubLinks | null {
  const match = repoUrl?.trim().match(/^https:\/\/github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/);
  if (!match) return null;
  const base = `https://github.com/${match[1]}/${match[2]}`;
  const q = encodeURIComponent(taskId);
  const title = encodeURIComponent(`${taskId} `);
  return {
    issues: `${base}/issues?q=${q}`,
    newIssue: `${base}/issues/new?title=${title}`,
    newBlocker: `${base}/issues/new?title=${encodeURIComponent(`[Blocked] ${taskId} `)}&labels=${BLOCKED_LABEL}`,
    discussions: `${base}/discussions?discussions_q=${q}`,
    // Discussion 一定要選分類；General 是 GitHub 啟用 Discussions 時預設就有的分類
    newDiscussion: `${base}/discussions/new?category=general&title=${title}`,
  };
}

/** branch 在 GitHub 上的網址（https://github.com/owner/name/tree/branch）；repo 網址不是 GitHub 時回傳 null */
export function branchGithubUrl(repoUrl: string | null | undefined, branch: string | null | undefined): string | null {
  const name = branch?.trim();
  const match = repoUrl?.trim().match(/^https:\/\/github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/);
  if (!name || !match) return null;
  // branch 名稱裡的 / 是路徑分隔，保留；其餘字元編碼
  return `https://github.com/${match[1]}/${match[2]}/tree/${name.split('/').map(encodeURIComponent).join('/')}`;
}
