/**
 * 新 branch 的 AI 檢查（後端 GET /github/branch-checks）。
 * 同步發現沒有對應任務的 branch 時，AI 自動判斷它是不是某個任務的工作：
 * - linked：是 branch 作者自己任務的工作，任務的 branch 已連結到這個 branch
 * - criteria_added：不在任何任務的範圍內，已把新的驗收條件加到作者最相關的任務（標示「AI 新增」）
 * - conflict：與別人負責的任務重複或衝突，只顯示警告並通知對方，不會修改別人的任務
 * - task_created：沒有任何任務可對應，已由成員從這個 branch 建立任務（matchedTaskId 是新任務）
 * AI 只會修改 branch 作者自己的任務，也不會更改 branch 名稱
 */
import type { Task } from './task';

export type BranchCheckStatus =
  | 'pending'
  | 'linked'
  | 'criteria_added'
  | 'conflict'
  | 'needs_attention'
  | 'unassigned'
  | 'failed'
  | 'unclear'
  | 'task_created';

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
  /** linked 時是對應到的任務；criteria_added 時是被加上新條件的任務；task_created 時是新建立的任務 */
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

/** AI 比對「新任務／新 branch」與本 Sprint 其他任務的結果：只提醒，不會修改任何人的任務 */
export type TaskOverlapRelation = 'duplicate' | 'overlap' | 'conflict';

export interface TaskOverlapFinding {
  taskId: string;
  title: string;
  assigneeId: string;
  relation: TaskOverlapRelation;
  reason: string;
}

/** AI 建議「新任務可能要先等哪個任務完成」：只是建議，不會自動修改任何任務 */
export interface PrerequisiteSuggestion {
  taskId: string;
  title: string;
  assigneeId: string;
  /** 建議的前置任務目前的狀態（TaskState） */
  state: string;
  reason: string;
}

/** 新增任務前的檢查（POST /sprints/{id}/tasks/check）：不會建立任何東西；checked=false 表示 AI 沒有執行（沒有其他任務、或暫時無法使用） */
export interface TaskOverlapCheck {
  checked: boolean;
  summary: string;
  findings: TaskOverlapFinding[];
  /** AI 建議先完成的任務（舊版後端沒有這個欄位，所以是選填） */
  suggestedPrerequisites?: PrerequisiteSuggestion[];
  /** 新增任務時填了 branch：AI 讀取 branch 的 commit 草擬的驗收條件（沒有 branch、讀不到時為空；舊版後端沒有這個欄位） */
  suggestedCriteria?: string[];
  /** 沒辦法依 branch 草擬時的簡短說明（例如找不到 branch、還沒有 commit、AI 檢查次數已達上限）；沒有問題時為空字串 */
  branchNote?: string;
}

/** 從 branch 建立任務（POST /github/branch-checks/{id}/create-task）的結果 */
export interface CreateTaskFromBranchResult {
  task: Task;
  check: BranchCheck;
  /** 建立時 AI 發現與其他任務重複、重疊或衝突的地方（只提醒，已通知相關負責人） */
  overlaps: TaskOverlapFinding[];
  /** AI 草擬不可用時（出錯或 AI 檢查次數已達上限），標題與驗收條件改用 PR 標題或 commit 訊息 */
  usedFallback: boolean;
  /** 已經存成新任務前置任務的 AI 建議（理由為「AI 建議」；舊版後端沒有這個欄位） */
  suggestedPrerequisites?: PrerequisiteSuggestion[];
}
