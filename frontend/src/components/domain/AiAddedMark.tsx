import { ListPlus } from 'lucide-react';
import { cn } from '@/lib/cn';

/** 任務有 AI 在檢查新 branch 時加上的驗收條件：任務卡與任務詳情標頭用的小標示 */
export function AiAddedMark({ count, className }: { count: number | undefined; className?: string }) {
  if (!count) return null;
  return (
    <span
      title={`新 branch 的 AI 檢查新增了 ${count} 條驗收條件`}
      className={cn('inline-flex h-5 items-center gap-1 rounded-full border border-violet-200 bg-white px-1.5 text-[11px] text-violet-700', className)}
    >
      <ListPlus className="h-3 w-3" strokeWidth={1.75} aria-hidden />
      AI 新增驗收條件
    </span>
  );
}
