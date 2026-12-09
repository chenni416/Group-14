import type { Member, Sprint, Task } from '@/types';
import { EXTENSION_EPIC } from '@/lib/branchCheck';

/** 手動新增任務（Active Board 與派工追蹤）的 epic；後端以 epic 標示，沒有額外欄位 */
export const MANUAL_EPIC = '手動任務';

/** Leader 在規劃頁新增的草稿也用「手動任務」這個 epic，但 story 是這個值：那是規劃的一部分，不算「新增的任務」（同後端 is_added_task） */
export const PLAN_DRAFT_STORY = 'Leader 新增';

/** 「新增的任務」：手動新增，或從沒有對應任務的 branch 建立（延伸任務） */
export const ADDED_EPICS: readonly string[] = [MANUAL_EPIC, EXTENSION_EPIC];

type AddedFields = { epic?: string; story?: string; added?: boolean };

/** 「新增的任務」：優先用後端算好的 `added`；舊版後端沒有時由 epic 推斷（同後端 is_added_task：Leader 的規劃草稿不算） */
export const isAddedTask = (task: AddedFields): boolean =>
  task.added ??
  (!!task.epic && ADDED_EPICS.includes(task.epic) && !(task.epic === MANUAL_EPIC && task.story === PLAN_DRAFT_STORY));

/** 只有手動新增的任務顯示「新增的任務」；延伸任務有自己的「延伸任務」標示，不會同時出現兩個標示 */
export const showsAddedMark = (task: AddedFields): boolean => task.epic === MANUAL_EPIC && isAddedTask(task);

/** 新增的任務可以由負責人或 Leader 自行刪除的狀態（規則同後端 task_edit_flow.remove_task）；已完成的不能刪 */
export const DELETABLE_ADDED_STATES: readonly Task['state'][] = ['ASSIGNED', 'TODO', 'IN_PROGRESS', 'IN_REVIEW'];

/** 已經開始做（GitHub 上已經有 commit 或 PR）的狀態：刪除前多提醒一次 */
export const STARTED_STATES: readonly Task['state'][] = ['IN_PROGRESS', 'IN_REVIEW'];

/**
 * 目前的使用者能不能刪除這個「新增的任務」（規則同後端 remove_task）：
 * 負責人或 Leader；狀態在 DELETABLE_ADDED_STATES（已完成不能刪）；Sprint 已結束不能刪
 */
export function canDeleteAddedTask(
  task: AddedFields & Pick<Task, 'state' | 'assigneeId'>,
  me: Pick<Member, 'id' | 'role'> | undefined,
  sprint?: Pick<Sprint, 'status'>,
): boolean {
  if (!me || !isAddedTask(task) || !DELETABLE_ADDED_STATES.includes(task.state)) return false;
  if (sprint?.status === 'closed') return false;
  return me.role === 'Leader' || task.assigneeId === me.id;
}
