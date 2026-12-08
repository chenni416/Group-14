import { cn } from '@/lib/cn';
import type { Task } from '@/types';

/** 看板卡片上的驗收進度：每條條件一小段，AI 最近一次判斷符合的那段塗滿 */
export function AcceptanceProgress({ task }: { task: Task }) {
  const total = task.acceptanceCriteria.length;
  if (total === 0) return null;
  const met = task.acceptanceCriteria.filter((_, i) => task.acceptanceItems?.[i]?.ai === 'met').length;
  return (
    <span
      aria-label={`驗收條件：AI 判斷符合 ${met} / 共 ${total} 條`}
      className="inline-flex h-5 items-center gap-1.5 rounded-full border border-gray-200 bg-white px-1.5 text-[11px] text-gray-600"
    >
      <span className="flex items-center gap-0.5" aria-hidden>
        {task.acceptanceCriteria.map((_, i) => (
          <span key={i} className={cn('h-2 w-4 rounded-full', task.acceptanceItems?.[i]?.ai === 'met' ? 'bg-neutral-800' : 'bg-gray-200')} />
        ))}
      </span>
      <span className="tabular-nums">
        {met}/{total}
      </span>
    </span>
  );
}
