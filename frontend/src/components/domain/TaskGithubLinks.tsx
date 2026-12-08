import { ExternalLink, MessageSquare } from 'lucide-react';
import { cn } from '@/lib/cn';
import { taskGithubLinks } from '@/lib/github';

/**
 * 這項任務在 GitHub 的 Issues 與 Discussions（開新分頁，只瀏覽）。
 * 專案還沒連結 GitHub repo 時不顯示
 */
export function TaskGithubLinks({ repoUrl, taskId, className }: { repoUrl: string | null | undefined; taskId: string; className?: string }) {
  const links = taskGithubLinks(repoUrl, taskId);
  if (!links) return null;
  const item =
    'inline-flex h-5 items-center gap-1 rounded-full border border-gray-200 bg-white px-1.5 text-[11px] text-gray-600 hover:border-gray-300 hover:text-gray-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20';
  return (
    <span className={cn('flex flex-wrap items-center gap-1', className)}>
      <a href={links.issues} target="_blank" rel="noreferrer" aria-label={`在 GitHub 查看 ${taskId} 的 Issues`} className={item}>
        <ExternalLink className="h-3 w-3" strokeWidth={1.75} aria-hidden />
        Issues
      </a>
      <a href={links.discussions} target="_blank" rel="noreferrer" aria-label={`在 GitHub 查看 ${taskId} 的 Discussions`} className={item}>
        <MessageSquare className="h-3 w-3" strokeWidth={1.75} aria-hidden />
        Discussions
      </a>
    </span>
  );
}
