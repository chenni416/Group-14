import { Copy, Pencil, RefreshCw, Undo2 } from 'lucide-react';
import { useState } from 'react';
import { Badge, Button, Callout, Card, CardHeader, Skeleton, Textarea } from '@/components/ui';
import { cn } from '@/lib/cn';
import { useCopyToClipboard } from '@/hooks/useCopyToClipboard';
import type { Task } from '@/types';
import { useGeneratePrompt, usePrompt, useSetPromptText, useSetPromptVersion } from '../hooks/useStudio';
import { PromptDiff } from './PromptDiff';

function PromptLine({ line }: { line: string }) {
  const m = line.match(/^(【[^】]+】)(.*)$/);
  return (
    <div>
      {m ? (
        <>
          <span className="font-semibold text-gray-900">{m[1]}</span>
          {m[2]}
        </>
      ) : (
        line || ' '
      )}
    </div>
  );
}

const sameSet = (a: number[], b: number[]) => a.length === b.length && [...a].sort().join() === [...b].sort().join();
const label = (indexes: number[]) => indexes.map((i) => `第 ${i + 1} 條`).join('、');
const REPLACE_WARNING = '這一版的 Prompt 是你修改過的，重新產生會用新的內容取代它（原本的版本還在，可以還原）。要繼續嗎？';

/**
 * Living Prompt：給 Coding Agent 的整份 Prompt，可以直接編輯全文。
 * 預設由任務規格 + 這次要完成的驗收條件 + 對話中確認的決定組出；每次修改（自己編輯，或套用 AI 在對話中建議的修改）
 * 都存成新版本，原本的版本保留，可以還原。第一版包含全部驗收條件；
 * 可以只選其中幾條重新產生，也可以依目前的驗收進度重新產生（AI 判斷已符合的條件標示「不用再做」）。
 */
export function LivingPrompt({ task }: { task: Task }) {
  const taskId = task.id;
  const { data } = usePrompt(taskId);
  const setVersion = useSetPromptVersion(taskId);
  const setText = useSetPromptText(taskId);
  const generate = useGeneratePrompt(taskId);
  const copy = useCopyToClipboard();
  const [picking, setPicking] = useState(false);
  const [selected, setSelected] = useState<number[]>([]);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');

  if (!data) return <Skeleton className="h-72" />;

  const { versions, current } = data;
  const lines = versions[current] ?? [];
  const prev = current > 0 ? (versions[current - 1] ?? []) : null;
  const meta = data.meta?.[current] ?? { scope: null, done: [], edited: false };

  const total = task.acceptanceCriteria.length;
  const confirmed = task.acceptanceCriteria.map((_, i) => i).filter((i) => task.acceptanceItems?.[i]?.ai === 'met');
  const unfinished = task.acceptanceCriteria.map((_, i) => i).filter((i) => !confirmed.includes(i));
  // 這份 Prompt 是依當時的進度產生的；驗收進度之後變了，提醒（不自動改）要不要重新產生
  const progressChanged = !sameSet(confirmed, meta.done.filter((i) => i < total));
  const regenerate = (criteria: number[], then?: () => void) => {
    if (meta.edited && !window.confirm(REPLACE_WARNING)) return;
    generate.mutate(criteria, { onSuccess: then });
  };

  const openPicker = () => {
    setEditing(false);
    setSelected(meta.scope ?? (unfinished.length ? unfinished : task.acceptanceCriteria.map((_, i) => i)));
    setPicking(true);
  };
  const openEditor = () => {
    setPicking(false);
    setDraft(lines.join('\n'));
    setEditing(true);
  };
  const toggle = (i: number) => setSelected((s) => (s.includes(i) ? s.filter((x) => x !== i) : [...s, i]));
  const draftLines = draft.split('\n');
  const unchanged = draftLines.join('\n').trimEnd() === lines.join('\n').trimEnd();

  // 編輯到一半就切換版本或還原：先確認，避免不小心丟掉還沒儲存的修改
  const dirty = editing && !unchanged;
  const leave = (fn: () => void) => {
    if (dirty && !window.confirm('有尚未儲存的修改，離開會捨棄這些修改，確定嗎？')) return;
    setEditing(false);
    fn();
  };
  const tooLong = draftLines.length > 200 || draft.length > 20000;
  const versionTitle = (i: number) => {
    const m = data.meta?.[i];
    return `${m?.scope ? `針對${label(m.scope)}` : '全部驗收條件'}${m?.edited ? '・已修改過內容' : ''}`;
  };

  return (
    <Card className="flex flex-col p-5">
      <CardHeader
        title="Living Prompt"
        description="給 Coding Agent 的整份 Prompt，可以直接修改全文；每次修改都會存成新版本"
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
              title={versionTitle(i)}
              onClick={() => leave(() => setVersion.mutate(i))}
              className={cn(
                'h-7 min-w-[2.25rem] rounded-full px-2 text-xs font-medium tabular-nums transition-colors duration-150',
                i === current ? 'bg-neutral-900 text-white' : 'bg-gray-100 text-gray-600 hover:bg-gray-200',
              )}
            >
              v{i + 1}
            </button>
          ))}
        </div>
        <div className="ml-auto flex flex-wrap gap-2">
          <Button size="xs" disabled={current === 0} onClick={() => leave(() => setVersion.mutate(current - 1))}>
            <Undo2 className="h-3.5 w-3.5" strokeWidth={1.75} />
            還原上一版
          </Button>
          <Button size="xs" onClick={editing ? () => setEditing(false) : openEditor}>
            <Pencil className="h-3.5 w-3.5" strokeWidth={1.75} />
            編輯 Prompt
          </Button>
          <Button size="xs" variant="primary" onClick={() => copy(lines.join('\n'), `已複製 ${taskId} 的 Prompt`)}>
            <Copy className="h-3.5 w-3.5" strokeWidth={1.75} />
            Copy prompt
          </Button>
        </div>
      </div>

      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-gray-600">
        <Badge tone={meta.scope ? 'violet' : 'neutral'}>{meta.scope ? `針對${label(meta.scope)}` : '全部驗收條件'}</Badge>
        {meta.edited && <Badge tone="sky">已修改過內容</Badge>}
        {meta.done.length > 0 && <span>產生時已完成：{label(meta.done)}</span>}
        <Button size="xs" className="ml-auto" onClick={() => (picking ? setPicking(false) : openPicker())}>
          選擇要完成的驗收條件
        </Button>
      </div>

      {progressChanged && !picking && !editing && (
        <Callout tone="warning" className="mb-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>驗收進度已經變了（目前 AI 判斷符合 {confirmed.length} / {total} 條），這份 Prompt 是依當時的進度產生的。</span>
            <Button
              size="xs"
              disabled={!unfinished.length}
              loading={generate.isPending}
              onClick={() => regenerate(unfinished)}
              title={unfinished.length ? '只針對還沒完成的條件重新產生' : '所有條件 AI 都判斷符合'}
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
                    {confirmed.includes(i) && <Badge tone="sky" className="ml-2">AI 判斷符合</Badge>}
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
            <Button size="xs" variant="primary" disabled={!selected.length} loading={generate.isPending} onClick={() => regenerate(selected, () => setPicking(false))}>
              產生新版本
            </Button>
          </div>
        </div>
      )}

      {editing ? (
        <div className="space-y-2">
          <Textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            rows={Math.min(28, Math.max(10, draftLines.length + 2))}
            aria-label="整份 Prompt"
            spellCheck={false}
            onKeyDown={(e) => {
              // Ctrl（Mac 是 ⌘）+ Enter 直接儲存
              if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && !unchanged && draft.trim() && !tooLong) {
                setText.mutate(draftLines, { onSuccess: () => setEditing(false) });
              }
            }}
            className="font-mono text-xs leading-relaxed"
          />
          <p className={cn('text-right text-[11px] tabular-nums', tooLong ? 'text-red-600' : 'text-gray-400')} aria-live="polite">
            {draftLines.length} / 200 行・{draft.length} / 20000 字{tooLong ? '：太長了，請精簡後再存' : '・Ctrl + Enter 儲存'}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-gray-500">可以修改、刪除或新增任何一行；存檔後成為新版本，原本的版本還在。</span>
            <Button size="xs" className="ml-auto" onClick={() => setEditing(false)}>
              取消
            </Button>
            <Button size="xs" variant="primary" disabled={unchanged || !draft.trim() || tooLong} loading={setText.isPending} onClick={() => setText.mutate(draftLines, { onSuccess: () => setEditing(false) })}>
              儲存為新版本
            </Button>
          </div>
          {!unchanged && <PromptDiff before={lines} after={draftLines} className="max-h-48" />}
        </div>
      ) : (
        <>
          <div className="max-h-80 overflow-y-auto rounded-2xl bg-gray-50 p-4 font-mono text-xs leading-relaxed text-gray-700 lg:max-h-none lg:min-h-0 lg:flex-1">
            {lines.map((line, i) => (
              <PromptLine key={i} line={line} />
            ))}
          </div>
          {prev && (
            <details className="mt-2">
              <summary className="cursor-pointer text-xs text-gray-500">和上一版（v{current}）的差異</summary>
              <PromptDiff before={prev} after={lines} className="mt-2 max-h-56" />
            </details>
          )}
        </>
      )}
    </Card>
  );
}
