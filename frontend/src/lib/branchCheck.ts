import { AlertCircle, AlertTriangle, CopyPlus, HelpCircle, Link2, ListPlus, Loader2, UserX, XCircle, type LucideIcon } from 'lucide-react';
import type { Tone } from '@/lib/constants';
import type { BranchCheckStatus, TaskOverlapRelation } from '@/types';

/** 新 branch 檢查的狀態：除了顏色，還有圖示與文字，色盲或黑白列印也看得出差別 */
export const BRANCH_CHECK_STATUS: Record<BranchCheckStatus, { label: string; tone: Tone; icon: LucideIcon; hint: string }> = {
  pending: { label: '檢查中', tone: 'neutral', icon: Loader2, hint: 'AI 正在檢查這個 branch' },
  linked: { label: '已連結任務', tone: 'sky', icon: Link2, hint: '這是作者自己任務的工作，任務已連結到這個 branch' },
  criteria_added: { label: '已新增驗收條件', tone: 'violet', icon: ListPlus, hint: '不在任何任務的範圍內，新條件已加到作者最相關的任務' },
  conflict: { label: '與其他任務衝突', tone: 'red', icon: AlertTriangle, hint: '與別人的任務重複或衝突；只提醒，不會修改別人的任務' },
  needs_attention: { label: '需要確認', tone: 'orange', icon: AlertCircle, hint: 'AI 沒有自動處理（例如那是別人的任務、或任務已經有別的 branch），請作者或 Leader 確認' },
  unassigned: { label: '找不到對應成員', tone: 'orange', icon: UserX, hint: '作者不是專案成員，所以不會修改任何任務' },
  failed: { label: '檢查失敗', tone: 'red', icon: XCircle, hint: '這次檢查沒有成功，可以重新檢查' },
  unclear: { label: '無法判斷', tone: 'neutral', icon: HelpCircle, hint: '內容不足以判斷，補充說明後可以重新檢查' },
  task_created: { label: '已建立任務', tone: 'sky', icon: CopyPlus, hint: '沒有任務可以對應，已從這個 branch 建立新任務' },
};

/** 可以從 branch 建立任務的狀態：沒有任何任務可對應（找不到成員、或內容無法判斷） */
export const BRANCH_CHECK_CAN_CREATE_TASK: readonly BranchCheckStatus[] = ['unassigned', 'unclear'];

/** 「延伸任務」：從 branch 建立的任務（後端用 epic 欄位標示） */
export const EXTENSION_EPIC = '延伸任務';

export const TASK_OVERLAP_RELATION: Record<TaskOverlapRelation, { label: string; tone: Tone; icon: LucideIcon }> = {
  duplicate: { label: '可能重複', tone: 'red', icon: CopyPlus },
  overlap: { label: '範圍重疊', tone: 'orange', icon: AlertCircle },
  conflict: { label: '可能衝突', tone: 'red', icon: AlertTriangle },
};

/** 需要有人看一眼的狀態（入口按鈕上顯示數量） */
export const BRANCH_CHECK_ATTENTION: readonly BranchCheckStatus[] = ['conflict', 'needs_attention', 'unassigned', 'failed', 'unclear'];
