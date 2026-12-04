import { Check, LoaderCircle, Sparkles } from 'lucide-react';
import { useEffect, useState } from 'react';
import { cn } from '@/lib/cn';

/**
 * AI 處理中的步驟顯示。
 * 後端不會回報真實進度，所以步驟依「通常需要的秒數」平均推進；最後一步一直轉圈到 AI 回覆為止，
 * 不會在 AI 還沒回覆前就全部打勾。下方顯示已等待的秒數，讓使用者知道程式還在跑。
 */
export function AnalyzeProgress({
  steps,
  expectedSeconds,
  title = 'AI 正在分析',
}: {
  steps: string[];
  /** 這個 AI 功能通常需要的秒數（依 logs/ai-calls.jsonl 的實測） */
  expectedSeconds: number;
  title?: string;
}) {
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    const start = Date.now();
    const t = setInterval(() => setElapsed(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => clearInterval(t);
  }, []);

  // 每一步分到的秒數；最後一步不會被「跳過」，會一直停在轉圈
  const perStep = expectedSeconds / steps.length;
  const current = Math.min(steps.length - 1, Math.floor(elapsed / perStep));
  const overdue = elapsed > expectedSeconds;

  return (
    <div className="rounded-2xl border border-violet-100 bg-violet-50/50 p-5" aria-live="polite">
      <div className="mb-4 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-violet-700">
        <Sparkles className="h-3.5 w-3.5" strokeWidth={2} />
        {title}
      </div>
      <ol className="space-y-3">
        {steps.map((s, i) => (
          <li key={s} className={cn('flex items-center gap-3 text-sm', i > current ? 'text-gray-400' : 'text-gray-900')}>
            {i < current ? (
              <Check className="h-4 w-4 text-violet-600" strokeWidth={2.2} />
            ) : i === current ? (
              <LoaderCircle className="h-4 w-4 animate-spin text-violet-600" strokeWidth={2} />
            ) : (
              <span className="h-4 w-4 rounded-full border border-gray-300" />
            )}
            {s}
          </li>
        ))}
      </ol>
      <p className="mt-4 text-xs tabular-nums text-gray-500">
        已等待 {elapsed} 秒
        {overdue ? '，比平常久一些，請再稍候（最長約 2 分鐘）' : `，通常需要 ${expectedSeconds} 秒左右`}
      </p>
    </div>
  );
}
