import { Copy, RefreshCw, Undo2 } from 'lucide-react';
import { useState } from 'react';
import { Badge, Button, Callout, Card, CardHeader, Skeleton } from '@/components/ui';
import { cn } from '@/lib/cn';
import { useCopyToClipboard } from '@/hooks/useCopyToClipboard';
import type { Task } from '@/types';
import { useGeneratePrompt, usePrompt, useSetPromptVersion } from '../hooks/useStudio';

function PromptLine({ line, added }: { line: string; added: boolean }) {
  const m = line.match(/^(【[^】]+】)(.*)$/);
  return (
    <div className={cn('-mx-2 rounded px-2', added && 'bg-violet-50 text-violet-900')}>
      {m ? (
        <>
          <span className="font-semibold text-gray-900">{m[1]}</span>
          {m[2]}
        </>
      ) : (
        line
      )}
    </div>
  );
}

const sameSet = (a: number[], b: number[]) => a.length === b.length && [...a].sort().join() === [...b].sort().join();
const label = (indexes: number[]) => indexes.map((i) => `第 ${i + 1} 條`).join('、');

/**
 * Living Prompt：任務規格 + 這次要完成的驗收條件 + 對話中累積的釐清結論。
 * 第一版包含全部驗收條件；可以只選其中幾條重新產生，也可以依目前的驗收進度重新產生
 * （已經確認完成的條件會標示「不用再做」，避免 Coding Agent 重做）。
 */
export function LivingPrompt({ task }: { task: Task }) {
  const taskId = task.id;
  const { data } = usePrompt(taskId);
  const setVersion = useSetPromptVersion(taskId);
  const generate = useGeneratePrompt(taskId);
  const copy = useCopyToClipboard();
  const [picking, setPicking] = useState(false);
  const [selected, setSelected] = useState<number[]>([]);

  if (!data) return <Skeleton className="h-72" />;

  const { versions, current } = data;
  const lines = versions[current] ?? [];
  const prev = current > 0 ? versions[current - 1] ?? [] : lines;
  const meta = data.meta?.[current] ?? { scope: null, done: [] };

  const total = task.acceptanceCriteria.length;
  const confirmed = task.acceptanceCriteria.map((_, i) => i).filter((i) => task.acceptanceItems?.[i]?.checked);
  const unfinished = task.acceptanceCriteria.map((_, i) => i).filter((i) => !confirmed.includes(i));
  // 這份 Prompt 是依當時的進度產生的；驗收進度之後變了，提醒（不自動改）要不要重新產生
  const progressChanged = !sameSet(confirmed, meta.done.filter((i) => i < total));

  const open = () => {
    setSelected(meta.scope ?? (unfinished.length ? unfinished : task.acceptanceCriteria.map((_, i) => i)));
    setPicking(true);
  };
  const toggle = (i: number) => setSelected((s) => (s.includes(i) ? s.filter((x) => x !== i) : [...s, i]));

  return (
    <Card className="flex flex-col p-5">
      <CardHeader
        title="Living Prompt"
        description="任務規格、這次要完成的驗收條件與對話中的釐清結論，會隨對話更新"
        className="mb-4"
      />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="Prompt 版本">
          {versions.map((_, i) => (
            <button
              key={i}
              type="button"
              role="radio"
              aria-checked={i === current}
              onClick={() => setVersion.mutate(i)}
              className={cn(
                'h-7 min-w-[2.25rem] rounded-full px-2 text-xs font-medium tabular-nums transition-colors duration-150',
                i === current ? 'bg-neutral-900 text-white' : 'bg-gray-100 text-gray-600 hover:bg-gray-200',
              )}
            >
              v{i + 1}
            </button>
          ))}
        </div>
        <div className="ml-auto flex gap-2">
          <Button size="xs" disabled={current === 0} onClick={() => setVersion.mutate(current - 1)}>
            <Undo2 className="h-3.5 w-3.5" strokeWidth={1.75} />
            還原上一版
          </Button>
          <Button size="xs" variant="primary" onClick={() => copy(lines.join('\n'), `已複製 ${taskId} 的 Prompt`)}>
            <Copy className="h-3.5 w-3.5" strokeWidth={1.75} />
            Copy prompt
          </Button>
        </div>
      </div>

      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-gray-600">
        <Badge tone={meta.scope ? 'violet' : 'neutral'}>{meta.scope ? `針對${label(meta.scope)}` : '全部驗收條件'}</Badge>
        {meta.done.length > 0 && <span>產生時已完成：{label(meta.done)}</span>}
        <Button size="xs" className="ml-auto" onClick={() => (picking ? setPicking(false) : open())}>
          選擇要完成的驗收條件
        </Button>
      </div>

      {progressChanged && !picking && (
        <Callout tone="warning" className="mb-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>驗收進度已經變了（目前已確認 {confirmed.length} / {total} 條），這份 Prompt 是依當時的進度產生的。</span>
            <Button
              size="xs"
              disabled={!unfinished.length}
              loading={generate.isPending}
              onClick={() => generate.mutate(unfinished)}
              title={unfinished.length ? '只針對還沒完成的條件重新產生' : '所有條件都已經確認完成'}
            >
              <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} />
              依目前進度重新產生
            </Button>
          </div>
        </Callout>
      )}

      {picking && (
        <div className="mb-3 rounded-2xl border border-gray-200 p-4">
          <p className="mb-2 text-sm font-medium text-gray-800">這次要請 AI 完成哪幾條？</p>
          <ul className="space-y-1.5">
            {task.acceptanceCriteria.map((ac, i) => (
              <li key={i}>
                <label className="flex items-start gap-2 text-sm text-gray-800">
                  <input type="checkbox" checked={selected.includes(i)} onChange={() => toggle(i)} className="mt-1 h-4 w-4 rounded border-gray-300 accent-neutral-900" />
                  <span>
                    <span className="mr-1.5 text-xs tabular-nums text-gray-400">{i + 1}.</span>
                    {ac}
                    {confirmed.includes(i) && <Badge tone="sky" className="ml-2">已確認</Badge>}
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button size="xs" onClick={() => setSelected(unfinished)} disabled={!unfinished.length}>
              只選還沒完成的
            </Button>
            <Button size="xs" onClick={() => setSelected(task.acceptanceCriteria.map((_, i) => i))}>
              全選
            </Button>
            <Button size="xs" className="ml-auto" onClick={() => setPicking(false)}>
              取消
            </Button>
            <Button
              size="xs"
              variant="primary"
              disabled={!selected.length}
              loading={generate.isPending}
              onClick={() => generate.mutate(selected, { onSuccess: () => setPicking(false) })}
            >
              產生新版本
            </Button>
          </div>
        </div>
      )}

      <div className="max-h-80 overflow-y-auto rounded-2xl lg:max-h-none lg:min-h-0 lg:flex-1 bg-gray-50 p-4 font-mono text-xs leading-relaxed text-gray-700">
        {lines.map((line, i) => (
          <PromptLine key={i} line={line} added={current > 0 && !prev.includes(line)} />
        ))}
      </div>
      {current > 0 && <p className="mt-2 text-xs text-gray-500">淡紫色為本版新增內容</p>}
    </Card>
  );
}
