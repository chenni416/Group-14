/** 示範資料（mock）刪除任務的規則：同後端 task_edit_flow.remove_task */
import { beforeEach, describe, expect, it } from 'vitest';
import { createTaskRecord, db } from '@/mocks/db';
import { ApiError } from '@/types';
import { github } from '../workspace';
import { tasks } from '../tasks';

function addTask(over: Partial<Parameters<typeof createTaskRecord>[1]>) {
  const record = createTaskRecord(db.project, {
    id: 'S-399',
    title: '測試用新增的任務',
    domain: 'FE',
    storyPoints: 2,
    assigneeId: 'm2',
    state: 'TODO',
    epic: '手動任務',
    ...over,
  });
  db.tasks.push(record);
  return record;
}

const asUser = (id: string) => {
  db.sessionUserId = id;
};
const leaderId = () => db.members.find((m) => m.role === 'Leader')!.id;
const plainMembers = () => db.members.filter((m) => m.role !== 'Leader');

beforeEach(() => {
  db.tasks = db.tasks.filter((t) => t.id !== 'S-399' && t.id !== 'S-398');
  asUser(leaderId());
});

describe('mock tasks.remove', () => {
  it('示範資料帶有一個手動新增的任務，toTask 帶著 added', async () => {
    expect(db.tasks.some((t) => t.epic === '手動任務')).toBe(true);
    const all = await tasks.list();
    expect(all.find((t) => t.epic === '手動任務')?.added).toBe(true);
    expect(all.find((t) => t.epic === 'Sprint 2')?.added).toBe(false);
  });

  it('Leader 在規劃頁新增的草稿不算新增的任務：成員不能刪', async () => {
    addTask({ story: 'Leader 新增', state: 'DRAFT' });
    asUser(plainMembers()[0]!.id);
    await expect(tasks.remove('S-399')).rejects.toMatchObject({ status: 403 });
  });

  it('Sprint 已結束不能刪除（409）', async () => {
    const record = addTask({});
    const sprint = db.sprints.find((s) => s.id === record.sprintId)!;
    const status = sprint.status;
    sprint.status = 'closed';
    try {
      await expect(tasks.remove('S-399')).rejects.toMatchObject({ status: 409, code: 'INVALID_STATE' });
    } finally {
      sprint.status = status;
    }
  });

  it('負責人可以刪除自己新增的任務；Leader 也可以', async () => {
    const member = plainMembers()[0]!;
    addTask({ assigneeId: member.id });
    asUser(member.id);
    await tasks.remove('S-399');
    expect(db.tasks.some((t) => t.id === 'S-399')).toBe(false);

    addTask({ assigneeId: member.id });
    asUser(leaderId());
    await tasks.remove('S-399');
    expect(db.tasks.some((t) => t.id === 'S-399')).toBe(false);
  });

  it('其他成員不能刪除（403）', async () => {
    const [memberA, memberB] = plainMembers();
    addTask({ assigneeId: memberA!.id });
    asUser(memberB!.id);
    await expect(tasks.remove('S-399')).rejects.toMatchObject({ status: 403, code: 'FORBIDDEN' });
    expect(db.tasks.some((t) => t.id === 'S-399')).toBe(true);
  });

  it('已完成的新增任務不能刪除（409）', async () => {
    addTask({ state: 'DONE' });
    const err = await tasks.remove('S-399').catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 409, code: 'INVALID_STATE' });
  });

  it('不是新增的任務維持原規則：只有 Leader', async () => {
    const planned = db.tasks.find((t) => t.epic === 'Sprint 2')!;
    asUser(plainMembers()[0]!.id);
    await expect(tasks.remove(planned.id)).rejects.toMatchObject({ status: 403 });
  });

  it('刪除後，其他任務對它的依賴一併移除', async () => {
    addTask({});
    const dependent = addTask({ id: 'S-398', dependsOn: [{ id: 'S-399', reason: '要先完成' }] });
    await tasks.remove('S-399');
    expect(dependent.dependsOn).toEqual([]);
  });

  it('對應到它的 branch 檢查回到「無法判斷」，可以再處理', async () => {
    const linked = (await github.branchChecks()).find((c) => c.status === 'linked' && c.matchedTaskId)!;
    // 示範資料裡那個檢查對應的任務，改成「新增的任務」再刪除
    const target = db.tasks.find((t) => t.id === linked.matchedTaskId)!;
    Object.assign(target, { epic: '手動任務', state: 'TODO' });
    await tasks.remove(target.id);
    const after = (await github.branchChecks()).find((c) => c.id === linked.id)!;
    expect(after.matchedTaskId).toBeNull();
    expect(after.status).toBe('unclear');
  });
});
