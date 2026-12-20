import { AlertTriangle, CheckCircle2, Clock, HelpCircle, Pencil, Plus, Sparkles, Trash2 } from 'lucide-react';
import { Badge, Button, Callout, Card, CardHeader } from '@/components/ui';
import { AnalyzeProgress } from '@/features/planning/components/AnalyzeProgress';
import { cn } from '@/lib/cn';
import { friendlyError } from '@/lib/errors';
import { AC_VERDICT } from '@/lib/collab';
import { absoluteTime, relativeTime } from '@/lib/format';
import type { AcceptanceCheck, AcceptanceItemState, AcVerdict, Task } from '@/types';
import type { EditTarget } from './CriteriaEditor';

/** 沿用規劃流程的 AI 進度元件；步驟依 logs/ai-calls.jsonl 的實測（通常約 10 秒）平均推進 */
const CHECK_STEPS = ['讀取 PR 與程式碼', '對照每條驗收條件', '整理結果'];
const CHECK_SECONDS = 20;

/** AI 引用的「檔案:行號」連到 GitHub 上 AI 檢查時那個 commit 的那一行；沒有 commit 時連到 PR 的檔案頁 */
function refLink(task: Task, state: AcceptanceItemState): string | null {
  const ref = state.aiRef;
  const pr = task.pr?.url;
  const repo = pr?.match(/^(https:\/\/github\.com\/[^/]+\/[^/]+)\/pull\/\d+/)?.[1];
  if (!ref || !repo) return null;
  const cut = ref.lastIndexOf(':');
  if (cut < 1) return null;
  const path = ref.slice(0, cut);
  const line = ref.slice(cut + 1);
  return state.aiCommit ? `${repo}/blob/${state.aiCommit}/${path}#L${line}` : `${pr}/files`;
}

/** 判斷除了顏色，還有圖示與文字，色盲或黑白列印也看得出差別 */
const VERDICT_ICON: Record<AcVerdict, typeof CheckCircle2> = { met: CheckCircle2, unclear: HelpCircle, mismatch: AlertTriangle };

/** AI 檢查（團隊每位成員都可以請 AI 檢查，結果存在資料庫；沒有傳入時，這張卡片只顯示條件本身） */
export interface CriteriaReview {
  /** 每條驗收條件的狀態，長度與驗收條件相同 */
  items: AcceptanceItemState[];
  /** 能不能按「請 AI 幫我看」 */
  canAsk: boolean;
  /** 不能按時給使用者看的原因（例如還沒有 PR） */
  askHint?: string;
  asking: boolean;
  onAsk: () => void;
  /** 最近一次「請 AI 幫我看」失敗的原因（成功或重新按下後為 null） */
  askError?: unknown;
  /** 這次瀏覽器裡剛檢查的完整結果（只用來顯示整體總結；每條的判斷已經存在 items 裡） */
  check?: AcceptanceCheck;
  /** AI 檢查之後 PR 又有新的 commit：判斷可能已經過期 */
  stale: boolean;
}

/** 勾選驗收條件（任何專案成員都可以勾，所有人看到同一份）；沒有傳入時顯示編號、不能勾 */
export interface CriteriaTick {
  /** 每條驗收條件的狀態，長度與驗收條件相同 */
  items: AcceptanceItemState[];
  onToggle: (index: number, checked: boolean) => void;
  /** 成員 id → 顯示名稱，用來顯示「誰勾的」 */
  nameOf: (id: string) => string | undefined;
}

/** 修改驗收條件（每位成員都可以直接改，立刻生效並留下修改紀錄）；沒有傳入時不顯示編輯按鈕 */
export interface CriteriaEdit {
  onEdit: (target: EditTarget) => void;
  /** 曾經被修改過的條件內容，卡片上標示「已修改」 */
  revised: Set<string>;
}

interface Props {
  task: Task;
  /** 任務頁顯示 AI 技術分析；驗收頁只需要條件本身 */
  showDescription?: boolean;
  /** 傳入時，任務目標顯示在條件上方，標題改成「任務目標與驗收條件」（規格分頁用） */
  goal?: string;
  /** 放在固定高度的容器時傳入 h-full：條件太多時在卡片內捲動 */
  className?: string;
  review?: CriteriaReview;
  edit?: CriteriaEdit;
  tick?: CriteriaTick;
}

export function AcceptanceCriteria({ task, showDescription = true, goal, className, review, edit, tick }: Props) {
  const criteria = task.acceptanceCriteria;
  const ticked = tick ? criteria.filter((_, i) => tick.items[i]?.checked).length : 0;
  const everChecked = review?.items.some((i) => i.ai);
  // 重新整理後只剩資料庫裡每條的結論，用它拼出「上次檢查」的一句總結，不必再花一次 AI 才知道大概狀況
  const judged = review?.items.filter((i) => i.ai) ?? [];
  const lastAt = judged.map((i) => i.aiAt).filter((t): t is string => !!t).sort().at(-1);
  const countOf = (v: AcVerdict) => judged.filter((i) => i.ai === v).length;
  return (
    <Card className={cn('flex min-h-0 flex-col p-5', className)}>
      <CardHeader
        title={goal != null ? '任務目標與驗收條件' : '驗收條件'}
        description={
          tick
            ? `已勾選 ${ticked} / ${criteria.length} 條${review ? ` · AI 判斷符合 ${countOf('met')} 條` : ''}`
            : review
              ? `AI 判斷符合 ${countOf('met')} / ${criteria.length} 條`
              : `共 ${criteria.length} 條`
        }
        className="mb-3 shrink-0"
        action={
          review?.canAsk ? (
            <Button size="sm" loading={review.asking} onClick={review.onAsk}>
              <Sparkles className="h-4 w-4" strokeWidth={1.75} />
              {everChecked ? '重新檢查' : '請 AI 幫我看'}
            </Button>
          ) : undefined
        }
      />
      {review && (
        <p className="mb-3 flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 text-sm text-gray-600" aria-live="polite">
          <Clock className="h-4 w-4 text-gray-400" strokeWidth={1.75} aria-hidden />
          <span className="font-medium text-gray-700">AI 檢查同步時間</span>
          {lastAt ? (
            <span className="tabular-nums">
              {absoluteTime(lastAt)}
              <span className="text-gray-400">（{relativeTime(lastAt)}）</span>
            </span>
          ) : (
            <span className="text-gray-500">還沒有檢查過</span>
          )}
        </p>
      )}
      {review?.check && (
        <p className="mb-3 shrink-0 rounded-2xl bg-violet-50 px-3 py-2 text-sm text-violet-900" aria-live="polite">
          {review.check.summary}
        </p>
      )}
      {review && !review.check && judged.length > 0 && !review.asking && (
        <p className="mb-3 shrink-0 text-xs text-gray-500">
          {countOf('met')} 條看起來符合、{countOf('unclear')} 條無法確認、{countOf('mismatch')} 條可能不符
        </p>
      )}
      {review?.canAsk && !everChecked && !review.asking && review.askError == null && (
        <p className="mb-3 shrink-0 text-xs text-gray-500">
          想確認有沒有漏做？按「請 AI 幫我看」，AI 會對照 PR 的程式碼逐條說明看起來符不符合；團隊每位成員都可以使用，結果會存起來給大家看。
        </p>
      )}
      {review?.askError != null && !review.asking && (
        <Callout tone="danger" title="AI 檢查沒有成功" className="mb-3 shrink-0">
          {friendlyError(review.askError).message}
          {friendlyError(review.askError).hint && <span className="block text-xs">{friendlyError(review.askError).hint}</span>}
          <Button size="xs" className="mt-2" onClick={review.onAsk}>
            再試一次
          </Button>
        </Callout>
      )}
      {(() => {
        // 變更太大時，有些檔案因為超過上限沒有讀：AI 看到的只是一部分，判斷可能不完整（只在剛檢查完時顯示）
        const left = review?.check?.codeSkipped?.filter((s) => s.endsWith('（超過總量上限）')).length ?? 0;
        return left > 0 && !review?.asking ? (
          <p className="mb-3 shrink-0 rounded-2xl bg-orange-50 px-3 py-2 text-sm text-orange-800" role="status">
            這個 PR 變更很大，AI 只讀了 {review?.check?.codeFiles?.length ?? 0} 個檔案，另外 {left} 個因為超過上限沒有讀到，判斷可能不完整；展開「更多檢查細節」可以看到哪些沒讀。
          </p>
        ) : null;
      })()}
      {review?.stale && !review.asking && (
        <p className="mb-3 shrink-0 rounded-2xl bg-orange-50 px-3 py-2 text-sm text-orange-800" role="status">PR 之後又有新的 commit，下面 AI 的判斷可能已經過期，建議重新檢查。</p>
      )}
      {review?.asking && (
        <div className="mb-3 shrink-0">
          <AnalyzeProgress title="AI 正在檢查驗收條件" steps={CHECK_STEPS} expectedSeconds={CHECK_SECONDS} />
        </div>
      )}
      {goal != null && (
        <div className="mb-4 shrink-0 rounded-2xl bg-gray-50 px-4 py-3">
          <div className="mb-1 text-xs font-medium text-gray-500">任務目標</div>
          <p className="whitespace-pre-line break-words text-sm leading-6 text-gray-900">{goal || '尚未填寫任務目標'}</p>
        </div>
      )}
      {criteria.length ? (
        <ol className="min-h-0 flex-1 divide-y divide-gray-100 overflow-y-auto">
          {criteria.map((ac, i) => {
            const state = review?.items[i];
            const href = state?.aiRef ? refLink(task, state) : null;
            const mark = tick?.items[i];
            const done = !!mark?.checked;
            const boxId = `ac-${task.id}-${i}`;
            return (
              <li key={i} className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
                {tick ? (
                  // 原生 checkbox：鍵盤（Tab、空白鍵）與螢幕報讀都能用；文字是它的 label，點文字也能勾
                  <input
                    id={boxId}
                    type="checkbox"
                    checked={done}
                    onChange={(e) => tick.onToggle(i, e.target.checked)}
                    className="mt-1 h-4 w-4 shrink-0 cursor-pointer rounded border-gray-300 accent-neutral-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20"
                  />
                ) : (
                  <span className="mt-px flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-gray-100 text-xs tabular-nums text-gray-600">{i + 1}</span>
                )}
                <div className="min-w-0 flex-1">
                  <div className="break-words text-sm leading-6 text-gray-900">
                    {tick ? (
                      <label htmlFor={boxId} className={cn('cursor-pointer transition-colors', done && 'text-gray-400 line-through decoration-gray-400')}>
                        <span className="sr-only">第 {i + 1} 條：</span>
                        {ac}
                      </label>
                    ) : (
                      ac
                    )}
                    {edit?.revised.has(ac) && <Badge tone="violet" className="ml-2 align-middle">已修改</Badge>}
                    {task.aiAddedCriteria?.includes(ac) && (
                      <Badge tone="violet" className="ml-2 align-middle" title="新 branch 的 AI 檢查新增的條件">
                        AI 新增
                      </Badge>
                    )}
                  </div>
                  {done && mark?.byId && (
                    <p className="mt-0.5 text-xs text-gray-400">
                      {tick?.nameOf(mark.byId) ?? '成員'} 已勾選{mark.at && <span className="tabular-nums">・{absoluteTime(mark.at)}</span>}
                    </p>
                  )}
                  {state?.ai && (
                    <div className={cn('mt-1.5 grid gap-x-3 gap-y-1 text-sm text-gray-600 sm:grid-cols-[auto_minmax(0,1fr)_auto]', review?.stale && 'opacity-60')}>
                      <Badge tone={AC_VERDICT[state.ai].tone} className="self-start">
                        {(() => {
                          const Icon = VERDICT_ICON[state.ai];
                          return <Icon className="h-3 w-3" strokeWidth={2} aria-hidden />;
                        })()}
                        {AC_VERDICT[state.ai].label}
                      </Badge>
                      <span className="min-w-0 break-words">
                        {state.aiReason}
                        {state.aiRef &&
                          (href ? (
                            <a href={href} target="_blank" rel="noreferrer" className="ml-1.5 font-mono text-xs text-violet-700 underline-offset-2 hover:underline">
                              {state.aiRef}
                            </a>
                          ) : (
                            <span className="ml-1.5 font-mono text-xs text-gray-500">{state.aiRef}</span>
                          ))}
                        {state.aiPrev === 'met' && state.ai !== 'met' && <Badge tone="red" className="ml-2 align-middle">比上次差</Badge>}
                      </span>
                      {state.aiAt && (
                        <span className="text-xs tabular-nums text-gray-400" title={`AI 檢查於 ${absoluteTime(state.aiAt)}`}>
                          {absoluteTime(state.aiAt)}
                        </span>
                      )}
                    </div>
                  )}
                </div>
                {edit && (
                  <div className="flex shrink-0 gap-0.5">
                    <button type="button" onClick={() => edit.onEdit({ op: 'replace', index: i })} aria-label={`修改第 ${i + 1} 條`} title="修改" className="rounded-md p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20">
                      <Pencil className="h-3.5 w-3.5" strokeWidth={1.75} />
                    </button>
                    {criteria.length > 1 && (
                      <button type="button" onClick={() => edit.onEdit({ op: 'remove', index: i })} aria-label={`刪除第 ${i + 1} 條`} title="刪除" className="rounded-md p-1.5 text-gray-400 hover:bg-gray-100 hover:text-red-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20">
                        <Trash2 className="h-3.5 w-3.5" strokeWidth={1.75} />
                      </button>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="text-sm text-gray-500">這個任務還沒有驗收條件。</p>
      )}
      {edit && (
        <div className="mt-3 flex shrink-0 flex-wrap items-center gap-2">
          <Button size="xs" onClick={() => edit.onEdit({ op: 'add', index: null })}>
            <Plus className="h-3.5 w-3.5" strokeWidth={1.75} />
            新增條件
          </Button>
          <span className="text-xs text-gray-500">
            條件有誤或實作方向改變？每位成員都可以直接修改，會留下修改紀錄並通知負責人。
          </span>
        </div>
      )}
      {review && !review.canAsk && review.askHint && <p className="mt-3 shrink-0 text-xs text-gray-500">{review.askHint}</p>}
      {showDescription && task.description && <p className="mt-4 shrink-0 text-xs text-gray-500">{task.description}</p>}
    </Card>
  );
}
