import { cn } from '@/lib/cn';
import { diffLines, type DiffLine } from '@/lib/diff';

const COLLAPSE_OVER = 6;

/** 沒有改變的連續行太多時收合，只留前後各 2 行當上下文 */
function collapse(lines: DiffLine[]): (DiffLine | { skipped: number })[] {
  const out: (DiffLine | { skipped: number })[] = [];
  let run: DiffLine[] = [];
  const flush = () => {
    if (run.length > COLLAPSE_OVER) out.push(...run.slice(0, 2), { skipped: run.length - 4 }, ...run.slice(-2));
    else out.push(...run);
    run = [];
  };
  for (const line of lines) {
    if (line.type === 'same') run.push(line);
    else {
      flush();
      out.push(line);
    }
  }
  flush();
  return out;
}

/** 兩份 Prompt 的逐行差異：刪掉的是紅色劃線，新增的是綠色，沒有改變的是灰色 */
export function PromptDiff({ before, after, className }: { before: string[]; after: string[]; className?: string }) {
  const rows = collapse(diffLines(before, after));
  return (
    <div className={cn('overflow-y-auto rounded-2xl bg-gray-50 p-3 font-mono text-xs leading-relaxed', className)} aria-label="Prompt 差異">
      {rows.map((row, i) =>
        'skipped' in row ? (
          <div key={i} className="my-0.5 text-center text-[11px] text-gray-400">
            … {row.skipped} 行沒有改變 …
          </div>
        ) : (
          <div
            key={i}
            className={cn(
              '-mx-1 whitespace-pre-wrap break-words rounded px-1',
              row.type === 'add' && 'bg-emerald-50 text-emerald-900',
              row.type === 'del' && 'bg-red-50 text-red-800 line-through decoration-red-300',
              row.type === 'same' && 'text-gray-500',
            )}
          >
            <span className="mr-1.5 select-none">{row.type === 'add' ? '＋' : row.type === 'del' ? '－' : '　'}</span>
            {row.text || ' '}
          </div>
        ),
      )}
    </div>
  );
}
