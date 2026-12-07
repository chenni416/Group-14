/**
 * S-252：Sprint 剩餘天數。用 new Date(年, 月, 日, 時) 建立「使用者電腦的當地時間」，
 * 所以不管 CI 在哪個時區跑，結果都一樣。
 */
import { describe, expect, it } from 'vitest';
import { daysLeftInfo, sprintDaysLeft } from '@/lib/sprintDays';

const END = '2026-12-14';
const at = (day: number, hour = 12) => new Date(2026, 11, day, hour); // 12 月

describe('sprintDaysLeft：不含今天', () => {
  it('結束前一週：12/7 到 12/14 還剩 7 天', () => {
    expect(sprintDaysLeft(END, at(7))).toBe(7);
  });
  it('結束日前一天是 1，結束日當天是 0，不管幾點', () => {
    expect(sprintDaysLeft(END, at(13, 23))).toBe(1);
    expect(sprintDaysLeft(END, at(14, 0))).toBe(0);
    expect(sprintDaysLeft(END, at(14, 23))).toBe(0);
  });
  it('台灣清晨（UTC 還是前一天）也照當地日期算', () => {
    expect(sprintDaysLeft(END, at(14, 7))).toBe(0);
  });
  it('結束日隔天是 -1，再隔天是 -2', () => {
    expect(sprintDaysLeft(END, at(15, 1))).toBe(-1);
    expect(sprintDaysLeft(END, at(16))).toBe(-2);
  });
  it('跨月份與跨年', () => {
    expect(sprintDaysLeft('2027-01-02', new Date(2026, 11, 31, 9))).toBe(2);
  });
});

describe('daysLeftInfo：顯示文字', () => {
  const active = { endDate: END, status: 'active' as const };
  it('還沒結束', () => {
    expect(daysLeftInfo(active, at(7))).toEqual({ text: '還剩 7 天', tone: 'sky' });
  });
  it('結束日前一天還剩 1 天，當天顯示今天截止', () => {
    expect(daysLeftInfo(active, at(13)).text).toBe('還剩 1 天');
    expect(daysLeftInfo(active, at(14))).toEqual({ text: '今天截止', tone: 'orange' });
  });
  it('結束日隔天不會顯示「今天截止」（舊算法的 bug）', () => {
    expect(daysLeftInfo(active, at(15, 1)).text).toBe('已超過結束日 1 天');
    expect(daysLeftInfo(active, at(16)).text).toBe('已超過結束日 2 天');
  });
  it('Leader 已結束 Sprint 就不倒數', () => {
    expect(daysLeftInfo({ endDate: END, status: 'closed' }, at(10))).toEqual({ text: '已結束', tone: 'neutral' });
  });
});
