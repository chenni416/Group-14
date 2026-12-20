import { CheckCircle2, ExternalLink, GitPullRequest, XCircle } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { Badge, Callout, Card, CardHeader, EmptyState } from '@/components/ui';
import { useCurrentUser, useProject } from '@/hooks/queries';
import { useAcceptanceCheck, useAcceptanceRecords, useRunAcceptanceCheck, useSetAcTick } from '@/hooks/useCollab';
import { useTaskCommits } from '@/hooks/useGithubSync';
import { useTaskDrawer } from '@/hooks/useTaskDrawer';
import { AC_VERDICT, TEST_STATUS } from '@/lib/collab';
import { mention, relativeTime } from '@/lib/format';
import { USE_MOCK } from '@/services';
import { BOARD_STATES, EMPTY_ITEM, type AcceptanceCheck, type AcceptanceItemState, type AcVerdict, type Member, type Task } from '@/types';
import { AcceptanceCriteria, type CriteriaReview, type CriteriaTick } from './AcceptanceCriteria';
import { CriteriaChangeDialog, CriteriaHistory } from './CriteriaEditor';
import { useCriteriaEditing } from '../hooks/useCriteriaEditing';
import { GithubActivityCard } from './GithubActivityCard';
import { PullRequestDetail } from './PullRequestDetail';

interface Props {
  task: Task;
  memberMap: Map<string, Member>;
}

function Lines({ label, items }: { label: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <div>
      <div className="mb-1 text-xs font-medium text-gray-500">{label}</div>
      <ul className="list-disc space-y-0.5 pl-5 text-sm text-gray-800">
        {items.map((l) => (
          <li key={l}>{l}</li>
        ))}
      </ul>
    </div>
  );
}

/** Pull Request：GitHub 同步到的 PR 與帶入的交付內容 */
function DeliverySummary({ task }: { task: Task }) {
  const d = task.delivery;
  const { section } = useTaskDrawer();
  const ref = useRef<HTMLDivElement>(null);
  // 從 Task 總覽的 PR 卡片點進來（?section=pr）時直接捲到這一區
  useEffect(() => {
    if (section === 'pr' && d) ref.current?.scrollIntoView({ block: 'start', behavior: 'smooth' });
  }, [section, d]);
  if (!d) return null;
  const lines = (s: string) => s.split('\n').map((l) => l.trim()).filter(Boolean);
  return (
    <Card ref={ref} className="scroll-mt-4 space-y-3 p-5">
      <CardHeader
        title="Pull Request"
        description={d.auto ? `GitHub 同步偵測到 PR，${relativeTime(d.submittedAt)}自動帶入` : `提交於 ${relativeTime(d.submittedAt)}`}
        action={d.auto ? <Badge tone="sky">GitHub 同步</Badge> : undefined}
        className="mb-0"
      />
      {/* 有同步到 PR 時顯示完整 PR；沒有連結 GitHub時只有成員填的連結 */}
      {task.pr ? (
        <PullRequestDetail pr={task.pr} />
      ) : (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <ExternalLink className="h-4 w-4 text-gray-400" strokeWidth={1.75} />
          {/^https?:\/\//.test(d.prUrl) ? (
            <a href={d.prUrl} target="_blank" rel="noreferrer" className="break-all font-mono text-xs text-gray-700 hover:underline">
              {d.prUrl}
            </a>
          ) : (
            <span className="break-all font-mono text-xs text-gray-700">{d.prUrl}</span>
          )}
          {USE_MOCK && <Badge>mock</Badge>}
        </div>
      )}
      <div>
        <div className="mb-1 text-xs font-medium text-gray-500">交付物</div>
        <ul className="space-y-1 text-sm">
          {d.deliverables.map((x) => (
            <li key={x.text} className="flex items-center gap-2">
              <Badge tone={x.provided ? 'sky' : 'orange'}>{x.provided ? '已提供' : '未提供'}</Badge>
              {x.text}
            </li>
          ))}
        </ul>
      </div>
      {d.testNote && <Lines label="測試結果說明" items={[d.testNote]} />}
      <Lines label="未完成項目" items={lines(d.unfinished)} />
      <Lines label="待確認問題" items={lines(d.questions)} />
    </Card>
  );
}

function VerdictBadge({ v }: { v: AcVerdict }) {
  return (
    <Badge tone={AC_VERDICT[v].tone} dot>
      {AC_VERDICT[v].label}
    </Badge>
  );
}

/** AI 檢查之外的補充資料（交付物、測試、變更檔案…）：預設收合，需要時才展開，主畫面只看每條驗收條件 */
function CheckDetails({ check }: { check: AcceptanceCheck }) {
  const test = TEST_STATUS[check.tests];
  return (
    <Card className="p-5">
      <details>
        <summary className="cursor-pointer text-sm font-medium text-gray-700">更多檢查細節（交付物、測試、變更檔案）</summary>
        <div className="mt-4 space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-xs text-gray-500">交付物</span>
            <Badge tone={check.deliverablesComplete ? 'sky' : 'orange'} dot>
              {check.deliverablesComplete ? '齊全' : '不齊全'}
            </Badge>
            {check.missingDeliverables.length > 0 && <span className="text-gray-600">缺：{check.missingDeliverables.join('、')}</span>}
          </div>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-xs text-gray-500">測試結果</span>
            <Badge tone={test.tone} dot>
              {test.label}
            </Badge>
            <span className="text-gray-600">{check.testSummary}</span>
          </div>
          {check.goalMatch.map((g) => (
            <div key={g.label} className="flex flex-wrap items-center gap-2 text-sm">
              <span className="w-20 shrink-0 text-xs text-gray-500">{g.label}</span>
              <VerdictBadge v={g.verdict} />
              <span className="text-gray-700">{g.detail}</span>
            </div>
          ))}
          {check.codeNote && <Callout tone="warning">{check.codeNote}</Callout>}
          <Lines label="AI 讀了這些檔案的程式碼" items={check.codeFiles ?? []} />
          <Lines label="略過的檔案" items={check.codeSkipped ?? []} />
          <Lines label={USE_MOCK ? '變更檔案（mock）' : '變更檔案'} items={check.changedFiles} />
          <Lines label="未完成項目" items={check.unfinished} />
          <Lines label="需要確認的問題" items={check.questions} />
        </div>
      </details>
    </Card>
  );
}

/** 驗收紀錄（歷史）：以前在平台上核准或要求修改時保留的逐條判斷與證據；現在審查在 GitHub 進行，不會再新增 */
function RecordsCard({ task, memberMap }: { task: Task; memberMap: Map<string, Member> }) {
  const { data: records = [] } = useAcceptanceRecords(task.id);
  if (!records.length) return null;
  return (
    <Card className="space-y-3 p-5">
      <CardHeader title="驗收紀錄" description="決策與對應證據" className="mb-0" />
      {records.map((r) => (
        <div key={r.id} className="rounded-2xl border border-gray-100 p-3">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <Badge tone={r.decision === 'approved' ? 'sky' : 'orange'} dot>
              {r.decision === 'approved' ? '核准' : '要求修改'}
            </Badge>
            <span>{mention(memberMap.get(r.reviewerId)?.name)}</span>
            <span className="text-xs text-gray-500">{relativeTime(r.at)}</span>
          </div>
          {r.reason && <p className="mt-1 text-sm text-gray-700">{r.reason}</p>}
          <ul className="mt-2 space-y-1 text-xs text-gray-600">
            {r.items.map((it, i) => (
              <li key={it.ac} className="flex flex-wrap items-center gap-2">
                <span className="tabular-nums text-gray-500">{i + 1}.</span>
                <VerdictBadge v={it.reviewer ?? it.ai} />
                <span className="text-gray-800">{it.ac}</span>
                <span>· {it.evidence}</span>
                {it.note && <span className="text-gray-800">· 備註：{it.note}</span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </Card>
  );
}

const PR_STATE_LABEL = { open: '開啟中', merged: '已合併', closed: '已關閉' } as const;
const REVIEW_LABEL = { approved: '已核准', changes_requested: '被要求修改', commented: '有留言', none: '' } as const;

/**
 * 驗收概況：一排小標籤，不用往下捲就知道 GitHub 上的進度（PR、CI、審查、commit 數）與 AI 目前判斷幾條符合。
 * 放在驗收條件上方，詳細內容在下面的 Commits 與 Pull Request
 */
function Overview({ task, items, commits }: { task: Task; items: AcceptanceItemState[]; commits: number | null }) {
  const total = task.acceptanceCriteria.length;
  const met = items.filter((i) => i.ai === 'met').length;
  const mismatch = items.filter((i) => i.ai === 'mismatch').length;
  const checked = items.some((i) => i.ai);
  const pr = task.pr;
  const ci = pr?.tests;
  const review = pr?.reviewState ? REVIEW_LABEL[pr.reviewState] : '';
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-2xl bg-gray-50 px-4 py-3 text-sm text-gray-700" role="status" aria-label="驗收概況">
      {pr ? (
        <Badge tone={pr.status === 'merged' ? 'violet' : pr.status === 'closed' ? 'neutral' : 'sky'} dot>
          {pr.url ? (
            <a href={pr.url} target="_blank" rel="noreferrer" className="hover:underline">
              PR #{pr.number}
            </a>
          ) : (
            <>PR #{pr.number}</>
          )}
          ・{pr.draft ? '草稿' : PR_STATE_LABEL[pr.status]}
        </Badge>
      ) : (
        <Badge tone="neutral">還沒有 PR</Badge>
      )}
      {ci === 'failed' && (
        <Badge tone="red">
          <XCircle className="h-3 w-3" strokeWidth={2} aria-hidden />
          CI 未通過
        </Badge>
      )}
      {ci === 'passed' && (
        <Badge tone="sky">
          <CheckCircle2 className="h-3 w-3" strokeWidth={2} aria-hidden />
          CI 通過
        </Badge>
      )}
      {review && (
        <Badge tone={pr?.reviewState === 'changes_requested' ? 'orange' : 'neutral'}>審查：{review}</Badge>
      )}
      {commits !== null && <span className="text-xs text-gray-500">{commits} 個 commit</span>}
      <span className="ml-auto flex flex-wrap items-center gap-x-3">
        {checked ? <span>AI 判斷 {met} / {total} 條符合</span> : <span className="text-xs text-gray-500">AI 還沒有檢查</span>}
        {mismatch > 0 && <span className="text-red-700">其中 {mismatch} 條可能不符</span>}
      </span>
    </div>
  );
}

/** G5：驗收分頁（驗收條件與 AI 檢查在最上面；任務狀態由 GitHub 的 commit 與 PR 決定） */
export function DeliveryTab({ task, memberMap }: Props) {
  const { data: check } = useAcceptanceCheck(task.id);
  const runCheck = useRunAcceptanceCheck(task.id);
  const { data: me } = useCurrentUser();
  const setTick = useSetAcTick(task.id, me?.id);
  const { edit, changes: criteriaChanges, target: editTarget, closeDialog } = useCriteriaEditing(task);
  const { data: project } = useProject();
  const githubLinked = !!project?.gitIntegration && project.githubLinkStatus === 'linked';
  const showGithub = githubLinked && (BOARD_STATES as readonly string[]).includes(task.state);
  const { data: commitData } = useTaskCommits(task.id, showGithub);

  // 團隊每位成員都可以請 AI 幫忙看（任何看板狀態）；有 PR 或交付內容 AI 才有東西可以看
  const board = (BOARD_STATES as readonly string[]).includes(task.state);
  const items = task.acceptanceCriteria.map((_, i) => task.acceptanceItems?.[i] ?? EMPTY_ITEM);
  // AI 檢查時記下了 PR 的 commit；PR 現在的 commit 不一樣，代表之後又有新的提交
  const stale = !!task.pr?.headSha && items.some((it) => it.ai && it.aiCommit && it.aiCommit !== task.pr?.headSha);
  const hasMaterial = !!task.delivery || !!task.pr;
  const review: CriteriaReview | undefined = board
    ? {
        items,
        canAsk: hasMaterial,
        askHint: hasMaterial ? undefined : '還沒有 PR：開 PR 之後，任何成員都可以請 AI 檢查驗收條件。',
        asking: runCheck.isPending,
        onAsk: () => runCheck.mutate(),
        askError: runCheck.error,
        check,
        stale,
      }
    : undefined;

  // 任何專案成員都可以勾「這條做到了」，所有人看到同一份；只是標記，任務狀態仍由 GitHub 決定
  const tick: CriteriaTick = {
    items,
    onToggle: (index, checked) => setTick.mutate({ index, checked }),
    nameOf: (id) => memberMap.get(id)?.name,
  };

  return (
    <div className="space-y-6">
      {/* 1. 概況：一排標籤看完 GitHub 進度與 AI 判斷 */}
      {board && <Overview task={task} items={items} commits={showGithub && commitData ? commitData.commits.length : null} />}
      {/* 2. 左右兩欄：左邊 GitHub（Commits 在上、Pull Request 在下），右邊驗收條件與 AI 檢查；窄螢幕時上下排列 */}
      <div className="grid items-start gap-6 lg:grid-cols-2">
        <div className="order-2 min-w-0 space-y-6 lg:order-1">
          {showGithub && <GithubActivityCard task={task} memberMap={memberMap} className="max-h-[18rem]" />}
          {task.delivery ? (
            <DeliverySummary task={task} />
          ) : task.pr ? (
            <Card className="space-y-3 p-5">
              <CardHeader title="Pull Request" className="mb-0" />
              <PullRequestDetail pr={task.pr} />
            </Card>
          ) : (
            <Card>
              <EmptyState
                icon={GitPullRequest}
                title="Pull Request：還沒有 PR"
                description={
                  githubLinked
                    ? '在任務的 branch 開 PR 後，這裡會自動顯示 PR 與交付內容；任務狀態也會跟著 GitHub：開 PR 進入 In Review，合併後完成。'
                    : '專案沒有連結 GitHub，沒有 PR 可以顯示。'
                }
              />
            </Card>
          )}
        </div>
        <div className="order-1 min-w-0 lg:order-2">
          <AcceptanceCriteria task={task} showDescription={false} review={review} edit={edit} tick={tick} />
          <CriteriaChangeDialog task={task} target={editTarget} onClose={closeDialog} />
        </div>
      </div>
      {/* 4. 參考資料放最後，預設收合：AI 檢查細節、驗收條件的修改紀錄、驗收紀錄 */}
      {check && <CheckDetails check={check} />}
      <CriteriaHistory changes={criteriaChanges} memberMap={memberMap} />
      <RecordsCard task={task} memberMap={memberMap} />
    </div>
  );
}
