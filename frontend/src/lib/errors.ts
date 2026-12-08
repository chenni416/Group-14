import { ApiError } from '@/types';

/** 錯誤代碼 → 使用者可以做什麼、或要找誰（後端的 message 已經說明發生了什麼，這裡補「接下來怎麼辦」） */
const HINTS: Record<string, string> = {
  AI_NOT_CONFIGURED: '請通知 Leader 檢查後端的 ANTHROPIC_API_KEY',
  AI_RATE_LIMITED: 'AI 檢查太頻繁了，請等一分鐘再試',
  AI_TIMEOUT: '可以直接重試，通常是 AI 服務暫時比較慢',
  AI_UNAVAILABLE: '請稍後再試，持續發生的話請通知 Leader',
  AI_BAD_OUTPUT: '請重試一次',
  AI_REFUSED: '請調整內容後再試',
  GITHUB_UNAVAILABLE: '請稍後再試，或確認 GitHub 沒有發生故障',
  GITHUB_NOT_CONFIGURED: '請通知 Leader 完成 GitHub 設定',
  NETWORK_ERROR: '請確認網路連線，以及後端有沒有在執行',
  TIMEOUT: '請先重新整理頁面確認有沒有成功，不要馬上重複操作；常常發生的話請通知 Leader',
  FORBIDDEN: '這個操作只有負責人或 Leader 可以做；如果你覺得應該可以，請通知 Leader',
  CONFLICT: '資料剛剛被別人改過，請重新整理頁面後再試一次',
  DUPLICATE_TASK: '如果真的要再加一個，請把標題改得不一樣，或過幾秒再新增',
  INVALID_STATE: '任務目前的狀態不能做這個操作，請重新整理頁面確認任務現在的狀態',
  NO_DELIVERY: '請先開 PR（會自動同步），再請 AI 檢查',
  NO_ACCEPTANCE_CRITERIA: '請 Leader 先為這個任務補上驗收條件',
  VALIDATION_ERROR: '請檢查有沒有漏填或填得太短、太長',
};

export interface FriendlyError {
  message: string;
  /** 接下來可以做什麼；沒有時為 undefined */
  hint?: string;
  /** AI 或外部服務的暫時性問題，重試通常有用 */
  retryable: boolean;
}

const RETRYABLE = new Set(['AI_RATE_LIMITED', 'AI_TIMEOUT', 'AI_UNAVAILABLE', 'AI_BAD_OUTPUT', 'GITHUB_UNAVAILABLE', 'NETWORK_ERROR', 'TIMEOUT']);

/** 把錯誤整理成「發生什麼＋怎麼辦」，不顯示 401、502 這類技術代碼 */
export function friendlyError(err: unknown): FriendlyError {
  if (err instanceof ApiError) {
    return { message: err.message, hint: HINTS[err.code], retryable: RETRYABLE.has(err.code) };
  }
  return { message: err instanceof Error ? err.message : '發生未知錯誤', retryable: false };
}

/** 一行文字（toast 用） */
export function errorText(err: unknown): string {
  const { message, hint } = friendlyError(err);
  return hint ? `${message}（${hint}）` : message;
}
