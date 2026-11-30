import { Card, CardHeader } from '@/components/ui';
import { cn } from '@/lib/cn';
import type { Task } from '@/types';

interface Props {
  task: Task;
  /** 任務頁顯示 AI 技術分析；交付與驗收頁只需要條件本身 */
  showDescription?: boolean;
  /** 放在固定高度的容器時傳入 h-full：條件太多時在卡片內捲動 */
  className?: string;
}

export function AcceptanceCriteria({ task, showDescription = true, className }: Props) {
  const criteria = task.acceptanceCriteria;
  return (
    <Card className={cn('flex min-h-0 flex-col p-5', className)}>
      <CardHeader title="驗收條件" description={`Acceptance Criteria · ${criteria.length} 條`} className="mb-3 shrink-0" />
      {criteria.length ? (
        <ol className="min-h-0 flex-1 divide-y divide-gray-100 overflow-y-auto">
          {criteria.map((ac, i) => (
            // 編號對齊第一行文字；長句換行時對齊文字開頭，不會繞到編號底下
            <li key={i} className="flex items-start gap-3 py-2.5 first:pt-0 last:pb-0">
              <span className="mt-px flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-gray-100 text-[11px] tabular-nums text-gray-600">
                {i + 1}
              </span>
              <span className="min-w-0 flex-1 break-words text-sm leading-6 text-gray-700">{ac}</span>
            </li>
          ))}
        </ol>
      ) : (
        <p className="text-sm text-gray-500">這個任務還沒有驗收條件。</p>
      )}
      {showDescription && task.description && <p className="mt-4 shrink-0 text-xs text-gray-500">{task.description}</p>}
    </Card>
  );
}
