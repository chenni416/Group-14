import { useQuery } from '@tanstack/react-query';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';

/**
 * 任務 branch 上的 commit。GitHub 的 commit 與 PR 由 webhook 自動同步（backend/app/services/github_webhook.py），
 * 畫面上沒有手動同步按鈕；POST /github/sync 仍保留在 API，作為漏掉事件時的補救。
 */
export const useTaskCommits = (taskId: string, enabled = true) =>
  useQuery({ queryKey: queryKeys.taskCommits(taskId), queryFn: () => api.github.taskCommits(taskId), enabled });
