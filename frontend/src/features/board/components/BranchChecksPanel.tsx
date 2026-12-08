import { ExternalLink, GitBranch, PlusCircle, RefreshCw } from 'lucide-react';
import { useState } from 'react';
import { Badge, Button, Callout, EmptyState } from '@/components/ui';
import { useBranchChecks, useCreateTaskFromBranch, useRecheckBranchCheck } from '@/hooks/useGithubSync';
import { BRANCH_CHECK_CAN_CREATE_TASK, BRANCH_CHECK_STATUS, TASK_OVERLAP_RELATION } from '@/lib/branchCheck';
import { friendlyError } from '@/lib/errors';
import { absoluteTime, relativeTime } from '@/lib/format';
import type { BranchCheck, CreateTaskFromBranchResult } from '@/types';

const taskLink =
  'rounded font-mono text-xs text-violet-700 underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20';

function BranchCheckItem({
  check,
  rechecking,
  error,
  onRecheck,
  creating,
  createError,
  created,
  onCreateTask,
  onOpenTask,
}: {
  check: BranchCheck;
  rechecking: boolean;
  error: unknown;
  onRecheck: () => void;
  creating: boolean;
  createError: unknown;
  /** 這次在畫面上剛建立的結果（含建立時發現的重疊任務）；重新整理後只剩檢查紀錄本身 */
  created?: CreateTaskFromBranchResult;
  onCreateTask: () => void;
  onOpenTask: (taskId: string) => void;
}) {
  const meta = BRANCH_CHECK_STATUS[check.status];
  const Icon = meta.icon;
  const failed = error != null && !rechecking;
  const canCreate = BRANCH_CHECK_CAN_CREATE_TASK.includes(check.status);
  const createFailed = createError != null && !creating;
  return (
    <li className="space-y-2 rounded-2xl border border-gray-100 p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <a
            href={check.branchUrl}
            target="_blank"
            rel="noreferrer"
            aria-label={`在 GitHub 查看 branch ${check.branch}`}
            className="inline-flex max-w-full items-center gap-1 font-mono text-sm text-gray-900 hover:underline"
          >
            <GitBranch className="h-3.5 w-3.5 shrink-0 text-gray-500" strokeWidth={1.75} aria-hidden />
            <span className="truncate">{check.branch}</span>
            <ExternalLink className="h-3 w-3 shrink-0 text-gray-400" strokeWidth={1.75} aria-hidden />
          </a>
          <div className="mt-0.5 text-xs text-gray-500">
            {check.authorLogin ? `@${check.authorLogin}` : '作者不明'}
            {check.prNumber != null && <> · PR #{check.prNumber}</>}
            {check.prTitle && <> · {check.prTitle}</>}
          </div>
        </div>
        <Badge tone={meta.tone} title={meta.hint}>
          <Icon className={check.status === 'pending' ? 'h-3 w-3 animate-spin' : 'h-3 w-3'} strokeWidth={2} aria-hidden />
          {meta.label}
        </Badge>
      </div>

      {check.reason && <p className="break-words text-sm leading-6 text-gray-700">{check.reason}</p>}

      {check.matchedTaskId && (
        <div className="text-sm text-gray-600">
          {check.status === 'criteria_added' ? '新增到任務：' : check.status === 'task_created' ? '新建立的任務：' : '對應任務：'}
          <button type="button" className={taskLink} onClick={() => onOpenTask(check.matchedTaskId!)}>
            {check.matchedTaskId}
          </button>
        </div>
      )}

      {check.addedCriteria.length > 0 && (
        <div>
          <div className="mb-1 text-xs font-medium text-gray-500">AI 新增的驗收條件</div>
          <ul className="list-disc space-y-0.5 pl-5 text-sm text-gray-800">
            {check.addedCriteria.map((ac) => (
              <li key={ac}>{ac}</li>
            ))}
          </ul>
        </div>
      )}

      {check.conflictTaskIds.length > 0 && (
        <div className="text-sm text-gray-600">
          可能衝突的任務：
          {check.conflictTaskIds.map((id, i) => (
            <span key={id}>
              {i > 0 && '、'}
              <button type="button" className={taskLink} onClick={() => onOpenTask(id)}>
                {id}
              </button>
            </span>
          ))}
        </div>
      )}

      {created && (
        <div className="space-y-2 rounded-xl bg-sky-50 px-3 py-2 text-sm text-sky-900" role="status">
          <div>
            已建立延伸任務{' '}
            <button type="button" className={taskLink} onClick={() => onOpenTask(created.task.id)}>
              {created.task.id}
            </button>
            「{created.task.title}」，branch 已連結到這個任務（沒有更改 branch 名稱）。
          </div>
          {created.usedFallback && (
            <div className="space-y-0.5 text-xs text-sky-800">
              <p>AI 草擬暫時無法使用（或 AI 檢查次數已達上限），標題與驗收條件改用 PR 標題或 commit 訊息，請到任務裡確認並修改。</p>
              {created.check.reason && <p>{created.check.reason}</p>}
            </div>
          )}
          {(created.suggestedPrerequisites?.length ?? 0) > 0 && (
            <div>
              <div className="mb-1 text-xs font-medium">AI 建議的前置任務已加入（只記在這個新任務上，不會修改別人的任務）</div>
              <ul className="space-y-1">
                {created.suggestedPrerequisites?.map((p) => (
                  <li key={p.taskId} className="flex flex-wrap items-center gap-2">
                    <button type="button" className={taskLink} onClick={() => onOpenTask(p.taskId)}>
                      {p.taskId}
                    </button>
                    <span className="text-xs">{p.title}</span>
                    {p.reason && <span className="text-xs text-sky-800">{p.reason}</span>}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {created.overlaps.length > 0 && (
            <div>
              <div className="mb-1 text-xs font-medium">AI 發現可能和下面的任務重疊（已通知對方，不會修改別人的任務）</div>
              <ul className="space-y-1">
                {created.overlaps.map((o) => {
                  const rel = TASK_OVERLAP_RELATION[o.relation];
                  const RelIcon = rel.icon;
                  return (
                    <li key={o.taskId} className="flex flex-wrap items-center gap-2">
                      <Badge tone={rel.tone}>
                        <RelIcon className="h-3 w-3" strokeWidth={2} aria-hidden />
                        {rel.label}
                      </Badge>
                      <button type="button" className={taskLink} onClick={() => onOpenTask(o.taskId)}>
                        {o.taskId}
                      </button>
                      <span className="text-xs">{o.reason}</span>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </div>
      )}

      {createFailed && (
        <Callout tone="danger" title="建立任務沒有成功">
          {friendlyError(createError).message}
          {friendlyError(createError).hint && <span className="block text-xs">{friendlyError(createError).hint}</span>}
        </Callout>
      )}

      {failed && (
        <Callout tone="danger" title="重新檢查沒有成功">
          {friendlyError(error).message}
          {friendlyError(error).hint && <span className="block text-xs">{friendlyError(error).hint}</span>}
        </Callout>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs tabular-nums text-gray-400">
          {check.checkedAt ? `AI 檢查於 ${absoluteTime(check.checkedAt)}（${relativeTime(check.checkedAt)}）` : '還沒有檢查過'}
        </span>
        <div className="flex flex-wrap gap-2">
          {canCreate && (
            <Button
              size="xs"
              variant="primary"
              loading={creating}
              onClick={onCreateTask}
              aria-label={`${createFailed ? '再試一次建立任務' : '建立任務'}：${check.branch}`}
            >
              <PlusCircle className="h-3.5 w-3.5" strokeWidth={1.75} />
              {createFailed ? '再試一次' : '建立任務'}
            </Button>
          )}
          <Button size="xs" loading={rechecking} onClick={onRecheck} aria-label={`${failed ? '再試一次' : '重新檢查'} ${check.branch}`}>
            <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} />
            {failed ? '再試一次' : '重新檢查'}
          </Button>
        </div>
      </div>
    </li>
  );
}

/**
 * 新 branch 檢查：同步發現沒有對應任務的 branch 時，AI 自動判斷它與任務的關係。
 * 所有成員都看得到、都能重新檢查；AI 只會修改 branch 作者自己的任務，也不會更改 branch 名稱
 */
export function BranchChecksPanel({ onOpenTask }: { onOpenTask: (taskId: string) => void }) {
  const { data: checks = [], isLoading, error, refetch } = useBranchChecks();
  const recheck = useRecheckBranchCheck();
  const rechecking = (id: string) => recheck.isPending && recheck.variables === id;
  const recheckError = (id: string) => (recheck.isError && recheck.variables === id ? recheck.error : null);
  const create = useCreateTaskFromBranch();
  const creating = (id: string) => create.isPending && create.variables === id;
  const createError = (id: string) => (create.isError && create.variables === id ? create.error : null);
  // 這次剛建立的結果（含重疊提醒）；重新整理後只剩檢查紀錄本身
  const [created, setCreated] = useState<Record<string, CreateTaskFromBranchResult>>({});

  return (
    <div className="space-y-4">
      <p className="text-sm leading-6 text-gray-600">
        GitHub 上出現沒有對應任務的 branch 時，AI 會自動檢查它是不是某個任務的工作：是自己的任務就連結 branch，不在任何任務範圍內就加上新的驗收條件，和別人的任務衝突只會提醒。找不到任何可對應的任務時，可以按「建立任務」，從這個 branch 建立延伸任務。
        <span className="block text-xs text-gray-500">AI 只會修改 branch 作者自己的任務，不會更改 branch 名稱，也不會動到其他人的任務。</span>
      </p>
      {isLoading && <p className="text-sm text-gray-500">讀取中…</p>}
      {error != null && !isLoading && (
        <Callout tone="danger" title="讀取檢查結果失敗">
          {friendlyError(error).message}
          <Button size="xs" className="mt-2" onClick={() => void refetch()}>
            再試一次
          </Button>
        </Callout>
      )}
      {!isLoading && error == null && checks.length === 0 && <EmptyState icon={GitBranch} title="沒有新的 branch" description="所有 branch 都已對應到任務。" />}
      {checks.length > 0 && (
        <ul className="space-y-3">
          {checks.map((c) => (
            <BranchCheckItem
              key={c.id}
              check={c}
              rechecking={rechecking(c.id)}
              error={recheckError(c.id)}
              onRecheck={() => recheck.mutate(c.id)}
              creating={creating(c.id)}
              createError={createError(c.id)}
              created={created[c.id]}
              onCreateTask={() => create.mutate(c.id, { onSuccess: (r) => setCreated((prev) => ({ ...prev, [c.id]: r })) })}
              onOpenTask={onOpenTask}
            />
          ))}
        </ul>
      )}
    </div>
  );
}
