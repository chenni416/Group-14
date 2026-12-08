import { FilePlus2 } from 'lucide-react';
import { cn } from '@/lib/cn';
import { showsAddedMark } from '@/lib/addedTask';

/**
 * 「新增的任務」標示：成員在 Active Board 手動新增的任務（後端以 epic 欄位標示）。
 * 從 branch 建立的任務有自己的「延伸任務」標示（ExtensionTaskMark），這裡不顯示，避免同一個任務出現兩個標示
 */
export function AddedTaskMark({ epic, story, added, className }: { epic: string | undefined; story?: string; added?: boolean; className?: string }) {
  if (!showsAddedMark({ epic, story, added })) return null;
  return (
    <span
      title="手動新增的任務（不是規劃時產生的），負責人或 Leader 可以自行刪除"
      className={cn('inline-flex h-5 items-center gap-1 rounded-full border border-emerald-200 bg-white px-1.5 text-[11px] text-emerald-700', className)}
    >
      <FilePlus2 className="h-3 w-3" strokeWidth={1.75} aria-hidden />
      新增的任務
    </span>
  );
}
