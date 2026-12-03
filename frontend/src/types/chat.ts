export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  sources?: string[];
  /** 這則回覆新增到 Prompt 的內容 */
  promptAddition?: string;
  promptVersion?: number;
}

/** 一個 Prompt 版本針對哪幾條驗收條件，以及產生當下已經確認完成的條件 */
export interface PromptMeta {
  /** 這一版要完成的驗收條件（0 起算的位置）；null 代表全部 */
  scope: number[] | null;
  /** 產生這一版時已經確認完成的條件；之後驗收進度變了，畫面會提示要不要重新產生 */
  done: number[];
}

export interface PromptState {
  /** 每個版本完整的 Prompt 行 */
  versions: string[][];
  /** 目前採用的版本索引 */
  current: number;
  /** 每個版本的範圍與產生時的進度，順序與 versions 相同 */
  meta?: PromptMeta[];
}
