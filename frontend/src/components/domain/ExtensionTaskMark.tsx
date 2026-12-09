import { GitBranchPlus } from 'lucide-react';
import { cn } from '@/lib/cn';
import { EXTENSION_EPIC } from '@/lib/branchCheck';

/** 「延伸任務」標示：從 GitHub 上沒有任何任務可對應的 branch 建立的任務（後端以 epic 欄位標示，沒有額外欄位） */
export function ExtensionTaskMark({ epic, className }: { epic: string | undefined; className?: string }) {
  if (epic !== EXTENSION_EPIC) return null;
  return (
    <span
      title="從 GitHub 上沒有對應任務的 branch 建立的任務"
      className={cn('inline-flex h-5 items-center gap-1 rounded-full border border-sky-200 bg-white px-1.5 text-[11px] text-sky-700', className)}
    >
      <GitBranchPlus className="h-3 w-3" strokeWidth={1.75} aria-hidden />
      {EXTENSION_EPIC}
    </span>
  );
}
