import { findTask, notify, nowIso, sessionUser, uid } from '@/mocks/db';
import { ApiError, EMPTY_ITEM, type CriteriaChange, type CriteriaChangeInput } from '@/types';
import type { CriteriaService } from '../contracts';
import { respond } from './utils';

/** 原型的記憶體資料：規則與後端 app/services/criteria_change.py 相同（簡化版）：每位成員都可以直接修改 */
const changes: CriteriaChange[] = [];
const EDITABLE = ['ASSIGNED', 'TODO', 'IN_PROGRESS', 'IN_REVIEW'];

function apply(taskId: string, change: CriteriaChange) {
  const task = findTask(taskId);
  const criteria = [...task.acceptanceCriteria];
  const items = criteria.map((_, i) => task.acceptanceItems?.[i] ?? EMPTY_ITEM);
  const at = change.position ?? 0;
  if (change.op === 'replace') {
    criteria[at] = change.newText;
    items[at] = EMPTY_ITEM;
  } else if (change.op === 'add') {
    criteria.push(change.newText);
    items.push(EMPTY_ITEM);
  } else {
    criteria.splice(at, 1);
    items.splice(at, 1);
  }
  task.acceptanceCriteria = criteria;
  task.acceptanceItems = items;
  change.status = 'applied';
  change.revision = Math.max(0, ...changes.filter((c) => c.taskId === taskId && c.status === 'applied').map((c) => c.revision ?? 0)) + 1;
}

export const criteria: CriteriaService = {
  list: (taskId) => respond(() => changes.filter((c) => c.taskId === taskId).reverse()),

  propose: (taskId, input: CriteriaChangeInput) =>
    respond(() => {
      const task = findTask(taskId);
      const user = sessionUser();
      if (!EDITABLE.includes(task.state)) throw new ApiError('這個任務目前不能修改驗收條件');
      const reason = (input.reason ?? '').trim();
      const text = (input.text ?? '').trim();
      if (input.op !== 'remove' && (text.length < 2 || task.acceptanceCriteria.includes(text))) throw new ApiError('驗收條件請寫 2 個字以上，而且不能和別條重複');
      if (input.op !== 'add' && (input.position == null || !task.acceptanceCriteria[input.position])) throw new ApiError('找不到這條驗收條件', 404);
      if (input.op === 'remove' && task.acceptanceCriteria.length <= 1) throw new ApiError('至少要保留一條驗收條件');
      // 每位成員都可以直接改，立刻生效；誰改的、改了什麼留在紀錄裡
      const change: CriteriaChange = {
        id: `cc-${uid()}`,
        taskId,
        kind: 'edit',
        op: input.op,
        position: input.op === 'add' ? null : (input.position ?? null),
        oldText: input.op === 'add' ? '' : (task.acceptanceCriteria[input.position ?? 0] ?? ''),
        newText: input.op === 'remove' ? '' : text,
        reason,
        status: 'pending',
        requestedBy: user.id,
        decidedBy: user.id,
        decidedNote: '',
        createdAt: nowIso(),
        decidedAt: nowIso(),
        revision: null,
      };
      changes.push(change);
      apply(taskId, change);
      if (task.assigneeId !== user.id) notify(task.assigneeId, 'info', taskId, user.id, `驗收條件已修改${reason ? `：${reason}` : ''}`);
      return change;
    }),
};
