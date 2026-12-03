import type { Member, Task } from '@/types';
import { useCriteriaEditing } from '../hooks/useCriteriaEditing';
import { AcceptanceCriteria } from './AcceptanceCriteria';
import { CriteriaChangeDialog, CriteriaHistory } from './CriteriaEditor';

/**
 * 「規格」分頁的驗收條件：和「交付與驗收」一樣可以直接修改（Leader）或建議修改（負責人與審查者），
 * 發現條件寫錯時不必先切換分頁；修改紀錄與等待中的建議也在這裡
 */
export function SpecCriteria({ task, me, memberMap }: { task: Task; me: Member; memberMap: Map<string, Member> }) {
  const { edit, changes, isLeader, target, closeDialog } = useCriteriaEditing(task, me);
  return (
    <>
      <AcceptanceCriteria task={task} edit={edit} />
      <CriteriaHistory taskId={task.id} changes={changes} isLeader={isLeader} memberMap={memberMap} />
      <CriteriaChangeDialog task={task} target={target} direct={isLeader} onClose={closeDialog} />
    </>
  );
}
