import { CheckCircle2, ExternalLink, GitPullRequest, XCircle } from 'lucide-react';
import { useState } from 'react';
import { Badge, Button, Callout, Card, CardHeader, EmptyState, Field, Input, Modal, Textarea } from '@/components/ui';
import { useProject } from '@/hooks/queries';
import { useAcceptanceCheck, useAcceptanceRecords, useCriteriaChanges, useExecutionPlans, useIssues, useRunAcceptanceCheck, useSetAcTick } from '@/hooks/useCollab';
import { useTaskActions } from '@/hooks/useTaskActions';
import { AC_VERDICT, TEST_STATUS, isOpenIssue } from '@/lib/collab';
import { REVIEW_POLICIES } from '@/lib/constants';
import { checklistProgress } from '@/lib/execution';
import { mention, relativeTime } from '@/lib/format';
import { canReview } from '@/lib/permissions';
import { USE_MOCK } from '@/services';
import { BOARD_STATES, EMPTY_ITEM, type AcceptanceCheck, type AcVerdict, type Member, type SubmitDeliveryInput, type Task } from '@/types';
import { AcceptanceCriteria, type CriteriaEdit, type CriteriaReview } from './AcceptanceCriteria';
import { CriteriaChangeDialog, CriteriaHistory, type EditTarget } from './CriteriaEditor';
import { GithubActivityCard } from './GithubActivityCard';
import { PullRequestDetail } from './PullRequestDetail';

interface Props {
  task: Task;
  me: Member;
  memberMap: Map<string, Member>;
}

/**
 * G5（成員端）：送審時提交交付內容。
 * 連結 GitHub 時，同步偵測到 PR 會自動填入並送審；這裡仍可手動送審（例如沒有連結 repo、或想先補充說明）。
 */
function DeliveryForm({ task, githubLinked }: { task: Task; githubLinked: boolean }) {
  const { submitReview } = useTaskActions();
  const { data: plans = [] } = useExecutionPlans();
  const { data: issues = [] } = useIssues();
  const prev = task.delivery;
  const [form, setForm] = useState<SubmitDeliveryInput>({
    prUrl: prev?.prUrl || task.pr?.url || '',
    deliverables: task.deliverables.map((text) => ({ text, provided: prev?.deliverables.find((d) => d.text === text)?.provided ?? false })),
    testNote: prev?.testNote ?? '',
    unfinished: prev?.unfinished ?? '',
    questions: prev?.questions ?? '',
  });

  const plan = plans.find((p) => p.taskId === task.id);
  const progress = checklistProgress(plan);
  const openIssues = issues.filter((i) => i.taskId === task.id && isOpenIssue(i)).length;
  const warnings = [
    !form.prUrl.trim() && '還沒有填 PR 連結（必填）',
    form.deliverables.some((d) => !d.provided) && '有交付物尚未提供',
    plan && progress.done < progress.total && `執行計畫的 Checklist 還有 ${progress.total - progress.done} 項沒完成`,
    openIssues > 0 && `還有 ${openIssues} 個問題尚未結案`,
    !form.testNote.trim() && '沒有填寫測試結果說明',
  ].filter((w): w is string => !!w);

  return (
    <Card className="space-y-4 p-5">
      <CardHeader title="提交交付並送審" description={`送出後將套用審查策略：${REVIEW_POLICIES[task.policy.mode].label}`} className="mb-0" />
      <Field label="PR 連結" htmlFor="dl-pr">
        <Input id="dl-pr" value={form.prUrl} onChange={(e) => setForm({ ...form, prUrl: e.target.value })} placeholder="https://github.com/owner/repo/pull/123" />
        <p className="mt-1 text-xs text-gray-500">
          {USE_MOCK
            ? '原型中只記錄文字，不會連到 GitHub；PR 內容與測試結果由 mock 資料產生。'
            : githubLinked
              ? '開 PR 後到看板按「同步 GitHub」，系統會自動填入 PR 並送審；也可以在這裡手動送審。'
              : '專案沒有連結 GitHub，只記錄 PR 連結。'}
        </p>
      </Field>
      <div>
        <div className="mb-1.5 text-xs font-medium text-gray-500">交付物（逐項對應任務的 Deliverables）</div>
        <ul className="space-y-1.5">
          {form.deliverables.map((d, i) => (
            <li key={d.text}>
              <label className="flex items-center gap-2 text-sm text-gray-800">
                <input
                  type="checkbox"
                  checked={d.provided}
                  onChange={(e) => setForm({ ...form, deliverables: form.deliverables.map((x, k) => (k === i ? { ...x, provided: e.target.checked } : x)) })}
                  className="h-4 w-4 rounded border-gray-300 accent-neutral-900"
                />
                {d.text}
              </label>
            </li>
          ))}
        </ul>
      </div>
      <Field label="測試結果說明" htmlFor="dl-test">
        <Textarea id="dl-test" rows={2} value={form.testNote} onChange={(e) => setForm({ ...form, testNote: e.target.value })} placeholder="跑了哪些測試？結果如何？" />
      </Field>
      <Field label="未完成項目（一行一項）" htmlFor="dl-unfinished">
        <Textarea id="dl-unfinished" rows={2} value={form.unfinished} onChange={(e) => setForm({ ...form, unfinished: e.target.value })} />
      </Field>
      <Field label="需要審查者確認的問題（一行一項）" htmlFor="dl-questions">
        <Textarea id="dl-questions" rows={2} value={form.questions} onChange={(e) => setForm({ ...form, questions: e.target.value })} />
      </Field>
      {warnings.length > 0 && (
        <Callout tone="warning" title="送出前提醒（仍可送出，審查者會看到這些項目）">
          <ul className="list-disc space-y-0.5 pl-5">
            {warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </Callout>
      )}
      <div className="flex justify-end">
        <Button variant="primary" loading={submitReview.isPending} disabled={!form.prUrl.trim()} onClick={() => submitReview.mutate({ id: task.id, delivery: form })}>
          <GitPullRequest className="h-4 w-4" strokeWidth={1.75} />
          提交交付並送審
        </Button>
      </div>
    </Card>
  );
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

/** 已提交的交付內容 */
function DeliverySummary({ task }: { task: Task }) {
  const d = task.delivery;
  if (!d) return null;
  const lines = (s: string) => s.split('\n').map((l) => l.trim()).filter(Boolean);
  return (
    <Card className="space-y-3 p-5">
      <CardHeader
        title="已提交的交付"
        description={d.auto ? `GitHub 同步偵測到 PR，${relativeTime(d.submittedAt)}自動送審` : `提交於 ${relativeTime(d.submittedAt)}`}
        action={d.auto ? <Badge tone="sky">自動送審</Badge> : undefined}
        className="mb-0"
      />
      {/* 有同步到 PR 時顯示完整 PR；沒有連結 GitHub（手動送審）時只有成員填的連結 */}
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

/** 驗收紀錄：每次核准或要求修改都保留逐條判斷與證據 */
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

/** 一行說明目前驗收到哪裡、CI 有沒有過：審查者看「要決定幾條」，負責人看「還差幾條」 */
function StatusStrip({ task, editable, check }: { task: Task; editable: boolean; check?: AcceptanceCheck }) {
  const total = task.acceptanceCriteria.length;
  const done = task.acceptanceCriteria.filter((_, i) => task.acceptanceItems?.[i]?.checked).length;
  const left = total - done;
  const aiMismatch = check?.items.filter((i) => i.ai === 'mismatch').length ?? 0;
  const ci = task.pr?.tests;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-2xl bg-gray-50 px-4 py-3 text-sm text-gray-700">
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
      <span>
        {left === 0
          ? '所有驗收條件都已確認'
          : editable
            ? `${done} 條已確認，${left} 條需要你決定`
            : `${done} / ${total} 條已確認，還差 ${left} 條`}
      </span>
      {aiMismatch > 0 && <span className="text-red-700">AI 認為其中 {aiMismatch} 條可能不符</span>}
    </div>
  );
}

/** PR 合併就自動完成的任務沒有經過審查：提醒所有人，Leader 可以事後補上審查紀錄 */
function UnreviewedNotice({ task, me, ticks }: { task: Task; me: Member; ticks: { checked: boolean }[] }) {
  const { retroactiveReview } = useTaskActions();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState('');
  const canFix = me.role === 'Leader' && task.assigneeId !== me.id;
  return (
    <>
      <Callout tone="warning" title="這個任務沒有經過審查">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span>PR 合併後系統自動標為完成，但沒有人對照驗收條件審查過。</span>
          {canFix && (
            <Button size="sm" onClick={() => setOpen(true)}>
              補審查
            </Button>
          )}
        </div>
      </Callout>
      <Modal open={open} onClose={() => setOpen(false)} title="補審查" className="max-w-md">
        <p className="text-sm leading-relaxed text-gray-600">
          對照下面的驗收條件看過之後，簡單寫下結果。系統會把目前的勾選結果與你的說明存成驗收紀錄，任務維持完成。
        </p>
        <ul className="mt-3 space-y-1 text-sm">
          {task.acceptanceCriteria.map((ac, i) => (
            <li key={i} className="flex gap-2">
              <span className="text-gray-500">{ticks[i]?.checked ? '☑' : '☐'}</span>
              <span className="text-gray-700">{ac}</span>
            </li>
          ))}
        </ul>
        <Field label="審查說明" htmlFor="retro-note" className="mt-4">
          <Textarea id="retro-note" rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="例如：對照 PR 看過，三條都符合" />
        </Field>
        <div className="mt-5 flex justify-end gap-2">
          <Button onClick={() => setOpen(false)}>取消</Button>
          <Button
            variant="primary"
            loading={retroactiveReview.isPending}
            disabled={!note.trim()}
            onClick={() =>
              retroactiveReview.mutate(
                { id: task.id, note, items: task.acceptanceCriteria.map((_, i) => ({ reviewer: ticks[i]?.checked ? 'met' : null, note: '' })) },
                { onSuccess: () => setOpen(false) },
              )
            }
          >
            補上審查紀錄
          </Button>
        </div>
      </Modal>
    </>
  );
}

/** G5：交付與驗收分頁（成員提交、AI 檢查、Reviewer 驗收與紀錄） */
export function DeliveryTab({ task, me, memberMap }: Props) {
  const owner = task.assigneeId === me.id;
  const reviewing = task.state === 'IN_REVIEW' || task.state === 'DONE';
  const { data: check } = useAcceptanceCheck(task.id);
  const runCheck = useRunAcceptanceCheck(task.id);
  const setTick = useSetAcTick(task.id, me.id);
  const { data: criteriaChanges = [] } = useCriteriaChanges(task.id);
  const [editTarget, setEditTarget] = useState<EditTarget | null>(null);
  const editable = canReview(task, me.id);
  const { data: project } = useProject();
  const githubLinked = !!project?.gitIntegration && project.githubLinkStatus === 'linked';
  const showGithub = githubLinked && (BOARD_STATES as readonly string[]).includes(task.state);

  // 開始開發之後就可以勾選與請 AI 幫忙看（不必等到送審）；負責人與審查者都可以。有 PR 或交付內容 AI 才有東西可以看
  const working = task.state === 'IN_PROGRESS' || task.state === 'IN_REVIEW';
  const involved = (owner || editable) && working;
  const items = task.acceptanceCriteria.map((_, i) => task.acceptanceItems?.[i] ?? EMPTY_ITEM);
  // AI 檢查時記下了 PR 的 commit；PR 現在的 commit 不一樣，代表之後又有新的提交
  // 修改驗收條件：Leader 直接改（立刻生效）；負責人與審查者只能建議，由 Leader 決定；已完成或已延後的任務不能改
  const isLeader = me.role === 'Leader';
  const editStates = ['ASSIGNED', 'TODO', 'IN_PROGRESS', 'IN_REVIEW'];
  const edit: CriteriaEdit | undefined =
    editStates.includes(task.state) && (isLeader || owner || editable)
      ? {
          direct: isLeader,
          onEdit: setEditTarget,
          revised: new Set(criteriaChanges.filter((c) => c.status === 'applied' && c.newText).map((c) => c.newText)),
        }
      : undefined;
  const stale = !!task.pr?.headSha && items.some((it) => it.ai && it.aiCommit && it.aiCommit !== task.pr?.headSha);
  const review: CriteriaReview | undefined =
    working || task.state === 'DONE'
      ? {
          items,
          canTick: involved,
          onTick: (index, checked) => setTick.mutate({ index, checked }),
          canAsk: involved && (!!task.delivery || !!task.pr),
          asking: runCheck.isPending,
          onAsk: () => runCheck.mutate(),
          askError: runCheck.error,
          check,
          stale,
          memberMap,
        }
      : undefined;


  return (
    <div className="space-y-6">
      {task.state === 'DONE' && task.completionSource === 'github_merge' && <UnreviewedNotice task={task} me={me} ticks={items} />}
      {working && <StatusStrip task={task} editable={editable} check={check} />}
      {/* 上方左右兩欄：左邊是 branch 的 commit 與 PR，右邊是驗收條件，兩欄同高、內容多時在卡片內捲動；
          沒有連結 GitHub 時驗收條件占滿。視窗窄時上下排列，高度依內容 */}
      {showGithub ? (
        <div className="grid gap-6 lg:h-[22rem] lg:grid-cols-2">
          <GithubActivityCard task={task} memberMap={memberMap} className="lg:h-full" />
          <AcceptanceCriteria task={task} showDescription={false} className="lg:h-full" review={review} edit={edit} />
        </div>
      ) : (
        <AcceptanceCriteria task={task} showDescription={false} review={review} edit={edit} />
      )}
      <CriteriaHistory taskId={task.id} changes={criteriaChanges} isLeader={isLeader} memberMap={memberMap} />
      <CriteriaChangeDialog task={task} target={editTarget} direct={isLeader} onClose={() => setEditTarget(null)} />
      {task.state === 'IN_PROGRESS' && owner && <DeliveryForm task={task} githubLinked={githubLinked} />}
      {task.state === 'IN_PROGRESS' && !owner && (
        <Card>
          <EmptyState icon={GitPullRequest} title="開發中" description="負責人提交交付並送審後，這裡會顯示交付內容與 AI 驗收檢查。" />
        </Card>
      )}
      {!reviewing && task.state !== 'IN_PROGRESS' && (
        <Card>
          <EmptyState icon={GitPullRequest} title="還沒有交付內容" description="開始開發並送審後，這裡會顯示交付與驗收。" />
        </Card>
      )}
      {task.state === 'IN_PROGRESS' && task.delivery && !owner && <DeliverySummary task={task} />}
      {reviewing && <DeliverySummary task={task} />}
      {check && <CheckDetails check={check} />}
      <RecordsCard task={task} memberMap={memberMap} />
    </div>
  );
}
