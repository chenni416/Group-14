import { KB_SNIPPETS, REFERENCE_PATHS, TECH_LIMITS } from '../data/knowledge';
import { db, findSprint, type TaskRecord } from '../db';

/** 組合給 Coding Agent 的 Prompt（任務規格 + Sprint 目標 + 知識庫） */
export function buildPrompt(task: TaskRecord, version: number): string[] {
  const custom = task.promptMeta?.[version]?.lines;
  if (custom) return [...custom];
  const clarifications = task.clarifications[version] ?? [];
  const scope = task.promptMeta?.[version]?.scope ?? null;
  const finished = (task.promptMeta?.[version]?.done ?? []).filter((i) => !scope?.includes(i) && i < task.acceptanceCriteria.length);
  const sprint = findSprint(task.sprintId);
  return [
    '你現在是這項任務的執行者。',
    `【專案】${db.project.name}（${db.project.repo}）`,
    `【Sprint 目標】${sprint.goal || '（尚未設定）'}`,
    `【任務背景】${KB_SNIPPETS[task.domain]}`,
    `【目標】${task.id} ${task.title}`,
    scope ? '【這次要完成的驗收條件】' : '【驗收條件】',
    ...task.acceptanceCriteria.flatMap((a, i) => (scope && !scope.includes(i) ? [] : [`${i + 1}. ${a}`])),
    ...(finished.length ? [`【已經完成、不用再做】${finished.map((i) => `第 ${i + 1} 條`).join('、')}`] : []),
    `【技術限制】${TECH_LIMITS[task.domain]}`,
    `【參考檔案】${REFERENCE_PATHS[task.domain].join('、')}`,
    `【Branch】${task.branch}`,
    ...(clarifications.length ? ['【補充釐清】', ...clarifications.map((c) => `- ${c}`)] : []),
    '完成後請列出修改的檔案，並說明如何驗證每一條驗收條件。',
  ];
}
