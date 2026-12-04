import { useState } from 'react';
import { useCriteriaChanges } from '@/hooks/useCollab';
import { canReview } from '@/lib/permissions';
import type { Member, Task } from '@/types';
import type { CriteriaEdit } from '../components/AcceptanceCriteria';
import type { EditTarget } from '../components/CriteriaEditor';

/** 只有派工之後、完成之前的任務能改驗收條件（規劃階段由 Leader 在規劃流程裡改；已完成、已延後的不能改） */
const EDIT_STATES = ['ASSIGNED', 'TODO', 'IN_PROGRESS', 'IN_REVIEW'];

/**
 * 修改驗收條件的共用邏輯，「規格」與「交付與驗收」兩個分頁都用它，規則才不會不一致：
 * Leader 直接改（立刻生效）；負責人與審查者只能建議，由 Leader 決定；其他人看不到編輯按鈕。
 */
export function useCriteriaEditing(task: Task, me: Member) {
  const { data: changes = [] } = useCriteriaChanges(task.id);
  const [target, setTarget] = useState<EditTarget | null>(null);
  const isLeader = me.role === 'Leader';
  const allowed = EDIT_STATES.includes(task.state) && (isLeader || task.assigneeId === me.id || canReview(task, me.id));
  const edit: CriteriaEdit | undefined = allowed
    ? {
        direct: isLeader,
        onEdit: setTarget,
        revised: new Set(changes.filter((c) => c.status === 'applied' && c.newText).map((c) => c.newText)),
      }
    : undefined;
  return { edit, changes, isLeader, target, closeDialog: () => setTarget(null) };
}
