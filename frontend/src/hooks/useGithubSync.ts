import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useApiMutation } from '@/hooks/useApiMutation';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import type { SyncResult } from '@/types';

/** 同步結果的提示文字：有任務狀態變動時列出，否則只說明同步了什麼 */
export function syncSummary(r: SyncResult): string {
  const moved = r.transitions.map((t) => `${t.taskId} ${t.reason}`);
  const head = moved.length
    ? `已同步 GitHub，${moved.length} 個任務狀態更新：${moved.join('；')}`
    : `已同步 GitHub（${r.branches} 個任務 branch、${r.pullRequests} 個 PR，新增 ${r.commits} 個 commit）`;
  const recheck = r.newCommitTasks?.length ? `。${r.newCommitTasks.join('、')} 有新 commit，已請 AI 檢查過的會在背景更新判斷` : '';
  return r.warnings.length ? `${head}${recheck}。注意：${r.warnings.join('；')}` : head + recheck;
}

/** 手動同步 GitHub 的 branch、commit、PR；之後接 webhook 時仍保留作為補救手段 */
export function useGithubSync() {
  const qc = useQueryClient();
  return useApiMutation({
    mutationFn: api.github.sync,
    // 任務狀態、交付內容、通知、燃盡圖與最後同步時間都可能改變
    invalidate: [['tasks'], ['notifications'], ['sprints'], queryKeys.project],
    onSuccess: (r) => {
      toast(syncSummary(r));
      // 有新 commit 的任務，後端會在背景重新判定「已經請 AI 檢查過」的驗收條件（約 10–30 秒），稍後再重新讀取一次
      if (r.newCommitTasks?.length) {
        setTimeout(() => void qc.invalidateQueries({ queryKey: ['tasks'] }), 30_000);
      }
    },
  });
}

export const useTaskCommits = (taskId: string, enabled = true) =>
  useQuery({ queryKey: queryKeys.taskCommits(taskId), queryFn: () => api.github.taskCommits(taskId), enabled });
