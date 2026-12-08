import { ExternalLink, GitCommitHorizontal } from 'lucide-react';
import { Avatar, Card, CardHeader, Skeleton } from '@/components/ui';
import { useTaskCommits } from '@/hooks/useGithubSync';
import { cn } from '@/lib/cn';
import { relativeTime } from '@/lib/format';
import type { BranchCommit, Member, Task } from '@/types';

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
 * 驗收：「Commits」——任務 branch 上的 commit（push 後由 GitHub webhook 自動更新）。PR 另外顯示在「Pull Request」。
 * 放在固定高度的容器時傳入 h-full：commit 列表在卡片內捲動。
 */
export function GithubActivityCard({ task, memberMap, className }: { task: Task; memberMap: Map<string, Member>; className?: string }) {
  const { data, isLoading } = useTaskCommits(task.id);
  const byLogin = new Map([...memberMap.values()].filter((m) => m.githubLogin).map((m) => [m.githubLogin!.toLowerCase(), m]));
  const commits = data?.commits ?? [];
  const synced = data?.syncedAt ? `上次同步 ${relativeTime(data.syncedAt)}` : '尚未同步';

  return (
    <Card className={cn('flex min-h-0 flex-col gap-4 p-5', className)}>
      <CardHeader title="Commits" description={`${commits.length} 個 commit · ${synced}`} className="mb-0 shrink-0" />
      <div className="-mt-2 shrink-0 truncate font-mono text-xs text-gray-500" title={data?.branch || task.branch}>
        {data?.branch || task.branch}
      </div>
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
          {data?.syncedAt
            ? '這個 branch 還沒有 commit。任務狀態會跟著 GitHub：有 commit 就進入 In Progress。'
            : '還沒有收到 GitHub 的同步，push 到任務 branch 後會自動出現。'}
        </p>
      )}
    </Card>
  );
}
