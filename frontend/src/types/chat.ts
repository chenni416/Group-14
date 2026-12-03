export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  sources?: string[];
  /** AI 建議的新版整份 Prompt（只在剛收到的回覆裡，負責人看過差異後決定要不要套用） */
  promptRevision?: string[];
  /** 已不使用（舊的對話紀錄仍可能有） */
  promptAddition?: string;
  promptVersion?: number;
}

/** 一個 Prompt 版本針對哪幾條驗收條件，以及產生當下已經確認完成的條件 */
export interface PromptMeta {
  /** 這一版要完成的驗收條件（0 起算的位置）；null 代表全部 */
  scope: number[] | null;
  /** 產生這一版時已經確認完成的條件；之後驗收進度變了，畫面會提示要不要重新產生 */
  done: number[];
  /** 這一版是負責人修改過（或套用了 AI 建議）的；重新產生會取代它 */
  edited?: boolean;
}

export interface PromptState {
  /** 每個版本完整的 Prompt 行 */
  versions: string[][];
  /** 目前採用的版本索引 */
  current: number;
  /** 每個版本的範圍與產生時的進度，順序與 versions 相同 */
  meta?: PromptMeta[];
}
