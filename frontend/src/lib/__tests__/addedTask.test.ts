import { describe, expect, it } from 'vitest';
import type { Member, Sprint, Task } from '@/types';
import { canDeleteAddedTask, isAddedTask, showsAddedMark } from '../addedTask';

const task = (over: Partial<Task>) => ({ epic: '手動任務', story: '家寧 新增', state: 'TODO', assigneeId: 'm2', ...over }) as Task;
const leader = { id: 'm1', role: 'Leader' } as Member;
const owner = { id: 'm2', role: 'Member' } as Member;
const other = { id: 'm3', role: 'Member' } as Member;

describe('新增的任務', () => {
  it('手動任務與延伸任務都算新增的任務，規劃產生的不算', () => {
    expect(isAddedTask(task({ epic: '手動任務' }))).toBe(true);
    expect(isAddedTask(task({ epic: '延伸任務' }))).toBe(true);
    expect(isAddedTask(task({ epic: 'Sprint 2' }))).toBe(false);
    expect(isAddedTask(task({ epic: undefined }))).toBe(false);
  });

  it('Leader 在規劃頁新增的草稿（story 是「Leader 新增」）是規劃的一部分，不算新增的任務', () => {
    expect(isAddedTask(task({ story: 'Leader 新增' }))).toBe(false);
    expect(showsAddedMark(task({ story: 'Leader 新增' }))).toBe(false);
    expect(canDeleteAddedTask(task({ story: 'Leader 新增' }), leader)).toBe(false);
  });

  it('只有手動任務顯示「新增的任務」標示；延伸任務有自己的標示，不會兩個標示同時出現', () => {
    expect(showsAddedMark(task({ epic: '手動任務' }))).toBe(true);
    expect(showsAddedMark(task({ epic: '延伸任務' }))).toBe(false);
    expect(showsAddedMark(task({ epic: 'Sprint 2' }))).toBe(false);
  });
});

describe('canDeleteAddedTask（規則同後端）', () => {
  it('負責人與 Leader 可以刪除，其他成員不行', () => {
    expect(canDeleteAddedTask(task({}), owner)).toBe(true);
    expect(canDeleteAddedTask(task({}), leader)).toBe(true);
    expect(canDeleteAddedTask(task({}), other)).toBe(false);
    expect(canDeleteAddedTask(task({}), undefined)).toBe(false);
  });

  it('延伸任務也可以刪除', () => {
    expect(canDeleteAddedTask(task({ epic: '延伸任務' }), owner)).toBe(true);
  });

  it.each(['ASSIGNED', 'TODO', 'IN_PROGRESS', 'IN_REVIEW'] as const)('%s 可以刪除', (state) => {
    expect(canDeleteAddedTask(task({ state }), owner)).toBe(true);
  });

  it.each(['DONE', 'DEFERRED', 'DRAFT', 'PENDING_MEMBER'] as const)('%s 不能刪除', (state) => {
    expect(canDeleteAddedTask(task({ state }), owner)).toBe(false);
    expect(canDeleteAddedTask(task({ state }), leader)).toBe(false);
  });

  it('後端算好的 added 優先於 epic 推斷', () => {
    expect(isAddedTask(task({ epic: 'Sprint 2', added: true }))).toBe(true);
    expect(isAddedTask(task({ epic: '手動任務', added: false }))).toBe(false);
    expect(canDeleteAddedTask(task({ epic: 'Sprint 2', added: true }), owner)).toBe(true);
    expect(canDeleteAddedTask(task({ added: false }), owner)).toBe(false);
  });

  it('Sprint 已結束不能刪除；進行中或規劃中可以', () => {
    expect(canDeleteAddedTask(task({}), owner, { status: 'closed' } as Sprint)).toBe(false);
    expect(canDeleteAddedTask(task({}), leader, { status: 'closed' } as Sprint)).toBe(false);
    expect(canDeleteAddedTask(task({}), owner, { status: 'active' } as Sprint)).toBe(true);
    expect(canDeleteAddedTask(task({}), owner, { status: 'planning' } as Sprint)).toBe(true);
  });

  it('不是新增的任務不能用這個按鈕（規劃中的刪除流程另外處理）', () => {
    expect(canDeleteAddedTask(task({ epic: 'Sprint 2' }), owner)).toBe(false);
    expect(canDeleteAddedTask(task({ epic: 'Sprint 2' }), leader)).toBe(false);
  });
});
