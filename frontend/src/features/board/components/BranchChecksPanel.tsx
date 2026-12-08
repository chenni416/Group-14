import { ExternalLink, GitBranch, RefreshCw } from 'lucide-react';
import { Badge, Button, Callout, EmptyState } from '@/components/ui';
import { useBranchChecks, useRecheckBranchCheck } from '@/hooks/useGithubSync';
import { BRANCH_CHECK_STATUS } from '@/lib/branchCheck';
import { friendlyError } from '@/lib/errors';
import { absoluteTime, relativeTime } from '@/lib/format';
import type { BranchCheck } from '@/types';

const taskLink =
  'rounded font-mono text-xs text-violet-700 underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20';

function BranchCheckItem({
  check,
  rechecking,
  error,
  onRecheck,
  onOpenTask,
}: {
  check: BranchCheck;
  rechecking: boolean;
  error: unknown;
  onRecheck: () => void;
  onOpenTask: (taskId: string) => void;
}) {
  const meta = BRANCH_CHECK_STATUS[check.status];
  const Icon = meta.icon;
  const failed = error != null && !rechecking;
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
          {check.status === 'criteria_added' ? '新增到任務：' : '對應任務：'}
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
        <Button size="xs" loading={rechecking} onClick={onRecheck} aria-label={`${failed ? '再試一次' : '重新檢查'} ${check.branch}`}>
          <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} />
          {failed ? '再試一次' : '重新檢查'}
        </Button>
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

  return (
    <div className="space-y-4">
      <p className="text-sm leading-6 text-gray-600">
        GitHub 上出現沒有對應任務的 branch 時，AI 會自動檢查它是不是某個任務的工作：是自己的任務就連結 branch，不在任何任務範圍內就加上新的驗收條件，和別人的任務衝突只會提醒。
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
              onOpenTask={onOpenTask}
            />
          ))}
        </ul>
      )}
    </div>
  );
}
