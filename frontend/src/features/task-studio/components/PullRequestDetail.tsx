import { GitPullRequest } from 'lucide-react';
import { Badge } from '@/components/ui';
import { cn } from '@/lib/cn';
import { TEST_STATUS } from '@/lib/collab';
import type { Tone } from '@/lib/constants';
import type { PullRequest } from '@/types';
import { MarkdownBody } from './MarkdownBody';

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

/** PR 說明去掉範本裡的 <!-- 註解 --> 與多餘空行（.github/pull_request_template.md 有很多填寫提示） */
function cleanBody(body: string): string {
  return body
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/[ \t]+$/gm, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

/**
 * 已提交的交付：GitHub 同步到的 PR（標題、狀態、CI、審查、增刪行數、說明與變更檔案）。
 * compact 只顯示標題、分支與狀態列（Task 總覽的任務卡用），不含說明與檔案清單。
 */
export function PullRequestDetail({ pr, compact = false }: { pr: PullRequest; compact?: boolean }) {
  const review = pr.reviewState ? REVIEW_STATE[pr.reviewState] : null;
  const tests = TEST_STATUS[pr.tests ?? 'none'];
  const body = cleanBody(pr.summary ?? '');
  const files = pr.changedFiles ?? [];
  const title = pr.title || `PR #${pr.number}`;

  return (
    <div className={cn('space-y-3 rounded-2xl border p-4', compact ? 'border-gray-300 transition-colors hover:border-gray-400' : 'border-gray-100')}>
      <div className="flex items-start gap-2">
        <GitPullRequest className="mt-0.5 h-4 w-4 shrink-0 text-gray-400" strokeWidth={1.75} />
        <div className="min-w-0 flex-1">
          <div className="text-sm font-medium text-gray-900">
            {pr.url ? (
              <a href={pr.url} target="_blank" rel="noreferrer" className="hover:underline" onClick={(e) => e.stopPropagation()}>
                {title}
              </a>
            ) : (
              title
            )}{' '}
            <span className="font-normal text-gray-500">#{pr.number}</span>
          </div>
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
            {files.length ? ` · ${files.length} 個檔案` : ''}
          </span>
        )}
      </div>

      {!compact && (
        <div>
          <div className="mb-1 text-xs font-medium text-gray-500">PR 說明</div>
          {body ? (
            <div className="max-h-96 overflow-y-auto rounded-xl border border-gray-100 p-4">
              <MarkdownBody source={body} />
            </div>
          ) : (
            <p className="text-sm text-gray-500">PR 沒有填寫說明。</p>
          )}
        </div>
      )}

      {!compact && files.length > 0 && (
        <details className="group">
          <summary className="cursor-pointer select-none text-xs font-medium text-gray-500 hover:text-gray-800">變更的檔案（{files.length}）</summary>
          <ul className="mt-2 max-h-48 space-y-0.5 overflow-y-auto font-mono text-xs text-gray-700">
            {files.map((f) => (
              <li key={f} className="truncate" title={f}>
                {f}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
