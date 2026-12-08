import { ExternalLink, MessageCircle, MessageSquare, OctagonAlert, Plus } from 'lucide-react';
import { Card, CardHeader, EmptyState } from '@/components/ui';
import { taskGithubLinks } from '@/lib/github';
import type { Task } from '@/types';

/** GitHub 上已經找到的 Issue 或 Discussion（之後系統可以讀取 GitHub 時再傳入；目前沒有傳入，只提供連結） */
export interface GithubThread {
  title: string;
  url: string;
  state?: string;
}

const button =
  'inline-flex items-center gap-1.5 rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-900 hover:border-gray-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20';

/** 一格：標題、說明、「查看」與「新增」兩個動作；有 items 時列出可以點開的項目 */
function Cell({
  title,
  taskId,
  viewHref,
  viewByBranchHref,
  branch,
  newHref,
  blockerHref,
  items,
  note,
  icon: Icon,
}: {
  title: string;
  taskId: string;
  viewHref: string;
  /** 用任務的 branch 名稱搜尋（任務沒有 branch 時沒有） */
  viewByBranchHref?: string | null;
  branch?: string;
  newHref: string;
  /** 只有 Issue 有：回報阻礙（自動加 blocked 標籤） */
  blockerHref?: string;
  items?: GithubThread[];
  note: string;
  icon: typeof MessageSquare;
}) {
  return (
    <Card className="flex flex-col gap-4 p-5" aria-label={title}>
      <CardHeader title={title} description={`在 GitHub 的 ${title}，標題或內容寫上任務編號 ${taskId}${branch ? ` 或 branch ${branch}` : ''}`} className="mb-0" />
      <div className="flex flex-wrap gap-2">
        <a href={viewHref} target="_blank" rel="noreferrer" aria-label={`在 GitHub 查看 ${taskId} 的 ${title}`} className={button}>
          <ExternalLink className="h-4 w-4" strokeWidth={1.75} aria-hidden />
          查看
        </a>
        {viewByBranchHref && (
          <a
            href={viewByBranchHref}
            target="_blank"
            rel="noreferrer"
            aria-label={`在 GitHub 用 branch ${branch ?? ''} 搜尋 ${title}`}
            className={button}
          >
            <ExternalLink className="h-4 w-4" strokeWidth={1.75} aria-hidden />
            用 branch 搜尋
          </a>
        )}
        <a href={newHref} target="_blank" rel="noreferrer" aria-label={`在 GitHub 新增 ${title}`} className={button}>
          <Plus className="h-4 w-4" strokeWidth={1.75} aria-hidden />
          新增
        </a>
        {blockerHref && (
          <a href={blockerHref} target="_blank" rel="noreferrer" aria-label={`在 GitHub 回報 ${taskId} 的阻礙（自動加上 blocked 標籤）`} className={button}>
            <OctagonAlert className="h-4 w-4 text-red-600" strokeWidth={1.75} aria-hidden />
            回報阻礙
          </a>
        )}
      </div>
      {items && items.length > 0 ? (
        <ul className="divide-y divide-gray-100 text-sm">
          {items.map((it) => (
            <li key={it.url} className="flex items-center gap-2 py-2">
              <Icon className="h-4 w-4 shrink-0 text-gray-400" strokeWidth={1.75} aria-hidden />
              <a href={it.url} target="_blank" rel="noreferrer" className="min-w-0 flex-1 truncate text-gray-800 hover:underline">
                {it.title}
              </a>
              {it.state && <span className="text-xs text-gray-500">{it.state}</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-xs text-gray-500">{note}</p>
      )}
    </Card>
  );
}

/**
 * 任務詳情的「Issue」與「Discussion」兩個分頁，各自一格（用 kind 區分）。
 * 問題與討論都在 GitHub 上進行，系統目前不會讀取 GitHub 上有沒有、有幾個（GitHub App 還沒有讀取權限），
 * 所以兩格都只提供「查看」（搜尋這個任務編號）與「新增」（開啟新增頁並預填任務編號）。
 * 之後讀得到資料時，傳入 issues / discussions 就會列在格子裡
 */
export function GithubIssuesPanel({
  kind,
  task,
  repoUrl,
  issues,
  discussions,
}: {
  /** 這個分頁是 Issue 還是 Discussion */
  kind: 'issue' | 'discussion';
  task: Task;
  repoUrl: string | null | undefined;
  issues?: GithubThread[];
  discussions?: GithubThread[];
}) {
  const links = taskGithubLinks(repoUrl, task.id, task.branch);
  if (!links) {
    return (
      <Card>
        <EmptyState icon={MessageSquare} title="還沒有連結 GitHub repo" description={`Leader 在團隊設定連結 repo 之後，這裡會出現這項任務的 ${kind === 'issue' ? 'Issue' : 'Discussion'}。`} />
      </Card>
    );
  }
  return kind === 'issue' ? (
    <Cell
      title="Issue"
      taskId={task.id}
      viewHref={links.issues}
      viewByBranchHref={links.issuesByBranch}
      branch={task.branch}
      newHref={links.newIssue}
      blockerHref={links.newBlocker}
      items={issues}
      icon={MessageCircle}
      note="目前不會顯示 GitHub 上有幾個 Issue：按「查看」會在 GitHub 搜尋這個任務編號；一般問題按「新增」；被卡住時按「回報阻礙」，會自動加上 blocked 標籤。"
    />
  ) : (
    <Cell
      title="Discussion"
      taskId={task.id}
      viewHref={links.discussions}
      viewByBranchHref={links.discussionsByBranch}
      branch={task.branch}
      newHref={links.newDiscussion}
      items={discussions}
      icon={MessageSquare}
      note="目前不會顯示 GitHub 上有幾個 Discussion：按「查看」會在 GitHub 搜尋這個任務編號；想討論時，按「新增」開一個（repo 需要啟用 Discussions）。"
    />
  );
}
