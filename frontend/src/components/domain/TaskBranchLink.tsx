import { ExternalLink, GitBranch } from 'lucide-react';
import { branchGithubUrl } from '@/lib/github';

/** 任務對應的 branch，連到 GitHub 上的那個 branch（開新分頁）；沒有連結 repo 或沒有 branch 時不顯示 */
export function TaskBranchLink({ repoUrl, branch, className }: { repoUrl: string | null | undefined; branch: string | null | undefined; className?: string }) {
  const href = branchGithubUrl(repoUrl, branch);
  if (!href) return null;
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      aria-label={`在 GitHub 查看 branch ${branch}`}
      className={`inline-flex max-w-full items-center gap-1 rounded-full border border-gray-200 bg-white px-2 py-0.5 font-mono text-[11px] text-gray-600 hover:border-gray-300 hover:text-gray-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20 ${className ?? ''}`}
    >
      <GitBranch className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden />
      <span className="truncate">{branch}</span>
      <ExternalLink className="h-3 w-3 shrink-0 text-gray-400" strokeWidth={1.75} aria-hidden />
    </a>
  );
}
