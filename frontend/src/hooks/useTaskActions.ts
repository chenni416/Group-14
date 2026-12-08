import { useQueryClient } from '@tanstack/react-query';
import { patchAll, patchCache, replaceTask, resolveNotifications, updateTasks } from '@/lib/optimistic';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import type { NegotiateInput, Notification, Task } from '@/types';
import { useApiMutation } from './useApiMutation';

/** 任務流程相關操作（指派確認與協商）；進行中、審查中、完成的狀態由 GitHub 同步決定，沒有手動操作 */
export function useTaskActions() {
  const qc = useQueryClient();
  // 接受：樂觀更新。按下去馬上顯示已接受；後端成功後改用回傳的任務（以後端的結果為準），
  // 失敗時還原畫面並顯示錯誤（例如任務剛好被 Leader 改派或延後）
  const accept = useApiMutation({
    mutationFn: api.tasks.accept,
    mutationKey: ['tasks', 'accept'],
    waitForRefetch: false,
    optimistic: async (id: string, qc) => {
      await Promise.all([
        qc.cancelQueries({ queryKey: queryKeys.tasks }),
        qc.cancelQueries({ queryKey: queryKeys.notifications }),
      ]);
      const tasksBefore = qc.getQueryData<Task[]>(queryKeys.tasks);
      const notesBefore = qc.getQueryData<Notification[]>(queryKeys.notifications);
      qc.setQueryData<Task[]>(queryKeys.tasks, (list) =>
        list?.map((t) => {
          if (t.id !== id) return t;
          // 上輪帶入／延後的確認只改 carryStatus；一般任務接受後變成 ASSIGNED（和後端 task_lifecycle.accept 相同）
          return t.carryStatus === 'pending' ? { ...t, carryStatus: 'accepted' } : { ...t, state: 'ASSIGNED' };
        }),
      );
      qc.setQueryData<Notification[]>(queryKeys.notifications, (list) =>
        list?.map((n) => (n.taskId === id && n.type === 'invite' ? { ...n, status: 'done' } : n)),
      );
      return () => {
        qc.setQueryData(queryKeys.tasks, tasksBefore);
        qc.setQueryData(queryKeys.notifications, notesBefore);
      };
    },
    onSuccess: (t) => {
      qc.setQueryData<Task[]>(queryKeys.tasks, (list) => list?.map((x) => (x.id === t.id ? t : x)));
      toast(`已接受 ${t.id}`);
    },
  });
  // 協商退回：按下去馬上顯示已退回、邀請通知標成已處理（和後端 task_lifecycle.negotiate 相同）；
  // 後端成功後改用回傳的任務，失敗時還原並提示
  const negotiate = useApiMutation({
    mutationFn: ({ id, input }: { id: string; input: NegotiateInput }) => api.tasks.negotiate(id, input),
    mutationKey: ['tasks', 'negotiate'],
    waitForRefetch: false,
    optimistic: ({ id, input }, qc) =>
      patchAll(
        patchCache<Task[]>(
          qc,
          queryKeys.tasks,
          updateTasks([id], (t) => {
            const reason = input.reason.trim();
            // 上輪帶入／延後的確認只改 carryStatus；一般任務變成 RETURNED
            if (t.carryStatus === 'pending') {
              const byId = t.carryAssigneeId ?? t.assigneeId;
              return { ...t, carryStatus: 'returned', negotiation: { byId, reason, suggestId: input.suggestId } };
            }
            const negotiation = { byId: t.assigneeId, reason, suggestId: input.suggestId, target: input.target };
            return { ...t, state: 'RETURNED', negotiation };
          }),
        ),
        resolveNotifications(qc, id, ['invite']),
      ),
    onSuccess: (t) => {
      replaceTask(qc, t);
      toast('已退回 Leader 重新指派');
    },
  });
  const confirmPlan = useApiMutation({
    mutationFn: ({ id, status, note }: { id: string; status: 'agree' | 'object'; note: string }) => api.tasks.confirmPlan(id, status, note),
    onSuccess: (_t, v) => toast(v.status === 'agree' ? '已同意' : '已提出異議，Leader 會看到你的原因'),
  });
  return { accept, negotiate, confirmPlan };
}
