import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Pencil, Sparkles } from 'lucide-react';
import { useState } from 'react';
import { Button, Callout, Card, CardHeader, Textarea } from '@/components/ui';
import { friendlyError } from '@/lib/errors';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import type { Sprint } from '@/types';

/**
 * Sprint 總覽的 Sprint Goal（S-251）：
 * - 還沒有 Sprint Goal（Leader 沒填、AI 也還沒產生或產生失敗）時，Leader 可以請 AI 產生，或手動填寫
 * - 已經有 Sprint Goal 時，Leader 可以手動修改；AI 不會覆蓋已經填寫的內容
 */
export function SprintGoalCard({ sprint, lead }: { sprint: Sprint; lead: boolean }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const refresh = () => qc.invalidateQueries({ queryKey: queryKeys.sprints });

  const generate = useMutation({
    mutationFn: () => api.sprints.generateGoal(sprint.id),
    onSuccess: (s) => {
      toast(`AI 已產生 Sprint Goal：${s.goal}`);
      void refresh();
    },
  });
  const save = useMutation({
    mutationFn: (goal: string) => api.sprints.update(sprint.id, { goal }),
    onSuccess: () => {
      setEditing(false);
      toast('已更新 Sprint Goal');
      void refresh();
    },
  });

  const startEdit = () => {
    setDraft(sprint.goal);
    generate.reset();
    setEditing(true);
  };
  const error = generate.error ?? save.error;
  const empty = !sprint.goal.trim();

  return (
    <Card className="p-5">
      <CardHeader
        title="Sprint Goal"
        description={`${sprint.name} 預期完成的目標`}
        className="mb-3"
        action={
          lead && !editing && !empty ? (
            <Button size="xs" onClick={startEdit}>
              <Pencil className="h-3.5 w-3.5" strokeWidth={1.75} />
              編輯
            </Button>
          ) : undefined
        }
      />
      {editing ? (
        <div className="space-y-2">
          <Textarea rows={2} value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Sprint Goal" placeholder="例如：讓成員能在任務內與 AI 對話微調 Prompt" />
          <div className="flex justify-end gap-2">
            <Button size="sm" onClick={() => setEditing(false)}>
              取消
            </Button>
            <Button size="sm" variant="primary" disabled={!draft.trim()} loading={save.isPending} onClick={() => save.mutate(draft.trim())}>
              儲存
            </Button>
          </div>
        </div>
      ) : empty ? (
        <div className="space-y-3">
          <p className="text-sm text-gray-500">{generate.isPending ? 'AI 正在依本輪的 Story 與 Task 產生 Sprint Goal…' : '尚未設定 Sprint Goal'}</p>
          {error != null && !generate.isPending && (
            <Callout tone="danger" title="Sprint Goal 沒有產生成功">
              {friendlyError(error).message}
              {friendlyError(error).hint && <span className="block text-xs">{friendlyError(error).hint}</span>}
            </Callout>
          )}
          {lead && (
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="primary" loading={generate.isPending} onClick={() => generate.mutate()}>
                <Sparkles className="h-4 w-4" strokeWidth={1.75} />
                {generate.error ? '重新產生' : '請 AI 產生'}
              </Button>
              <Button size="sm" disabled={generate.isPending} onClick={startEdit}>
                <Pencil className="h-3.5 w-3.5" strokeWidth={1.75} />
                手動填寫
              </Button>
            </div>
          )}
        </div>
      ) : (
        <p className="text-sm leading-relaxed text-gray-800">{sprint.goal}</p>
      )}
    </Card>
  );
}
