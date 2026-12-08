import { ExternalLink, MessageSquare } from 'lucide-react';
import { Card, CardHeader, EmptyState } from '@/components/ui';
import { taskGithubLinks } from '@/lib/github';
import type { Task } from '@/types';

/**
 * 問題與討論都在 GitHub 上進行：這裡只提供這項任務的 Issues 與 Discussions 連結（開新分頁，只瀏覽），
 * 系統不再另外收集問題與留言
 */
export function GithubIssuesPanel({ task, repoUrl }: { task: Task; repoUrl: string | null | undefined }) {
  const links = taskGithubLinks(repoUrl, task.id);
  if (!links) {
    return (
      <Card>
        <EmptyState icon={MessageSquare} title="還沒有連結 GitHub repo" description="Leader 在團隊設定連結 repo 之後，這裡會出現這項任務的 Issues 與 Discussions 連結。" />
      </Card>
    );
  }
  const link = 'inline-flex items-center gap-2 rounded-2xl border border-gray-200 bg-white px-4 py-3 text-sm font-medium text-gray-900 hover:border-gray-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20';
  return (
    <Card className="space-y-4 p-5">
      <CardHeader title="Issues 與 Discussions" description={`在 GitHub 搜尋「${task.id}」：遇到阻礙、問題或想討論時，請直接在 GitHub 開 Issue 或 Discussion，標題或內容寫上任務編號。`} className="mb-0" />
      <div className="flex flex-wrap gap-3">
        <a href={links.issues} target="_blank" rel="noreferrer" className={link}>
          <ExternalLink className="h-4 w-4" strokeWidth={1.75} aria-hidden />
          在 GitHub 查看 Issues
        </a>
        <a href={links.discussions} target="_blank" rel="noreferrer" className={link}>
          <ExternalLink className="h-4 w-4" strokeWidth={1.75} aria-hidden />
          在 GitHub 查看 Discussions
        </a>
      </div>
    </Card>
  );
}
