import { findTask, notify, nowIso, sessionUser, uid } from '@/mocks/db';
import { ApiError, EMPTY_ITEM, type CriteriaChange, type CriteriaChangeInput } from '@/types';
import type { CriteriaService } from '../contracts';
import { respond } from './utils';

/** 原型的記憶體資料：規則與後端 app/services/criteria_change.py 相同（簡化版） */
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
  if (task.state === 'IN_REVIEW') task.approvals = [];
  change.status = 'applied';
  change.revision = Math.max(0, ...changes.filter((c) => c.taskId === taskId && c.status === 'applied').map((c) => c.revision ?? 0)) + 1;
}

export const criteria: CriteriaService = {
  list: (taskId) => respond(() => changes.filter((c) => c.taskId === taskId).reverse()),

  propose: (taskId, input: CriteriaChangeInput) =>
    respond(() => {
      const task = findTask(taskId);
      const user = sessionUser();
      const isLeader = user.role === 'Leader';
      if (!isLeader && user.id !== task.assigneeId) throw new ApiError('只有 Leader、任務負責人或審查者可以修改或建議修改驗收條件', 403);
      if (!EDITABLE.includes(task.state)) throw new ApiError('這個任務目前不能修改驗收條件');
      if (input.reason.trim().length < 2) throw new ApiError('請說明為什麼要修改');
      const text = (input.text ?? '').trim();
      if (input.op !== 'remove' && (text.length < 2 || task.acceptanceCriteria.includes(text))) throw new ApiError('驗收條件請寫 2 個字以上，而且不能和別條重複');
      if (input.op !== 'add' && (input.position == null || !task.acceptanceCriteria[input.position])) throw new ApiError('找不到這條驗收條件', 404);
      if (input.op === 'remove' && task.acceptanceCriteria.length <= 1) throw new ApiError('至少要保留一條驗收條件');
      const change: CriteriaChange = {
        id: `cc-${uid()}`,
        taskId,
        kind: isLeader ? 'edit' : 'suggestion',
        op: input.op,
        position: input.op === 'add' ? null : (input.position ?? null),
        oldText: input.op === 'add' ? '' : (task.acceptanceCriteria[input.position ?? 0] ?? ''),
        newText: input.op === 'remove' ? '' : text,
        reason: input.reason.trim(),
        status: 'pending',
        requestedBy: user.id,
        decidedBy: null,
        decidedNote: '',
        createdAt: nowIso(),
        decidedAt: null,
        revision: null,
      };
      changes.push(change);
      if (isLeader) {
        apply(taskId, change);
        change.decidedBy = user.id;
        change.decidedAt = change.createdAt;
        notify(task.assigneeId, 'info', taskId, user.id, `驗收條件已修改：${change.reason}`);
      }
      return change;
    }),

  decide: (taskId, changeId, accept, note = '') =>
    respond(() => {
      const user = sessionUser();
      if (user.role !== 'Leader') throw new ApiError('只有 Leader 可以決定要不要採用建議', 403);
      const change = changes.find((c) => c.id === changeId && c.taskId === taskId);
      if (!change) throw new ApiError('找不到這個建議', 404);
      if (change.status !== 'pending') throw new ApiError('這個建議已經處理過了', 409);
      const task = findTask(taskId);
      if (accept) {
        if (change.op !== 'add' && task.acceptanceCriteria[change.position ?? -1] !== change.oldText) throw new ApiError('這條驗收條件在建議之後已經被改過了，請對方重新建議', 409);
        apply(taskId, change);
      } else {
        change.status = 'declined';
      }
      Object.assign(change, { decidedBy: user.id, decidedAt: nowIso(), decidedNote: note.trim() });
      notify(change.requestedBy, 'info', taskId, user.id, accept ? `驗收條件已修改：${change.reason}` : `你建議的修改沒有採用${note ? `：${note}` : ''}`);
      return change;
    }),
};
