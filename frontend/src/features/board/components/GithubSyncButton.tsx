import { RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui';
import { cn } from '@/lib/cn';
import { useGithubSync } from '@/hooks/useGithubSync';
import { relativeTime } from '@/lib/format';
import type { Project } from '@/types';

/**
 * 手動同步 GitHub：讀取任務 branch 的 commit 與 PR，並自動推進任務狀態
 * （有 commit → 進行中、有 PR → 送審、PR 合併 → 完成）。專案連結 repo 後所有成員都看得到。
 */
export function GithubSyncButton({ project }: { project: Project | undefined }) {
  const sync = useGithubSync();
  if (!project?.gitIntegration || project.githubLinkStatus !== 'linked') return null;
  const last = project.githubLastSyncedAt ? `上次同步：${relativeTime(project.githubLastSyncedAt)}` : '尚未同步過';
  return (
    <span className="inline-flex items-center gap-2">
      <Button size="sm" loading={sync.isPending} onClick={() => sync.mutate()} title={`同步 ${project.repo} 的 commit 與 PR（${last}）`}>
        <RefreshCw className={cn('h-3.5 w-3.5', sync.isPending && 'animate-spin')} strokeWidth={1.75} />
        {sync.isPending ? '同步中…' : '同步 GitHub'}
      </Button>
      {/* 同步要逐一讀取 PR 與 commit，可能要 30 秒以上：說明還在跑，避免以為當機而重複按 */}
      <span className="text-xs text-gray-500" aria-live="polite">
        {sync.isPending ? '正在讀取 GitHub，可能需要 30 秒到 1 分鐘，請不要重複按' : last}
      </span>
    </span>
  );
}
