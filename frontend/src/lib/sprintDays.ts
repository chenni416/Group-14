import type { Sprint } from '@/types';

/**
 * Sprint 剩餘天數（S-252）。
 * 用使用者電腦的「日曆日」計算，不含今天：結束日前一天是 1，結束日當天是 0（今天截止），結束日隔天起是 -1、-2…
 * 不用 UTC（台灣早上 8 點前會被算成前一天），也不用時分秒（避免 ceil 讓結束後隔天變成「今天截止」）。
 */
const DAY = 86_400_000;

/** YYYY-MM-DD 當地日期的 00:00 */
const localDay = (iso: string) => {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y ?? 0, (m ?? 1) - 1, d ?? 1).getTime();
};
const startOfToday = (now: Date) => new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();

export function sprintDaysLeft(endDate: string, now: Date = new Date()): number {
  return Math.round((localDay(endDate) - startOfToday(now)) / DAY);
}

export interface DaysLeftInfo {
  /** 例如「還剩 5 天」 */
  text: string;
  tone: 'sky' | 'orange' | 'neutral';
}

/** 顯示用文字；Sprint 已結束（Leader 按了結束 Sprint）時不再倒數 */
export function daysLeftInfo(sprint: Pick<Sprint, 'endDate' | 'status'>, now: Date = new Date()): DaysLeftInfo {
  if (sprint.status === 'closed') return { text: '已結束', tone: 'neutral' };
  const left = sprintDaysLeft(sprint.endDate, now);
  if (left > 0) return { text: `還剩 ${left} 天`, tone: 'sky' };
  if (left === 0) return { text: '今天截止', tone: 'orange' };
  return { text: `已超過結束日 ${-left} 天`, tone: 'orange' };
}
