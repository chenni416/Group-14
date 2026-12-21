import { CircleAlert, Sparkles } from 'lucide-react';
import { useId, useMemo, useState } from 'react';
import { Avatar, Badge, Button, EmptyState } from '@/components/ui';
import { TASK_STATES, type Tone } from '@/lib/constants';
import { dependencyLevels, groupTasks, type GroupedTask } from '@/lib/dependencies';
import { cn } from '@/lib/cn';
import { mention } from '@/lib/format';
import { EDITABLE_PLAN_STATES, type Dependency, type DependencyRisk, type Member, type Task } from '@/types';
import { usePlanningMutations } from '../hooks/usePlanning';

const RISK: Record<DependencyRisk, { label: string; tone: Tone; stroke: string; legend: string }> = {
  high: { label: '高風險', tone: 'red', stroke: '#DC2626', legend: '前置已延後' },
  mid: { label: '需等待', tone: 'orange', stroke: '#F97316', legend: '需等待' },
  ok: { label: '已滿足', tone: 'sky', stroke: '#9CA3AF', legend: '前置已完成' },
};
/** 圖例順序：灰、橘、紅 */
const LEGEND: DependencyRisk[] = ['ok', 'mid', 'high'];

interface Props {
  tasks: Task[];
  dependencies: Dependency[];
  taskMap: Map<string, Task>;
  memberMap: Map<string, Member>;
  isLead: boolean;
  /** planning：Sprint 規劃（Leader 可以延後任務）；board：Active Board（所有人唯讀查看）；history：已結束的 Sprint（唯讀回顧） */
  context?: 'planning' | 'board' | 'history';
}

// 節點：任務編號＋負責人頭像一行、標題最多兩行（太長才截斷，滑鼠移上去看完整標題）
const W = 232;
const H = 72;
const GAP_X = 64;
const GAP_Y = 14;

/** 依賴圖：任務為節點、箭頭由前置任務指向依賴它的任務，顏色代表風險；虛線框為上一個 Sprint 的任務 */
function Graph({ dependencies, taskMap, memberMap }: Pick<Props, 'dependencies' | 'taskMap' | 'memberMap'>) {
  const layout = useMemo(() => {
    const level = dependencyLevels(dependencies);
    const columns = new Map<number, string[]>();
    [...level.entries()].forEach(([id, l]) => columns.set(l, [...(columns.get(l) ?? []), id]));
    const pos = new Map<string, { x: number; y: number }>();
    let rows = 1;
    const cols = Math.max(...[...columns.keys()], 0) + 1;
    // 欄數少（大多是 A → B 兩欄）時拉長欄距，線條比較明顯；欄數多時維持原本的距離，避免圖太寬
    const gapX = cols <= 2 ? 200 : cols === 3 ? 120 : GAP_X;
    columns.forEach((ids, l) => {
      ids.forEach((id, i) => pos.set(id, { x: l * (W + gapX), y: i * (H + GAP_Y) }));
      rows = Math.max(rows, ids.length);
    });
    return { pos, width: cols * W + (cols - 1) * gapX, height: rows * H + (rows - 1) * GAP_Y };
  }, [dependencies]);

  if (!dependencies.length) return null;
  const prevIds = new Set(dependencies.filter((d) => d.scope === 'prev').map((d) => d.dependsOnId));

  return (
    // 任務多時圖會很大：固定最高高度，超出的部分在框內上下左右捲動
    <div className="max-h-[420px] overflow-auto rounded-2xl border border-gray-100 p-3">
      <svg viewBox={`-4 -4 ${layout.width + 8} ${layout.height + 8}`} width={layout.width + 8} role="img" aria-label="任務依賴圖" className="mx-auto block max-w-none">
        <defs>
          {(Object.keys(RISK) as DependencyRisk[]).map((r) => (
            <marker key={r} id={`dep-${r}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M0 0L10 5L0 10z" fill={RISK[r].stroke} />
            </marker>
          ))}
        </defs>
        {dependencies.map((d) => {
          const a = layout.pos.get(d.dependsOnId);
          const b = layout.pos.get(d.taskId);
          if (!a || !b) return null;
          const x1 = a.x + W;
          const y1 = a.y + H / 2;
          const x2 = b.x;
          const y2 = b.y + H / 2;
          const mid = (x1 + x2) / 2;
          return (
            <path
              key={`${d.taskId}-${d.dependsOnId}`}
              d={`M${x1} ${y1}C${mid} ${y1} ${mid} ${y2} ${x2} ${y2}`}
              fill="none"
              stroke={RISK[d.risk].stroke}
              strokeWidth={1.5}
              markerEnd={`url(#dep-${d.risk})`}
            />
          );
        })}
        {[...layout.pos.entries()].map(([id, p]) => {
          const t = taskMap.get(id);
          return (
            // 用 HTML 排版節點，標題可以自動換行，也能放頭像
            <foreignObject key={id} x={p.x} y={p.y} width={W} height={H}>
              <div
                className={cn(
                  'flex h-full flex-col rounded-[10px] border-[1.25px] border-gray-400 bg-white px-3 py-2',
                  prevIds.has(id) && 'border-dashed',
                )}
                title={t ? `${id} ${t.title}` : id}
              >
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[11px] text-gray-500">{id}</span>
                  {t?.assigneeId && <Avatar member={memberMap.get(t.assigneeId)} size="xs" className="ml-auto h-5 w-5 text-[10px]" />}
                </div>
                <p className="mt-0.5 line-clamp-2 text-[12.5px] font-semibold leading-snug text-gray-900">{t?.title ?? ''}</p>
              </div>
            </foreignObject>
          );
        })}
      </svg>
    </div>
  );
}

/** 驚嘆號圖示：滑鼠移上去、鍵盤聚焦或點一下才顯示說明，不佔版面 */
function InfoTip({ label, className, children }: { label: string; className?: string; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <div className={cn('relative inline-flex', className)} onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <button
        type="button"
        aria-label={label}
        aria-expanded={open}
        aria-describedby={open ? id : undefined}
        // 手機沒有滑鼠：點一下打開，點其他地方（失去焦點）關閉
        onClick={() => setOpen(true)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => e.key === 'Escape' && setOpen(false)}
        className="flex h-7 w-7 items-center justify-center rounded-full text-violet-600 transition-colors duration-150 hover:bg-violet-50 hover:text-violet-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-600"
      >
        <CircleAlert className="h-6 w-6" strokeWidth={1.75} />
      </button>
      {open && (
        <div
          id={id}
          role="tooltip"
          className="absolute right-0 top-full z-20 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-2xl border border-violet-100 bg-violet-50 p-3 text-xs leading-relaxed text-gray-600 shadow-lg"
        >
          {children}
        </div>
      )}
    </div>
  );
}

function Lane({
  title,
  hint,
  tone,
  items,
  taskMap,
  memberMap,
  action,
  notifyHint,
}: {
  title: string;
  hint: string;
  tone: Tone;
  items: GroupedTask[];
  taskMap: Map<string, Task>;
  memberMap: Map<string, Member>;
  action?: (t: Task) => React.ReactNode;
  /** Sprint 規劃時提醒 Leader：延後或調整會通知負責人 */
  notifyHint: boolean;
}) {
  return (
    <section className="rounded-3xl bg-gray-50 p-3" aria-label={title}>
      <header className="mb-2 px-1">
        <div className="flex items-center justify-between">
          <h4 className="text-sm font-semibold text-gray-900">{title}</h4>
          <Badge tone={tone} className="bg-white tabular-nums">
            {items.length}
          </Badge>
        </div>
        <p className="mt-0.5 text-xs text-gray-500">{hint}</p>
      </header>
      {/* 任務多時清單在欄內捲動，三欄維持一樣高、不會把頁面撐得很長 */}
      <ul className="max-h-[520px] space-y-2 overflow-y-auto pr-1">
        {items.map(({ task, deps }) => (
          <li key={task.id} className="rounded-2xl border border-gray-100 bg-white p-3 text-sm">
            <div className="flex items-center gap-2">
              <span className="font-mono text-[11px] text-gray-500">{task.id}</span>
              <span className="ml-auto inline-flex items-center gap-1.5 text-xs tabular-nums text-gray-500">
                <Avatar member={memberMap.get(task.assigneeId)} size="xs" />
                {task.storyPoints} SP
              </span>
            </div>
            <p className="mt-1 font-medium text-gray-900">{task.title}</p>
            {deps.map((d) => {
              const dep = taskMap.get(d.dependsOnId);
              return (
                <p key={d.dependsOnId} className="mt-1.5 text-xs text-gray-600">
                  <Badge tone={RISK[d.risk].tone} className="mr-1.5 h-5">
                    {RISK[d.risk].label}
                  </Badge>
                  依賴 <span className="font-medium">{d.dependsOnId}</span> {dep?.title}
                  {dep && `（${TASK_STATES[dep.state].label}）`}：{d.reason}
                </p>
              );
            })}
            {notifyHint && task.assigneeId && deps.length > 0 && (
              <p className="mt-1 text-xs text-gray-500">負責人 {mention(memberMap.get(task.assigneeId)?.name)} 會收到延後或調整的通知</p>
            )}
            {action?.(task)}
          </li>
        ))}
        {!items.length && <li className="px-2 py-3 text-center text-xs text-gray-400">沒有任務</li>}
      </ul>
    </section>
  );
}

/** G2：依賴圖與「可平行 / 需等待 / 建議延後」分組；Leader 可以延後任務，受影響的成員會收到通知並回覆 */
export function DependencyPanel({ tasks, dependencies, taskMap, memberMap, isLead, context = 'planning' }: Props) {
  const { deferTask } = usePlanningMutations();
  const groups = useMemo(() => groupTasks(tasks, dependencies), [tasks, dependencies]);

  if (!tasks.length)
    return <EmptyState icon={Sparkles} title="還沒有任務可以分析" description="AI 拆解完成後，會在這裡分析任務之間與上一個 Sprint 的相依性。" />;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-gray-500">
        {dependencies.length > 0 && (
          <>
            {LEGEND.map((r) => (
              <span key={r} className="inline-flex items-center gap-1.5">
                <span aria-hidden className="inline-block h-0.5 w-5 rounded-full" style={{ backgroundColor: RISK[r].stroke }} />
                {RISK[r].legend}
              </span>
            ))}
            {dependencies.some((d) => d.scope === 'prev') && (
              <span className="inline-flex items-center gap-1.5">
                <span aria-hidden className="inline-block h-3 w-5 rounded border border-dashed border-gray-400" />
                上一個 Sprint 的任務
              </span>
            )}
          </>
        )}
        <InfoTip label="AI 相依性分析說明" className="ml-auto">
          <p className="mb-1 font-semibold text-violet-700">AI 相依性分析</p>
          {!dependencies.length
            ? '沒有發現相依性，所有任務都可以平行開始。'
            : context === 'history'
              ? '這個 Sprint 已結束，依目前的任務狀態顯示相依：仍在「需等待」或「建議延後」的任務，代表前置任務在 Sprint 結束時還沒完成，可以在回顧時討論原因。'
              : context === 'board'
                ? '依任務之間與上一個 Sprint 的相依性分組：可平行的任務可以同時進行；需等待的要等前置任務完成；前置任務已延後的，請和 Leader 討論怎麼處理。前置任務完成後會自動更新。'
                : '依任務之間與上一個 Sprint 的相依性分組：可平行的任務優先安排；需等待的排在後面；前置任務已延後的建議一併延後。延後或調整會通知負責人，由他同意或提出異議。'}
        </InfoTip>
      </div>
      <Graph dependencies={dependencies} taskMap={taskMap} memberMap={memberMap} />
      <div className="grid gap-3 lg:grid-cols-3">
        <Lane title="可平行" hint="可以同時開始，點數大的優先" tone="sky" items={groups.parallel} taskMap={taskMap} memberMap={memberMap} notifyHint={context === 'planning'} />
        <Lane title="需等待" hint="前置任務尚未完成，排在後面" tone="orange" items={groups.waiting} taskMap={taskMap} memberMap={memberMap} notifyHint={context === 'planning'} />
        <Lane
          title="建議延後"
          hint="前置任務已延後，無法如期開始"
          tone="red"
          items={groups.deferSuggest}
          taskMap={taskMap}
          memberMap={memberMap}
          notifyHint={context === 'planning'}
          action={(t) =>
            context === 'planning' && isLead && (EDITABLE_PLAN_STATES.includes(t.state) || t.state === 'PENDING_MEMBER') ? (
              <Button size="xs" className="mt-2" loading={deferTask.isPending} onClick={() => deferTask.mutate(t.id)}>
                延後此任務
              </Button>
            ) : null
          }
        />
      </div>
    </div>
  );
}
