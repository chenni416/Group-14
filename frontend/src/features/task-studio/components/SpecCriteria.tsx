import type { Member, Task } from '@/types';
import { useCriteriaEditing } from '../hooks/useCriteriaEditing';
import { AcceptanceCriteria } from './AcceptanceCriteria';
import { CriteriaChangeDialog, CriteriaHistory } from './CriteriaEditor';

/**
 * 「規格」分頁：任務目標與驗收條件合併成一張卡片。
 * 每位成員都可以直接修改驗收條件（不需要 Leader 同意），修改紀錄（誰、何時、改了什麼）在卡片下方
 */
export function SpecCriteria({ task, memberMap }: { task: Task; memberMap: Map<string, Member> }) {
  const { edit, changes, target, closeDialog } = useCriteriaEditing(task);
  return (
    <>
      <AcceptanceCriteria task={task} goal={task.description} showDescription={false} edit={edit} />
      <CriteriaHistory changes={changes} memberMap={memberMap} />
      <CriteriaChangeDialog task={task} target={target} onClose={closeDialog} />
    </>
  );
}
