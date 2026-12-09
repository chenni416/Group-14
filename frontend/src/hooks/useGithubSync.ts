import { useQuery } from '@tanstack/react-query';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import { useApiMutation } from './useApiMutation';

/**
 * 任務 branch 上的 commit。GitHub 的 commit 與 PR 由 webhook 自動同步（backend/app/services/github_webhook.py），
 * 畫面上沒有手動同步按鈕；POST /github/sync 仍保留在 API，作為漏掉事件時的補救。
 */
export const useTaskCommits = (taskId: string, enabled = true) =>
  useQuery({ queryKey: queryKeys.taskCommits(taskId), queryFn: () => api.github.taskCommits(taskId), enabled });

/** 新 branch 的 AI 檢查結果：所有成員都看得到 */
export const useBranchChecks = (enabled = true) =>
  useQuery({ queryKey: queryKeys.branchChecks, queryFn: api.github.branchChecks, enabled });

/** 從沒有任何任務可對應的 branch 建立任務（延伸任務）：新任務、檢查結果與通知都會變動，所以一併重新抓取 */
export function useCreateTaskFromBranch() {
  return useApiMutation({
    mutationFn: (id: string) => api.github.createTaskFromBranch(id),
    invalidate: [queryKeys.branchChecks, queryKeys.tasks, queryKeys.notifications, ['sprints']],
    onSuccess: (r) => toast(`已建立 ${r.task.id}「${r.task.title}」`),
  });
}

/** 重新請 AI 檢查某個 branch；AI 可能已經連結任務或新增驗收條件，所以任務與通知一併重新抓取 */
export function useRecheckBranchCheck() {
  return useApiMutation({
    mutationFn: (id: string) => api.github.recheckBranchCheck(id),
    invalidate: [queryKeys.branchChecks, queryKeys.tasks, queryKeys.notifications],
    onSuccess: (check) => toast(`已重新檢查 ${check.branch}`),
  });
}
