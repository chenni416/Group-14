/** 模擬資料版的刪除規則要和後端一致：啟動後的任務不能刪；上輪任務可以決定移除 */
import { describe, expect, it } from 'vitest';
import { mockServices } from '../index';

describe('mock：刪除任務與上輪任務移除', () => {
  it('進行中 Sprint 的任務不能刪除，只能延後', async () => {
    await expect(mockServices.tasks.remove('S-212')).rejects.toMatchObject({ status: 409, code: 'INVALID_STATE' });
  });

  it('上輪任務可以設為移除，再改回延後', async () => {
    await expect(mockServices.tasks.setCarry('S-212', { carry: true, remove: true })).rejects.toThrow('移除時 carry 需為 false');
    const removed = await mockServices.tasks.setCarry('S-212', { carry: false, remove: true });
    expect([removed.carry, removed.carryRemove]).toEqual([false, true]);
    const deferred = await mockServices.tasks.setCarry('S-212', { carry: false });
    expect([deferred.carry, deferred.carryRemove]).toEqual([false, false]);
  });
});
