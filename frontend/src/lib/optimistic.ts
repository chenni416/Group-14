import type { QueryClient, QueryKey } from '@tanstack/react-query';
import { queryKeys } from '@/lib/queryKeys';
import type { Notification, NotificationType, SetCarryInput, Task } from '@/types';

/**
 * 樂觀更新的共用小工具：先停掉正在抓的資料（避免舊資料晚一步回來蓋掉畫面），
 * 用 update 改快取，回傳失敗時還原用的函式。
 */
export async function patchCache<T>(qc: QueryClient, queryKey: QueryKey, update: (old: T) => T): Promise<() => void> {
  await qc.cancelQueries({ queryKey });
  const before = qc.getQueryData<T>(queryKey);
  if (before !== undefined) qc.setQueryData<T>(queryKey, update(before));
  return () => qc.setQueryData(queryKey, before);
}

/** 同時改好幾份快取（例如任務＋通知），回傳一次還原全部的函式 */
export async function patchAll(...patches: Promise<() => void>[]): Promise<() => void> {
  const rollbacks = await Promise.all(patches);
  return () => rollbacks.forEach((rollback) => rollback());
}

/** 把某張任務指定類型、還沒處理的通知標成已處理（和後端 store.resolve_notifications 相同） */
export const resolveNotifications = (qc: QueryClient, taskId: string, types: NotificationType[]) =>
  patchCache<Notification[]>(qc, queryKeys.notifications, (list) =>
    list.map((n) => (n.taskId === taskId && types.includes(n.type) && n.status === 'pending' ? { ...n, status: 'done' } : n)),
  );

/** 用後端回傳的任務取代快取裡的同一張（成功後以後端的結果為準） */
export const replaceTask = (qc: QueryClient, task: Task) =>
  qc.setQueryData<Task[]>(queryKeys.tasks, (list) => list?.map((t) => (t.id === task.id ? task : t)));

/** 把任務清單裡指定的任務換成 update 的結果 */
export const updateTasks = (ids: string[], update: (t: Task) => Task) => (list: Task[]) =>
  list.map((t) => (ids.includes(t.id) ? update(t) : t));

/** 前端版的「帶入／延後」決定，規則和後端 task_edit_flow.apply_carry 相同（以後端回傳為準） */
export function applyCarry(t: Task, input: SetCarryInput): Task {
  const carryRemove = Boolean(input.remove);
  if (input.carry !== true) return { ...t, carry: input.carry, carryRemove, carryAssigneeId: null, carryPoints: null };
  const next: Task = { ...t, carry: true, carryRemove };
  if (input.assigneeId !== undefined) {
    next.carryAssigneeId = input.assigneeId && input.assigneeId !== t.assigneeId ? input.assigneeId : null;
  }
  if (input.points !== undefined) next.carryPoints = input.points === t.storyPoints ? null : input.points;
  return next;
}
