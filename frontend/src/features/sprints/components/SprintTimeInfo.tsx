import { CalendarDays } from 'lucide-react';
import { Badge } from '@/components/ui';
import { daysLeftInfo } from '@/lib/sprintDays';
import type { Sprint } from '@/types';

/** S-252：Sprint 期間與剩餘天數（Active Board、Sprint 總覽共用） */
export function SprintTimeInfo({ sprint }: { sprint: Pick<Sprint, 'start' | 'end' | 'endDate' | 'status'> }) {
  const info = daysLeftInfo(sprint);
  return (
    <div>
      <div className="text-xs font-medium uppercase tracking-wide text-gray-500">剩餘天數</div>
      <div className="mt-1 flex flex-wrap items-center gap-2">
        <Badge tone={info.tone}>{info.text}</Badge>
        <span className="flex items-center gap-1 text-sm tabular-nums text-gray-500">
          <CalendarDays className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden />
          {sprint.start} – {sprint.end}
        </span>
      </div>
    </div>
  );
}
