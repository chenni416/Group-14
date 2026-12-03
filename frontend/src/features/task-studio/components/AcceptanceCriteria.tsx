import { AlertTriangle, CheckCircle2, HelpCircle, Pencil, Plus, Sparkles, Trash2 } from 'lucide-react';
import { Badge, Button, Callout, Card, CardHeader } from '@/components/ui';
import { AnalyzeProgress } from '@/features/planning/components/AnalyzeProgress';
import { cn } from '@/lib/cn';
import { friendlyError } from '@/lib/errors';
import { AC_VERDICT } from '@/lib/collab';
import { relativeTime } from '@/lib/format';
import type { AcceptanceCheck, AcceptanceItemState, AcVerdict, Member, Task } from '@/types';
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

/** 勾選與 AI 檢查（只有開始開發之後的任務才有；沒有傳入時，這張卡片只顯示條件本身） */
export interface CriteriaReview {
  /** 每條驗收條件的狀態，長度與驗收條件相同 */
  items: AcceptanceItemState[];
  canTick: boolean;
  onTick: (index: number, checked: boolean) => void;
  /** 能不能按「請 AI 幫我看」 */
  canAsk: boolean;
  asking: boolean;
  onAsk: () => void;
  /** 最近一次「請 AI 幫我看」失敗的原因（成功或重新按下後為 null） */
  askError?: unknown;
  /** 這次瀏覽器裡剛檢查的完整結果（只用來顯示整體總結；每條的判斷已經存在 items 裡） */
  check?: AcceptanceCheck;
  /** AI 檢查之後 PR 又有新的 commit：判斷可能已經過期 */
  stale: boolean;
  memberMap: Map<string, Member>;
}

/** 修改驗收條件（Leader 直接改，負責人與審查者變成建議）；沒有傳入時不顯示編輯按鈕 */
export interface CriteriaEdit {
  direct: boolean;
  onEdit: (target: EditTarget) => void;
  /** 曾經被修改過的條件內容，卡片上標示「已修改」 */
  revised: Set<string>;
}

interface Props {
  task: Task;
  /** 任務頁顯示 AI 技術分析；交付與驗收頁只需要條件本身 */
  showDescription?: boolean;
  /** 放在固定高度的容器時傳入 h-full：條件太多時在卡片內捲動 */
  className?: string;
  review?: CriteriaReview;
  edit?: CriteriaEdit;
}

export function AcceptanceCriteria({ task, showDescription = true, className, review, edit }: Props) {
  const criteria = task.acceptanceCriteria;
  const checked = review ? review.items.filter((t) => t.checked).length : 0;
  const everChecked = review?.items.some((i) => i.ai);
  return (
    <Card className={cn('flex min-h-0 flex-col p-5', className)}>
      <CardHeader
        title="驗收條件"
        description={review ? `已勾選 ${checked} / ${criteria.length} 條` : `Acceptance Criteria · ${criteria.length} 條`}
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
      {review?.check && <p className="mb-3 shrink-0 rounded-2xl bg-violet-50 px-3 py-2 text-sm text-violet-900">{review.check.summary}</p>}
      {review?.askError != null && !review.asking && (
        <Callout tone="danger" title="AI 檢查沒有成功" className="mb-3 shrink-0">
          {friendlyError(review.askError).message}
          {friendlyError(review.askError).hint && <span className="block text-xs">{friendlyError(review.askError).hint}</span>}
          <Button size="xs" className="mt-2" onClick={review.onAsk}>
            再試一次
          </Button>
        </Callout>
      )}
      {review?.stale && !review.asking && (
        <p className="mb-3 shrink-0 rounded-2xl bg-orange-50 px-3 py-2 text-sm text-orange-800">PR 之後又有新的 commit，下面 AI 的判斷可能已經過期，建議重新檢查。</p>
      )}
      {review?.asking && (
        <div className="mb-3 shrink-0">
          <AnalyzeProgress title="AI 正在檢查驗收條件" steps={CHECK_STEPS} expectedSeconds={CHECK_SECONDS} />
        </div>
      )}
      {criteria.length ? (
        <ol className="min-h-0 flex-1 divide-y divide-gray-100 overflow-y-auto">
          {criteria.map((ac, i) => {
            const state = review?.items[i];
            return (
              // 編號對齊第一行文字；長句換行時對齊文字開頭，不會繞到編號底下
              <li key={i} className="flex items-start gap-3 py-2.5 first:pt-0 last:pb-0">
                {review ? (
                  <input
                    type="checkbox"
                    checked={!!state?.checked}
                    disabled={!review.canTick}
                    onChange={(e) => review.onTick(i, e.target.checked)}
                    aria-label={`第 ${i + 1} 條驗收條件已完成`}
                    className="mt-1 h-4 w-4 shrink-0 rounded border-gray-300 accent-neutral-900 disabled:cursor-not-allowed"
                  />
                ) : (
                  <span className="mt-px flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-gray-100 text-[11px] tabular-nums text-gray-600">
                    {i + 1}
                  </span>
                )}
                <div className="min-w-0 flex-1">
                  <div className={cn('break-words text-sm leading-6 text-gray-700', state?.checked && 'text-gray-500 line-through decoration-gray-300')}>
                    {review && <span className="mr-1.5 text-xs tabular-nums text-gray-400">{i + 1}.</span>}
                    {ac}
                    {edit?.revised.has(ac) && <Badge tone="violet" className="ml-2 align-middle">已修改</Badge>}
                  </div>
                  {state?.ai && (
                    <div className={cn('mt-1 flex flex-wrap items-start gap-2 text-xs text-gray-600', review?.stale && 'opacity-60')}>
                      <Badge tone={AC_VERDICT[state.ai].tone}>
                        {(() => {
                          const Icon = VERDICT_ICON[state.ai];
                          return <Icon className="h-3 w-3" strokeWidth={2} aria-hidden />;
                        })()}
                        {AC_VERDICT[state.ai].label}
                      </Badge>
                      <span className="min-w-0 flex-1 break-words">
                        {state.aiReason}
                        {state.aiRef &&
                          (() => {
                            const href = refLink(task, state);
                            return href ? (
                              <a href={href} target="_blank" rel="noreferrer" className="ml-1.5 font-mono text-[11px] text-violet-700 underline-offset-2 hover:underline">
                                {state.aiRef}
                              </a>
                            ) : (
                              <span className="ml-1.5 font-mono text-[11px] text-gray-500">{state.aiRef}</span>
                            );
                          })()}
                      </span>
                      {state.aiPrev === 'met' && state.ai !== 'met' && <Badge tone="red">比上次差</Badge>}
                    </div>
                  )}
                  {state?.checked && state.at && (
                    <div className="mt-0.5 text-[11px] text-gray-400">
                      {review?.memberMap.get(state.byId ?? '')?.name ?? '成員'} 在 {relativeTime(state.at)}勾選
                    </div>
                  )}
                </div>
                {edit && (
                  <div className="flex shrink-0 gap-0.5">
                    <button type="button" onClick={() => edit.onEdit({ op: 'replace', index: i })} aria-label={`${edit.direct ? '修改' : '建議修改'}第 ${i + 1} 條`} title={edit.direct ? '修改' : '建議修改'} className="rounded-md p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700">
                      <Pencil className="h-3.5 w-3.5" strokeWidth={1.75} />
                    </button>
                    {criteria.length > 1 && (
                      <button type="button" onClick={() => edit.onEdit({ op: 'remove', index: i })} aria-label={`${edit.direct ? '刪除' : '建議刪除'}第 ${i + 1} 條`} title={edit.direct ? '刪除' : '建議刪除'} className="rounded-md p-1 text-gray-400 hover:bg-gray-100 hover:text-red-600">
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
        <div className="mt-3 shrink-0">
          <Button size="xs" onClick={() => edit.onEdit({ op: 'add', index: null })}>
            <Plus className="h-3.5 w-3.5" strokeWidth={1.75} />
            {edit.direct ? '新增條件' : '建議新增條件'}
          </Button>
        </div>
      )}
      {review && !review.canTick && <p className="mt-3 shrink-0 text-xs text-gray-500">只有負責人與審查者可以勾選。</p>}
      {showDescription && task.description && <p className="mt-4 shrink-0 text-xs text-gray-500">{task.description}</p>}
    </Card>
  );
}
