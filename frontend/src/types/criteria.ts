/** 驗收條件的修改與建議（Leader 直接改；負責人與審查者只能建議，由 Leader 決定） */
export type CriteriaOp = 'replace' | 'add' | 'remove';

export interface CriteriaChange {
  id: string;
  taskId: string;
  /** edit＝成員直接修改（立刻生效）；suggestion＝舊版留下的建議（不會再產生） */
  kind: 'edit' | 'suggestion';
  op: CriteriaOp;
  /** replace、remove 的是第幾條（0 起算）；add 為 null */
  position: number | null;
  oldText: string;
  newText: string;
  reason: string;
  /** applied＝已生效；pending、declined 只會出現在舊版留下的建議 */
  status: 'pending' | 'applied' | 'declined';
  requestedBy: string;
  decidedBy: string | null;
  decidedNote: string;
  createdAt: string;
  decidedAt: string | null;
  /** 生效時的修改次數（每個任務各自計算） */
  revision: number | null;
}

export interface CriteriaChangeInput {
  op: CriteriaOp;
  position?: number | null;
  text?: string;
  /** 為什麼要改（選填）：填了會留在紀錄裡，也會通知相關的人 */
  reason?: string;
}
