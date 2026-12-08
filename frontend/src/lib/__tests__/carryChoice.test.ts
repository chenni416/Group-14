/** 上輪未完成任務的三種決定（帶入、延後、移除）與 API 輸入的轉換 */
import { describe, expect, it } from 'vitest';
import { carryChoiceOf, carryInputOf } from '../planning';

describe('carryChoiceOf / carryInputOf', () => {
  it('依 carry 與 carryRemove 判斷決定', () => {
    expect(carryChoiceOf({ carry: null, carryRemove: false })).toBe('');
    expect(carryChoiceOf({ carry: true, carryRemove: false })).toBe('carry');
    expect(carryChoiceOf({ carry: false, carryRemove: false })).toBe('defer');
    expect(carryChoiceOf({ carry: false, carryRemove: true })).toBe('remove');
  });

  it('移除送 carry=false、remove=true；改回延後會清掉移除', () => {
    expect(carryInputOf('remove')).toEqual({ carry: false, remove: true });
    expect(carryInputOf('defer')).toEqual({ carry: false, remove: false });
    expect(carryInputOf('carry')).toEqual({ carry: true });
  });
});
