/** GitHub repo 連結（GitHub App 安裝流程） */
export interface CompleteInstallationInput {
  state: string;
  code: string | null;
  installationId: number | null;
  setupAction: string | null;
}

export interface GithubRepository {
  id: number;
  fullName: string;
  htmlUrl: string;
  private: boolean;
}

export interface LinkResult {
  /** linked 已連結；pending 等待 repo 擁有者核准；choose_repo 安裝沒有包含填寫的 repo，請從授權的 repo 中選擇 */
  status: 'linked' | 'pending' | 'choose_repo';
  repoFullName: string | null;
  repositories: GithubRepository[];
}

/** 同步 PR 與 commit（backend/app/services/github_sync.py） */
export type SyncedTaskState = 'TODO' | 'IN_PROGRESS' | 'IN_REVIEW' | 'DONE';

/** 同步時自動推進的任務狀態 */
export interface TaskTransition {
  taskId: string;
  fromState: SyncedTaskState;
  toState: SyncedTaskState;
  reason: string;
}

export interface SyncResult {
  /** PR 出現新 commit 的任務編號；其中已經請 AI 檢查過的，會在背景重新判定驗收條件（約半分鐘後更新） */
  newCommitTasks?: string[];
  syncedAt: string;
  /** 對應到任務的 branch 數 */
  branches: number;
  /** 這次新增的 commit 數 */
  commits: number;
  /** 對應到任務的 PR 數 */
  pullRequests: number;
  transitions: TaskTransition[];
  /** 沒有中斷同步、但需要人處理的情況，例如偵測到 PR 卻找不到審查者 */
  warnings: string[];
}

/** 任務 branch 上的一個 commit */
export interface BranchCommit {
  sha: string;
  message: string;
  authorName: string;
  authorLogin: string | null;
  url: string;
  branch: string;
  committedAt: string;
}

export interface TaskCommits {
  /** 任務規劃時的 branch 名稱 */
  branch: string;
  /** 新的在前 */
  commits: BranchCommit[];
  /** 專案最後一次同步時間；從未同步時為 null */
  syncedAt: string | null;
}
