import type { ReviewItemsInput } from '@/services/contracts';
import type { AcceptanceCheck, Task } from '@/types';

/** 還沒有人確認（勾選）的驗收條件 */
export function unconfirmedCriteria(task: Task): { index: number; text: string }[] {
  return task.acceptanceCriteria
    .map((text, index) => ({ index, text }))
    .filter(({ index }) => !task.acceptanceItems?.[index]?.checked);
}

/**
 * 核准或要求修改時送給後端的逐條判斷（存成驗收紀錄）：
 * 勾了就是符合；沒勾的沿用 AI 判斷，AI 說符合但沒有人勾，記為「無法確認」
 */
export function buildReviewItems(task: Task, check?: AcceptanceCheck): ReviewItemsInput {
  return task.acceptanceCriteria.map((_, i) => {
    const ai = check?.items[i];
    return {
      reviewer: task.acceptanceItems?.[i]?.checked ? 'met' : ai?.ai === 'met' ? 'unclear' : null,
      note: '',
      ai: ai?.ai,
      evidence: ai?.evidence,
    };
  });
}

/** 要求修改時，把還沒確認的條件整理成一段意見（審查者可以再修改） */
export function changesNoteDraft(task: Task): string {
  const left = unconfirmedCriteria(task);
  if (!left.length) return '';
  return `以下驗收條件還沒確認：${left.map(({ index, text }) => `${index + 1}. ${text}`).join('；')}`;
}
