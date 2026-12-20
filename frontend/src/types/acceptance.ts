/** G5：驗收 */
export type AcVerdict = 'met' | 'unclear' | 'mismatch';

/** 交付內容：GitHub 同步偵測到 PR 時自動填入（mock 資料為示範用） */
export interface Delivery {
  prUrl: string;
  /** 逐項對應 Deliverables */
  deliverables: { text: string; provided: boolean }[];
  testNote: string;
  unfinished: string;
  questions: string;
  submittedAt: string;
  /** 由 GitHub 同步偵測到 PR 後自動填入 */
  auto?: boolean;
}

/**
 * 一條驗收條件目前的狀態：成員的勾選＋AI 最近一次的判斷，兩者互不影響（都存在資料庫，所有人看到同一份）。
 * 順序與 Task.acceptanceCriteria 相同；沒有的位置視為還沒勾、還沒檢查
 */
export interface AcceptanceItemState {
  /** 任何專案成員都可以勾，代表「我確認這條做到了」；只是標記，不改變任務狀態 */
  checked: boolean;
  /** 最後勾選的成員；沒勾時為 null */
  byId: string | null;
  /** 勾選的時間；沒勾時為 null */
  at: string | null;
  /** AI 最近一次的判斷；還沒檢查過為 null */
  ai: AcVerdict | null;
  /** AI 給的一句理由 */
  aiReason: string;
  aiAt: string | null;
  /** AI 檢查時 PR 的 head commit；和目前 PR 的 headSha 不同就代表結果過期了 */
  aiCommit: string | null;
  /** AI 判斷時引用的「檔案:行號」（已驗證確實出現在送給 AI 的程式碼裡） */
  aiRef: string | null;
  /** 重新判斷之前的結論；原本符合、現在變成不符時標示「比上次差」 */
  aiPrev: AcVerdict | null;
}

export const EMPTY_ITEM: AcceptanceItemState = { checked: false, byId: null, at: null, ai: null, aiReason: '', aiAt: null, aiCommit: null, aiRef: null, aiPrev: null };

export interface AcceptanceItem {
  ac: string;
  /** AI 判斷 */
  ai: AcVerdict;
  /** 證據：PR 的檔案、變更摘要或測試結果（mock） */
  evidence: string;
  /** AI 引用的「檔案:行號」（已驗證）；沒有讀到程式碼或找不到對應程式碼時為 null */
  ref?: string | null;
  /** Reviewer 調整後的判斷；null 表示沿用 AI */
  reviewer: AcVerdict | null;
  note: string;
}

/** AI 驗收檢查的整體結果 */
export interface AcceptanceCheck {
  taskId: string;
  items: AcceptanceItem[];
  /** 交付物是否齊全 */
  deliverablesComplete: boolean;
  missingDeliverables: string[];
  /** PR 與 Task Goal、Scope 的符合度說明 */
  goalMatch: { label: string; verdict: AcVerdict; detail: string }[];
  tests: 'passed' | 'failed' | 'none';
  testSummary: string;
  unfinished: string[];
  questions: string[];
  changedFiles: string[];
  /** 這次 AI 實際讀了哪些檔案的程式碼變更 */
  codeFiles?: string[];
  /** 略過的檔案與原因（敏感檔案、鎖定檔、太大…） */
  codeSkipped?: string[];
  /** 沒有讀到程式碼時的說明；空字串表示有讀到 */
  codeNote?: string;
  summary: string;
}

export type AcceptanceDecision = 'approved' | 'changes';

export interface AcceptanceRecord {
  id: string;
  taskId: string;
  items: AcceptanceItem[];
  decision: AcceptanceDecision;
  reason: string;
  reviewerId: string;
  at: string;
}

export interface SaveAcceptanceInput {
  items: Pick<AcceptanceItem, 'reviewer' | 'note'>[];
}
