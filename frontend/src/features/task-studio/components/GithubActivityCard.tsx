import { ExternalLink, GitCommitHorizontal, GitPullRequest } from 'lucide-react';
import { Avatar, Badge, Card, CardHeader, Skeleton } from '@/components/ui';
import { useTaskCommits } from '@/hooks/useGithubSync';
import { cn } from '@/lib/cn';
import { TEST_STATUS } from '@/lib/collab';
import type { Tone } from '@/lib/constants';
import { relativeTime } from '@/lib/format';
import type { BranchCommit, Member, PullRequest, Task } from '@/types';

const PR_STATUS: Record<PullRequest['status'], { label: string; tone: Tone }> = {
  open: { label: '開啟中', tone: 'sky' },
  merged: { label: '已合併', tone: 'violet' },
  closed: { label: '已關閉', tone: 'neutral' },
};

const REVIEW_STATE: Record<NonNullable<PullRequest['reviewState']>, { label: string; tone: Tone } | null> = {
  none: null,
  commented: { label: '有審查留言', tone: 'neutral' },
  approved: { label: 'GitHub 已核准', tone: 'sky' },
  changes_requested: { label: 'GitHub 要求修改', tone: 'orange' },
};

function PullRequestRow({ pr }: { pr: PullRequest }) {
  const review = pr.reviewState ? REVIEW_STATE[pr.reviewState] : null;
  const tests = TEST_STATUS[pr.tests ?? 'none'];
  return (
    <div className="space-y-2 rounded-xl border border-gray-100 p-3">
      <div className="flex items-start gap-2">
        <GitPullRequest className="mt-0.5 h-4 w-4 shrink-0 text-gray-400" strokeWidth={1.75} />
        <div className="min-w-0 flex-1">
          {pr.url ? (
            <a href={pr.url} target="_blank" rel="noreferrer" className="text-sm font-medium text-gray-900 hover:underline">
              {pr.title || `PR #${pr.number}`} <span className="font-normal text-gray-500">#{pr.number}</span>
            </a>
          ) : (
            <span className="text-sm font-medium text-gray-900">PR #{pr.number}</span>
          )}
          {pr.headBranch && <div className="truncate font-mono text-xs text-gray-500">{pr.headBranch}</div>}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <Badge tone={PR_STATUS[pr.status].tone} dot>
          {pr.draft && pr.status === 'open' ? '草稿' : PR_STATUS[pr.status].label}
        </Badge>
        <Badge tone={tests.tone}>{tests.label}</Badge>
        {review && <Badge tone={review.tone}>{review.label}</Badge>}
        {(pr.additions ?? 0) + (pr.deletions ?? 0) > 0 && (
          <span className="tabular-nums text-gray-500">
            <span className="text-emerald-700">+{pr.additions ?? 0}</span> <span className="text-red-700">−{pr.deletions ?? 0}</span>
            {pr.changedFiles?.length ? ` · ${pr.changedFiles.length} 個檔案` : ''}
          </span>
        )}
      </div>
    </div>
  );
}

function CommitRow({ commit, author }: { commit: BranchCommit; author: Member | undefined }) {
  return (
    <li className="flex items-start gap-3 py-2">
      {author ? <Avatar member={author} size="xs" /> : <GitCommitHorizontal className="mt-0.5 h-4 w-4 shrink-0 text-gray-400" strokeWidth={1.75} />}
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm text-gray-800" title={commit.message}>
          {commit.message}
        </div>
        <div className="text-xs text-gray-500">
          {author?.name ?? commit.authorLogin ?? commit.authorName} · {relativeTime(commit.committedAt)}
        </div>
      </div>
      <a
        href={commit.url}
        target="_blank"
        rel="noreferrer"
        className="inline-flex shrink-0 items-center gap-1 font-mono text-xs text-gray-500 hover:text-gray-900"
        aria-label={`在 GitHub 查看 commit ${commit.sha.slice(0, 7)}`}
      >
        {commit.sha.slice(0, 7)}
        <ExternalLink className="h-3 w-3" strokeWidth={1.75} />
      </a>
    </li>
  );
}

/**
 * 交付與驗收：GitHub 同步到的 PR 與任務 branch 上的 commit（由看板的「同步 GitHub」更新）。
 * 放在固定高度的容器時傳入 h-full：PR 固定在上方，commit 列表在卡片內捲動。
 */
export function GithubActivityCard({ task, memberMap, className }: { task: Task; memberMap: Map<string, Member>; className?: string }) {
  const { data, isLoading } = useTaskCommits(task.id);
  const byLogin = new Map([...memberMap.values()].filter((m) => m.githubLogin).map((m) => [m.githubLogin!.toLowerCase(), m]));
  const commits = data?.commits ?? [];
  const synced = data?.syncedAt ? `上次同步 ${relativeTime(data.syncedAt)}` : '尚未同步';

  return (
    <Card className={cn('flex min-h-0 flex-col gap-4 p-5', className)}>
      <CardHeader title="GitHub" description={`${commits.length} 個 commit · ${synced}`} className="mb-0 shrink-0" />
      <div className="-mt-2 shrink-0 truncate font-mono text-xs text-gray-500" title={data?.branch || task.branch}>
        {data?.branch || task.branch}
      </div>
      {task.pr && (
        <div className="shrink-0">
          <PullRequestRow pr={task.pr} />
        </div>
      )}
      {isLoading ? (
        <Skeleton className="h-16" />
      ) : commits.length ? (
        <ul className="min-h-0 flex-1 divide-y divide-gray-100 overflow-y-auto">
          {commits.map((c) => (
            <CommitRow key={`${c.branch}-${c.sha}`} commit={c} author={c.authorLogin ? byLogin.get(c.authorLogin.toLowerCase()) : undefined} />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-gray-500">
          {data?.syncedAt ? '這個 branch 還沒有 commit。' : '還沒有同步過 GitHub，到看板按「同步 GitHub」讀取 commit 與 PR。'}
        </p>
      )}
    </Card>
  );
}
