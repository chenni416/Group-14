import type { AcceptanceItemState, Delivery } from './acceptance';
import type { Domain } from './member';
import type { ReviewPolicy } from './review-policy';

export type TaskState =
  | 'DRAFT'
  | 'AI_DRAFT'
  | 'PENDING_MEMBER'
  | 'RETURNED'
  | 'ASSIGNED'
  | 'TODO'
  | 'IN_PROGRESS'
  | 'IN_REVIEW'
  | 'DONE'
  /** 延後到下個 Sprint */
  | 'DEFERRED';

export const BOARD_STATES = ['TODO', 'IN_PROGRESS', 'IN_REVIEW', 'DONE'] as const satisfies readonly TaskState[];
export type BoardState = (typeof BOARD_STATES)[number];

export const DRAFT_STATES: readonly TaskState[] = ['AI_DRAFT', 'DRAFT'];

/** Leader 可在 Planning Studio 修改的狀態（草稿與協商退回） */
export const EDITABLE_PLAN_STATES: readonly TaskState[] = ['AI_DRAFT', 'DRAFT', 'RETURNED'];

/** 帶入／延後決定的成員確認：待確認、已接受、協商退回 */
export type CarryStatus = 'pending' | 'accepted' | 'returned';

export interface PullRequest {
  number: number;
  status: 'open' | 'merged' | 'closed';
  url?: string | null;
  /** CI 結果；還在執行時為 none */
  tests?: 'passed' | 'failed' | 'none' | null;
  changedFiles?: string[] | null;
  /** PR 說明 */
  summary?: string | null;
  /** PR 目前最新的 commit；AI 驗收檢查用它判斷結果是否過期 */
  headSha?: string | null;
  /** 以下由 GitHub 同步提供（示範資料沒有） */
  title?: string | null;
  draft?: boolean;
  headBranch?: string | null;
  reviewState?: 'none' | 'approved' | 'changes_requested' | 'commented';
  additions?: number;
  deletions?: number;
  syncedAt?: string | null;
}

/** 協商針對的項目 */
export type NegotiateTarget = 'scope' | 'ac' | 'points' | 'assignee' | 'other';

export interface Negotiation {
  byId: string;
  reason: string;
  suggestId: string | null;
  target?: NegotiateTarget;
}

/** 成員對「延後或調整」的回覆 */
export interface PlanConfirm {
  memberId: string;
  status: 'agree' | 'object';
  note: string;
  at: string;
}

/** 協商退回當下的內容，用來列出 Leader 修改了哪些地方 */
export interface ReturnSnapshot {
  title: string;
  acceptanceCriteria: string[];
  storyPoints: number;
  storyPointsReason: string;
  assigneeId: string;
  policy: ReviewPolicy;
}

export interface Task {
  id: string;
  sprintId: number;
  title: string;
  description: string;
  domain: Domain;
  tags: string[];
  storyPoints: number;
  storyPointsReason: string;
  acceptanceCriteria: string[];
  epic: string;
  story: string;
  origin: 'ai' | 'human';
  /** Leader 是否調整過 AI 建議 */
  edited: boolean;
  state: TaskState;
  assigneeId: string;
  suggestedAssigneeId: string | null;
  suggestReason: string;
  policy: ReviewPolicy;
  policyReason: string;
  reviewerId: string | null;
  approvals: string[];
  claimedAt: string | null;
  reviewStartedAt: string | null;
  pr: PullRequest | null;
  branch: string;
  negotiation: Negotiation | null;
  /** 來源句：任務來自會議紀錄的哪一句 */
  source: string;
  /** 由延續事項帶入（延後 / 跨 Sprint） */
  carryTag: 'deferred' | 'multi' | null;
  /** 需要延續一個 Sprint 以上 */
  multiSprint: boolean;
  /** 驗收條件已套用待釐清問題的回答 */
  clarified: boolean;
  /** 上輪未完成任務的決定：true 帶入下一個 Sprint、false 延後、null 尚未決定 */
  carry: boolean | null;
  /** 上輪未完成任務決定移除（此時 carry 為 false）：啟動 Sprint 時刪除 */
  carryRemove: boolean;
  /** 帶入時改派的負責人（啟動 Sprint 時套用）；null 表示維持原負責人 */
  carryAssigneeId: string | null;
  /** Leader 重新評估的本輪完成剩餘工作所需點數；null 表示沿用原點數 */
  carryPoints: number | null;
  /** 送出派工後，成員對帶入／延後決定的確認狀態；null 表示尚未送出 */
  carryStatus: CarryStatus | null;
  /** 前置任務（需先完成）：規劃時 AI 帶入、Leader 確認的相依，附原因 */
  dependsOn: { id: string; reason: string }[];
  returnSnapshot: ReturnSnapshot | null;
  /** 延後前的狀態，用來恢復 */
  prevState: TaskState | null;
  /** G1：任務範圍與責任 */
  scope: string;
  outOfScope: string;
  responsibility: string;
  /** G1：預期交付成果 */
  deliverables: string[];
  /** G2：成員對延後或調整的回覆 */
  planConfirms: PlanConfirm[];
  /** G5：GitHub 偵測到 PR 後自動填入的交付內容 */
  delivery: Delivery | null;
  /** 怎麼完成的：現在一律由 GitHub PR 合併判定（github_merge）；review 是舊資料 */
  completionSource?: 'review' | 'github_merge' | null;
  /** 每條驗收條件的 AI 判斷，順序同 acceptanceCriteria；沒有的位置視為還沒檢查 */
  acceptanceItems?: AcceptanceItemState[];
  /** 新 branch 的 AI 檢查加上的驗收條件文字（仍在驗收條件裡的）；用來標示「AI 新增」 */
  aiAddedCriteria?: string[];
  /** 新增的任務（手動新增、從 branch 建立）：後端算好的欄位；Leader 在規劃頁新增的草稿不算。舊版後端沒有這個欄位時由 epic 推斷 */
  added?: boolean;
}

export interface UpdateTaskInput {
  title?: string;
  storyPoints?: number;
  storyPointsReason?: string;
  /** 空字串表示未指派 */
  assigneeId?: string;
  acceptanceCriteria?: string[];
  policy?: ReviewPolicy;
  multiSprint?: boolean;
  scope?: string;
  outOfScope?: string;
  responsibility?: string;
  deliverables?: string[];
}

export interface CreateTaskInput {
  title: string;
  domain: Domain;
  storyPoints: number;
  storyPointsReason: string;
  /** 空字串表示未指派，核准前檢查會擋下 */
  assigneeId: string;
  acceptanceCriteria: string[];
  policy: ReviewPolicy;
  source: string;
}

/** 派工後或 Sprint 進行中手動新增任務（Active Board、Sprint 規劃的派工追蹤） */
export interface AddSprintTaskInput {
  title: string;
  domain: Domain;
  storyPoints: number;
  /** 空字串表示指派給自己；成員只能指派給自己 */
  assigneeId: string;
  /** 空白的會略過；全部空白時依領域補預設驗收條件 */
  acceptanceCriteria: string[];
  description: string;
  /**
   * 選填：已經有自己的 branch 時填實際的名稱，系統就用它追蹤這個任務；留空則用系統建議的名稱。
   * 不會更改 GitHub 上的任何 branch；名稱不合法或已被別的任務使用時，後端會回傳說明
   */
  branch?: string | null;
  /** 選填：這個任務要先等哪些任務完成（任務編號，最多 5 個；已完成、已延後或不存在的會被後端拒絕） */
  dependsOn?: string[];
  /**
   * 選填：acceptanceCriteria 裡由 AI 依 branch 的實際內容草擬的那幾條（必須是 acceptanceCriteria 的子集）。
   * 後端會標示「AI 新增」，驗收分頁與任務卡就會顯示
   */
  aiAddedCriteria?: string[];
}

export interface NegotiateInput {
  reason: string;
  suggestId: string | null;
  target?: NegotiateTarget;
}

/** 協商退回後，Leader 編輯並重新派工 */
export interface ReviseTaskInput {
  title: string;
  storyPoints: number;
  acceptanceCriteria: string[];
  assigneeId: string;
  policy: ReviewPolicy;
}

/** 上輪未完成任務：帶入、延後或移除，帶入時可改派並重新評估點數（assigneeId、points 省略表示不變） */
export interface SetCarryInput {
  carry: boolean | null;
  /** true：移除，啟動 Sprint 時刪除（carry 需為 false）；省略表示不移除 */
  remove?: boolean;
  assigneeId?: string | null;
  points?: number;
}
