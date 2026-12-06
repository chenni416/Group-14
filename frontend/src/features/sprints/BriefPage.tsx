import { ClipboardList, GitPullRequest, Pencil } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { Avatar, Badge, Button, Callout, Card, CardHeader, EmptyState, Input, PageHeader, PageSkeleton, StatusBadge, Textarea } from '@/components/ui';
import { useCurrentUser, useMemberMap, useSprintContext, useSprints } from '@/hooks/queries';
import { useTaskActions } from '@/hooks/useTaskActions';
import { useTaskDrawer } from '@/hooks/useTaskDrawer';
import { NEGOTIATE_TARGETS } from '@/lib/constants';
import { mention, relativeTime } from '@/lib/format';
import { isLead } from '@/lib/permissions';
import { useOnboardingMutations } from '@/features/onboarding/hooks/useOnboarding';
import { PullRequestDetail } from '@/features/task-studio/components/PullRequestDetail';
import type { Member, Task } from '@/types';

const HIDDEN = ['AI_DRAFT', 'DRAFT', 'DEFERRED'];

/** center：內容在同一列的高度內上下置中（交付成果的 PR 卡片與驗收條件互相對齊） */
function Field({ label, center = false, children }: { label: string; center?: boolean; children: React.ReactNode }) {
  return (
    <div className={center ? 'flex flex-col' : undefined}>
      <div className="mb-1 text-xs font-medium text-gray-500">{label}</div>
      <div className={center ? 'flex flex-1 flex-col justify-center text-sm text-gray-800' : 'text-sm text-gray-800'}>{children}</div>
    </div>
  );
}

/** 審查者：依審查方式顯示指定審查者、Leader，或開放認領中的認領人 */
function Reviewers({ task, memberMap }: { task: Task; memberMap: Map<string, Member> }) {
  const { policy } = task;
  const ids =
    policy.mode === 'target'
      ? policy.targets
      : policy.mode === 'leader'
        ? [task.reviewerId ?? [...memberMap.values()].find((m) => m.role === 'Leader')?.id].filter((id): id is string => !!id)
        : task.reviewerId
          ? [task.reviewerId]
          : [];
  if (!ids.length) return <span className="text-gray-500">{policy.mode === 'pool' ? '開放認領（尚未有人認領）' : '尚未指定'}</span>;
  return (
    <div className="space-y-1">
      {ids.map((id) => (
        <div key={id} className="flex items-center gap-2">
          <Avatar member={memberMap.get(id)} size="xs" />
          {memberMap.get(id)?.name ?? '成員'}
          {policy.mode === 'target' && task.approvals.includes(id) && <Badge tone="sky">已核准</Badge>}
        </div>
      ))}
      {policy.mode === 'target' && ids.length > 1 && <div className="text-xs text-gray-500">{policy.rule === 'all' ? '需全員核准' : '需 1 人核准'}</div>}
    </div>
  );
}

/** 交付成果：和詳情「已提交的交付」同樣的 PR 卡片（標題、分支、狀態、增刪行數）；沒有同步 GitHub 時顯示成員填的連結 */
function DeliveredPr({ task }: { task: Task }) {
  const { pr, delivery } = task;
  if (pr) return <PullRequestDetail pr={pr} compact />;
  if (!delivery?.prUrl) return <span className="text-gray-500">尚未提交</span>;
  const isUrl = /^https?:\/\//.test(delivery.prUrl);
  return (
    <div className="flex items-start gap-2 rounded-2xl border border-gray-300 p-4 transition-colors hover:border-gray-400">
      <GitPullRequest className="mt-0.5 h-4 w-4 shrink-0 text-gray-400" strokeWidth={1.75} />
      {isUrl ? (
        <a href={delivery.prUrl} target="_blank" rel="noreferrer" className="min-w-0 break-all font-mono text-xs text-gray-700 hover:underline" onClick={(e) => e.stopPropagation()}>
          {delivery.prUrl}
        </a>
      ) : (
        <span className="min-w-0 break-all font-mono text-xs text-gray-700">{delivery.prUrl}</span>
      )}
    </div>
  );
}

function BriefTask({ task, memberMap }: { task: Task; memberMap: Map<string, Member> }) {
  const drawer = useTaskDrawer();
  const assignee = memberMap.get(task.assigneeId);

  return (
    <Card className="cursor-pointer space-y-4 p-5 transition-colors hover:border-gray-300" onClick={() => drawer.open(task.id, 'spec')}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs text-gray-500">{task.id}</span>
        <StatusBadge state={task.state} />
        <span className="ml-auto text-xs tabular-nums text-gray-500">{task.storyPoints} SP</span>
      </div>
      <h3 className="text-base font-semibold tracking-tight text-gray-900">{task.title}</h3>

      <div className="grid gap-4 md:grid-cols-2">
        <Field label="任務目標">{task.description}</Field>
        <Field label="範圍">{task.scope}</Field>
        <Field label="負責人與責任">
          <div className="mb-1 flex items-center gap-2">
            <Avatar member={assignee} size="xs" />
            {assignee?.name ?? '尚未指派'}
          </div>
          {task.responsibility}
        </Field>
        <Field label="審查者">
          <Reviewers task={task} memberMap={memberMap} />
        </Field>
        <Field label="交付成果" center>
          {/* 點 PR 卡片直接開到「交付與驗收」的已提交交付，而不是規格 */}
          <div
            onClick={(e) => {
              e.stopPropagation();
              drawer.open(task.id, 'delivery', 'pr');
            }}
          >
            <DeliveredPr task={task} />
          </div>
        </Field>
        <Field label="驗收條件" center>
          <ol className="list-decimal space-y-0.5 pl-5">
            {task.acceptanceCriteria.map((ac) => (
              <li key={ac}>{ac}</li>
            ))}
          </ol>
        </Field>
      </div>

      {task.negotiation && (
        <div className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-800">
          {mention(memberMap.get(task.negotiation.byId)?.name)} 針對「
          {NEGOTIATE_TARGETS[task.negotiation.target ?? 'other']}」提出協商：
          {task.negotiation.reason}
        </div>
      )}
    </Card>
  );
}

function DeferredRow({ task, me, memberMap }: { task: Task; me: Member; memberMap: Map<string, Member> }) {
  const { confirmPlan } = useTaskActions();
  const [note, setNote] = useState('');
  const reply = task.planConfirms.at(-1);
  const mine = task.assigneeId === me.id;
  return (
    <li className="rounded-2xl border border-gray-100 bg-white p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs text-gray-500">{task.id}</span>
        <span className="font-medium text-gray-900">{task.title}</span>
        <span className="ml-auto text-xs text-gray-500">負責人 {mention(memberMap.get(task.assigneeId)?.name)}</span>
      </div>
      {reply ? (
        <p className="mt-2 flex flex-wrap items-center gap-2 text-xs text-gray-600">
          <Badge tone={reply.status === 'agree' ? 'sky' : 'red'}>{reply.status === 'agree' ? '同意延後' : '提出異議'}</Badge>
          {reply.note} · {relativeTime(reply.at)}
        </p>
      ) : mine ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="異議原因（提出異議時必填）" aria-label="異議原因" className="h-8 min-w-[200px] flex-1 rounded-full text-xs" />
          <Button size="sm" variant="primary" loading={confirmPlan.isPending} onClick={() => confirmPlan.mutate({ id: task.id, status: 'agree', note: '' })}>
            同意
          </Button>
          <Button size="sm" loading={confirmPlan.isPending} onClick={() => confirmPlan.mutate({ id: task.id, status: 'object', note }, { onSuccess: () => setNote('') })}>
            提出異議
          </Button>
        </div>
      ) : (
        <p className="mt-2 text-xs text-gray-500">等待負責人回覆</p>
      )}
    </li>
  );
}

/** G1：Sprint 規劃會議結束後，一頁看到 Project Goal、Sprint Goal、每項任務的目標範圍責任交付與確認狀態 */
export function BriefPage() {
  const navigate = useNavigate();
  const { id } = useParams();
  const sprintId = Number(id);
  const ctx = useSprintContext();
  const { data: me } = useCurrentUser();
  const { data: sprints } = useSprints();
  const memberMap = useMemberMap();
  const { updateProject } = useOnboardingMutations();
  const [editing, setEditing] = useState(false);
  const goal = ctx.project?.goal ?? '';
  const [draft, setDraft] = useState(goal);
  useEffect(() => setDraft(goal), [goal]);

  const sprint = sprints?.find((s) => s.id === sprintId);
  const tasks = useMemo(() => ctx.allTasks.filter((t) => t.sprintId === sprintId), [ctx.allTasks, sprintId]);

  if (!me || !sprints || ctx.isLoading) return <PageSkeleton />;
  if (!sprint)
    return (
      <>
        <PageHeader eyebrow="Task 總覽" title="找不到這個 Sprint" />
        <Card>
          <EmptyState icon={ClipboardList} title="沒有這個 Sprint" />
          <div className="flex justify-center">
            <Button onClick={() => navigate('/sprints')}>回到 Sprint 列表</Button>
          </div>
        </Card>
      </>
    );

  const visible = tasks.filter((t) => !HIDDEN.includes(t.state));
  const deferred = tasks.filter((t) => t.state === 'DEFERRED');
  const lead = isLead(me);

  return (
    <>
      <PageHeader
        eyebrow={`${sprint.name} · ${sprint.start} – ${sprint.end}`}
        title="Task 總覽"
        actions={
          <>
            <Button size="sm" onClick={() => navigate('/board')}>
              前往 Active Board
            </Button>
            <Button size="sm" onClick={() => navigate('/sprints')}>
              Sprint 列表
            </Button>
          </>
        }
      />

      <div className="mb-6 grid gap-4 lg:grid-cols-2">
        <Card className="p-5">
          <CardHeader
            title="Project Goal"
            description="專案整體目標"
            className="mb-3"
            action={
              lead &&
              !editing && (
                <Button size="xs" onClick={() => setEditing(true)}>
                  <Pencil className="h-3.5 w-3.5" strokeWidth={1.75} />
                  編輯
                </Button>
              )
            }
          />
          {editing ? (
            <div className="space-y-2">
              <Textarea rows={3} value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Project Goal" />
              <div className="flex justify-end gap-2">
                <Button size="sm" onClick={() => setEditing(false)}>
                  取消
                </Button>
                <Button
                  size="sm"
                  variant="primary"
                  disabled={!draft.trim()}
                  loading={updateProject.isPending}
                  onClick={() => updateProject.mutate({ goal: draft.trim() }, { onSuccess: () => setEditing(false) })}
                >
                  儲存
                </Button>
              </div>
            </div>
          ) : (
            <p className="text-sm leading-relaxed text-gray-800">{goal || '尚未設定'}</p>
          )}
        </Card>
        <Card className="p-5">
          <CardHeader title="Sprint Goal" description={`${sprint.name} 預期完成的目標`} className="mb-3" />
          <p className="text-sm leading-relaxed text-gray-800">{sprint.goal || '尚未設定'}</p>
        </Card>
      </div>

      {visible.length === 0 ? (
        <Card>
          <EmptyState
            icon={ClipboardList}
            title="還沒有核准的任務"
            description={sprint.status === 'planning' ? 'Leader 在 Sprint 規劃核准並發送指派邀請後，任務會顯示在這裡。' : '這個 Sprint 沒有任務。'}
          />
        </Card>
      ) : (
        <div className="space-y-4">
          {visible.map((t) => (
            <BriefTask key={t.id} task={t} memberMap={memberMap} />
          ))}
        </div>
      )}

      {deferred.length > 0 && (
        <section className="mt-8" aria-label="已延後的任務">
          <h2 className="mb-1 text-lg font-semibold tracking-tight text-gray-900">已延後（{deferred.length}）</h2>
          <Callout className="mb-3">延後的任務會記錄到延續事項，下次建立 Sprint 時自動帶入。負責人可以同意或提出異議。</Callout>
          <ul className="space-y-2">
            {deferred.map((t) => (
              <DeferredRow key={t.id} task={t} me={me} memberMap={memberMap} />
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
