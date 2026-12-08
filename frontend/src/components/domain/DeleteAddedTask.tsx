import { Trash2 } from 'lucide-react';
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Button, ConfirmDialog } from '@/components/ui';
import { STARTED_STATES } from '@/lib/addedTask';
import { friendlyError } from '@/lib/errors';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import type { Task } from '@/types';

/**
 * 「刪除這個任務」：負責人或 Leader 刪除自己新增的任務（顯示與否由呼叫端用 canDeleteAddedTask 決定）。
 * 刪除前一定先確認；失敗（沒有權限、狀態已經改變）的原因顯示在確認視窗裡
 */
export function DeleteAddedTask({ task, onDeleted }: { task: Task; onDeleted: () => void }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const remove = useMutation({
    mutationFn: () => api.tasks.remove(task.id),
    onSuccess: async () => {
      // 刪掉任務會一併影響看板、Sprint（含依賴與燃盡圖）、動態、通知與新 branch 檢查
      await Promise.all(
        [queryKeys.tasks, queryKeys.sprints, queryKeys.backlog, queryKeys.activity, queryKeys.notifications, queryKeys.branchChecks].map((queryKey) =>
          qc.invalidateQueries({ queryKey }),
        ),
      );
      setOpen(false);
      toast(`已刪除 ${task.id}`);
      onDeleted();
    },
  });
  const started = STARTED_STATES.includes(task.state);

  const close = () => {
    setOpen(false);
    remove.reset();
  };

  return (
    <>
      <Button size="sm" onClick={() => setOpen(true)} className="text-red-700 hover:bg-red-50" aria-label={`刪除這個任務 ${task.id}`}>
        <Trash2 className="h-4 w-4" strokeWidth={1.75} aria-hidden />
        刪除這個任務
      </Button>
      <ConfirmDialog
        open={open}
        onClose={close}
        onConfirm={() => remove.mutate()}
        title={`刪除 ${task.id}「${task.title}」？`}
        description={
          <>
            這是你新增的任務。刪除後它會從看板、Sprint 與燃盡圖消失，<strong>無法復原</strong>。
            <ul className="mt-3 list-disc space-y-1 pl-5">
              <li>GitHub 上的 branch、commit 與 PR 不會被刪除或更動</li>
              <li>系統裡記錄的這個任務的 commit 會一併刪除（PR 紀錄會保留）</li>
              <li>其他任務對它的依賴（前置任務）會一併移除</li>
              <li>如果這個 branch 之後還在，系統會把它當成「沒有對應任務的 branch」重新檢查</li>
            </ul>
          </>
        }
        warning={started ? '這個任務已經開始做了（GitHub 上已經有 commit 或 PR），刪除後這些工作不會出現在看板上。' : undefined}
        error={remove.isError ? <FriendlyText error={remove.error} /> : undefined}
        confirmLabel="刪除"
        cancelLabel="先不要"
        loading={remove.isPending}
      />
    </>
  );
}

function FriendlyText({ error }: { error: unknown }) {
  const { message, hint } = friendlyError(error);
  return (
    <>
      {message}
      {hint && <span className="block text-xs">{hint}</span>}
    </>
  );
}
