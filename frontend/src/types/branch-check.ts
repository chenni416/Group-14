/**
 * 新 branch 的 AI 檢查（後端 GET /github/branch-checks）。
 * 同步發現沒有對應任務的 branch 時，AI 自動判斷它是不是某個任務的工作：
 * - linked：是 branch 作者自己任務的工作，任務的 branch 已連結到這個 branch
 * - criteria_added：不在任何任務的範圍內，已把新的驗收條件加到作者最相關的任務（標示「AI 新增」）
 * - conflict：與別人負責的任務重複或衝突，只顯示警告並通知對方，不會修改別人的任務
 * AI 只會修改 branch 作者自己的任務，也不會更改 branch 名稱
 */
export type BranchCheckStatus =
  | 'pending'
  | 'linked'
  | 'criteria_added'
  | 'conflict'
  | 'needs_attention'
  | 'unassigned'
  | 'failed'
  | 'unclear';

export interface BranchCheck {
  id: string;
  branch: string;
  branchUrl: string;
  /** branch 最新 commit 的作者；GitHub 沒有給帳號時為 null */
  authorLogin: string | null;
  authorMemberId: string | null;
  prNumber: number | null;
  prTitle: string | null;
  status: BranchCheckStatus;
  /** linked 時是對應到的任務；criteria_added 時是被加上新條件的任務 */
  matchedTaskId: string | null;
  /** 新增的驗收條件文字 */
  addedCriteria: string[];
  /** 與這個 branch 重複或衝突的任務編號 */
  conflictTaskIds: string[];
  /** AI 的判斷理由 */
  reason: string;
  checkedAt: string | null;
  createdAt: string;
}
