import { cn } from '@/lib/cn';
import type { Task } from '@/types';

/** 驗收進度的統計：實心＝人已經確認（勾選），虛線＝AI 認為符合但還沒有人確認 */
function acceptanceCounts(task: Task) {
  const total = task.acceptanceCriteria.length;
  const items = task.acceptanceCriteria.map((_, i) => task.acceptanceItems?.[i]);
  const confirmed = items.filter((it) => it?.checked).length;
  const estimated = items.filter((it) => !it?.checked && it?.ai === 'met').length;
  return { total, confirmed, estimated };
}

/**
 * 看板卡片上的驗收進度：每條條件一小段。
 * 只有人確認過的才算「完成」；AI 的預估用虛線表示，避免被當成已經驗收通過
 */
export function AcceptanceProgress({ task }: { task: Task }) {
  const { total, confirmed, estimated } = acceptanceCounts(task);
  if (total === 0) return null;
  const label = `驗收條件：已確認 ${confirmed}、AI 預估符合 ${estimated}、共 ${total} 條`;
  return (
    <span
      title={`${label}（實心＝已確認，虛線＝AI 預估，還沒有人確認）`}
      aria-label={label}
      className="inline-flex h-5 items-center gap-1.5 rounded-full border border-gray-200 bg-white px-1.5 text-[11px] text-gray-600"
    >
      <span className="flex items-center gap-0.5" aria-hidden>
        {task.acceptanceCriteria.map((_, i) => {
          const it = task.acceptanceItems?.[i];
          return (
            <span
              key={i}
              className={cn(
                // 虛線要有 2px 邊框和白底才看得出來（原本 1px 邊框畫在 6px 高的小段上，幾乎看不到）
                'h-2 w-4 rounded-full',
                it?.checked ? 'bg-neutral-800' : it?.ai === 'met' ? 'border-2 border-dashed border-violet-500 bg-white' : 'bg-gray-200',
              )}
            />
          );
        })}
      </span>
      <span className="tabular-nums">
        {confirmed}/{total}
        {/* 就算虛線不好辨認，數字也直接告訴你 AI 預估還有幾條符合、等人確認 */}
        {estimated > 0 && <span className="ml-1 text-violet-700">+{estimated}</span>}
      </span>
    </span>
  );
}
