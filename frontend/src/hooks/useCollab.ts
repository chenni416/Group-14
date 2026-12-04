import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import type {
  AddCommentInput,
  AddRetroActionInput,
  CriteriaChangeInput,
  CreateProposalInput,
  DecideProposalInput,
  ReportIssueInput,
  SaveExecutionPlanInput,
  SubmitRetroEntryInput,
  Task,
} from '@/types';
import { EMPTY_ITEM } from '@/types';
import { useApiMutation } from './useApiMutation';

/* ---------- 讀取 ---------- */

export const useExecutionPlans = () => useQuery({ queryKey: queryKeys.execution, queryFn: api.execution.list });
export const useIssues = () => useQuery({ queryKey: queryKeys.issues, queryFn: api.issues.list });
export const useProposals = () => useQuery({ queryKey: queryKeys.proposals, queryFn: api.proposals.list });
export const useRetros = () => useQuery({ queryKey: queryKeys.retros, queryFn: api.retros.list });

export const useRetro = (sprintId: number | undefined) =>
  useQuery({
    queryKey: sprintId == null ? ['retros', 'none'] : queryKeys.retro(sprintId),
    queryFn: () => api.retros.get(sprintId!),
    enabled: sprintId != null,
  });

/**
 * AI 驗收檢查的結果：不會自動執行（要花時間也花費用），按「請 AI 幫我看」才會跑，
 * 結果放在快取裡（`useRunAcceptanceCheck` 寫入），切換分頁回來還在，重新整理頁面後需要再按一次
 */
export const useAcceptanceCheck = (taskId: string) =>
  useQuery({
    queryKey: queryKeys.acceptanceCheck(taskId),
    queryFn: () => api.acceptance.check(taskId),
    enabled: false,
    staleTime: Infinity,
    gcTime: Infinity,
  });

export function useRunAcceptanceCheck(taskId: string) {
  const qc = useQueryClient();
  return useApiMutation({
    mutationFn: async () => {
      const result = await api.acceptance.check(taskId);
      // 每條驗收條件旁的結論是從任務資料（後端存下來的那份）顯示的：回應一到就先寫進任務列表的快取，
      // 負責人按完馬上在每一條看到判斷，不用等重新讀取；之後的重新讀取會讓它和資料庫完全一致
      qc.setQueryData<Task[]>(queryKeys.tasks, (list) =>
        list?.map((t) =>
          t.id !== taskId
            ? t
            : {
                ...t,
                acceptanceItems: t.acceptanceCriteria.map((_, i) => {
                  const current = t.acceptanceItems?.[i] ?? EMPTY_ITEM;
                  const r = result.items[i];
                  if (!r) return current;
                  return {
                    ...current,
                    ai: r.ai,
                    aiReason: r.evidence,
                    aiRef: r.ref ?? null,
                    aiAt: new Date().toISOString(),
                    aiCommit: t.pr?.headSha ?? null,
                    aiPrev: current.ai,
                  };
                }),
              },
        ),
      );
      return result;
    },
    invalidate: [['tasks']], // 和資料庫對一次（也會帶回後端判斷的其他欄位）
    onSuccess: (result) => qc.setQueryData(queryKeys.acceptanceCheck(taskId), result),
  });
}

/**
 * 勾選或取消勾選一條驗收條件。每次請求後端都要讀寫整個專案，要等 1–3 秒，
 * 所以先在畫面上更新（樂觀更新），背景送出；失敗就還原並提示，最後再和後端對一次。
 */
export function useSetAcTick(taskId: string, meId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ index, checked }: { index: number; checked: boolean }) => api.acceptance.setTick(taskId, index, checked),
    onMutate: async ({ index, checked }) => {
      await qc.cancelQueries({ queryKey: queryKeys.tasks, exact: true });
      const previous = qc.getQueryData<Task[]>(queryKeys.tasks);
      qc.setQueryData<Task[]>(queryKeys.tasks, (list) =>
        list?.map((t) =>
          t.id !== taskId
            ? t
            : {
                ...t,
                acceptanceItems: t.acceptanceCriteria.map((_, i) => {
                  const current = t.acceptanceItems?.[i] ?? EMPTY_ITEM;
                  if (i !== index) return current;
                  return checked ? { ...current, checked: true, byId: meId, at: new Date().toISOString() } : { ...current, checked: false, byId: null, at: null };
                }),
              },
        ),
      );
      return { previous };
    },
    onError: (err, _vars, ctx) => {
      if (ctx?.previous) qc.setQueryData(queryKeys.tasks, ctx.previous);
      toast(err instanceof Error ? err.message : '勾選失敗，請再試一次');
    },
    onSettled: () => qc.invalidateQueries({ queryKey: queryKeys.tasks, exact: true }),
  });
}

/** 驗收條件的修改紀錄與等待中的建議（新的在前） */
export const useCriteriaChanges = (taskId: string) =>
  useQuery({ queryKey: queryKeys.criteria(taskId), queryFn: () => api.criteria.list(taskId) });

export function useCriteriaActions(taskId: string) {
  // 條件改了：任務（驗收條件與勾選）、修改紀錄、通知都要重新讀取
  const keys = [['tasks'], queryKeys.criteria(taskId), ['notifications']];
  const propose = useApiMutation({
    mutationFn: (input: CriteriaChangeInput) => api.criteria.propose(taskId, input),
    invalidate: keys,
    onSuccess: (c) => toast(c.status === 'applied' ? '已修改驗收條件，負責人與審查者會收到通知' : '已送出建議，等 Leader 決定'),
  });
  const decide = useApiMutation({
    mutationFn: ({ changeId, accept, note }: { changeId: string; accept: boolean; note?: string }) =>
      api.criteria.decide(taskId, changeId, accept, note),
    invalidate: keys,
    onSuccess: (c) => toast(c.status === 'applied' ? '已採用建議，驗收條件已修改' : '已婉拒這個建議'),
  });
  return { propose, decide };
}

export const useAcceptanceRecords = (taskId: string) =>
  useQuery({ queryKey: queryKeys.acceptanceRecords(taskId), queryFn: () => api.acceptance.records(taskId) });

/* ---------- G3：執行計畫 ---------- */

export function useExecutionActions() {
  const keys = [['execution']];
  const suggest = useApiMutation({
    mutationFn: api.execution.suggest,
    invalidate: keys,
    onSuccess: () => toast('AI 已產生計畫建議，請檢查並調整後確認'),
  });
  const save = useApiMutation({
    mutationFn: ({ taskId, input }: { taskId: string; input: SaveExecutionPlanInput }) => api.execution.save(taskId, input),
    invalidate: keys,
  });
  const confirm = useApiMutation({
    mutationFn: api.execution.confirm,
    invalidate: keys,
    onSuccess: () => toast('已確認執行計畫'),
  });
  const toggleItem = useApiMutation({
    mutationFn: ({ taskId, itemId }: { taskId: string; itemId: string }) => api.execution.toggleItem(taskId, itemId),
    invalidate: keys,
  });
  const toggleCheckpoint = useApiMutation({
    mutationFn: ({ taskId, checkpointId }: { taskId: string; checkpointId: string }) => api.execution.toggleCheckpoint(taskId, checkpointId),
    invalidate: keys,
  });
  return { suggest, save, confirm, toggleItem, toggleCheckpoint };
}

/* ---------- G4：問題與提案 ---------- */

export function useIssueActions() {
  const keys = [['issues'], ['notifications']];
  const report = useApiMutation({
    mutationFn: (input: ReportIssueInput) => api.issues.report(input),
    invalidate: keys,
    onSuccess: () => toast('已回報問題，並通知處理人'),
  });
  const assign = useApiMutation({
    mutationFn: ({ id, ownerId }: { id: string; ownerId: string }) => api.issues.assign(id, ownerId),
    invalidate: keys,
    onSuccess: () => toast('已改派處理人'),
  });
  const respond = useApiMutation({
    mutationFn: ({ id, text }: { id: string; text: string }) => api.issues.respond(id, text),
    invalidate: keys,
    onSuccess: () => toast('已回應，並通知回報者'),
  });
  const resolve = useApiMutation({ mutationFn: api.issues.resolve, invalidate: keys, onSuccess: () => toast('問題已解決') });
  const replan = useApiMutation({ mutationFn: api.issues.replan, invalidate: keys, onSuccess: () => toast('已通知 Leader 重新規劃') });
  return { report, assign, respond, resolve, replan };
}

export function useProposalActions() {
  const keys = [['proposals'], ['notifications'], ['backlog']];
  const create = useApiMutation({
    mutationFn: (input: CreateProposalInput) => api.proposals.create(input),
    invalidate: keys,
    onSuccess: () => toast('已送出提案，並通知 Leader'),
  });
  const comment = useApiMutation({
    mutationFn: ({ id, text }: { id: string; text: string }) => api.proposals.comment(id, text),
    invalidate: keys,
  });
  const decide = useApiMutation({
    mutationFn: ({ id, input }: { id: string; input: DecideProposalInput }) => api.proposals.decide(id, input),
    invalidate: keys,
    onSuccess: () => toast('已記錄決策'),
  });
  return { create, comment, decide };
}

/* ---------- 任務留言區 ---------- */

export const useComments = (taskId: string) => useQuery({ queryKey: queryKeys.comments(taskId), queryFn: () => api.comments.list(taskId) });

export function useCommentActions(taskId: string) {
  const qc = useQueryClient();
  const add = useApiMutation({
    mutationFn: (input: AddCommentInput) => api.comments.add(taskId, input),
    invalidate: [queryKeys.comments(taskId), ['notifications']],
    onSuccess: (c) => toast(c.mentions.length ? `已留言，並通知 ${c.mentions.length} 位被標注的成員` : '已留言'),
  });
  // 開啟留言區時把自己的 @ 通知標為已讀，不跳提示
  const markRead = useMutation({
    mutationFn: () => api.comments.markRead(taskId),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.notifications }),
  });
  return { add, markRead };
}

/* ---------- G7：結束 Sprint 與回顧 ---------- */

export function useEndSprint() {
  return useApiMutation({
    mutationFn: api.sprints.end,
    invalidate: [['sprints'], ['tasks'], ['retros'], ['project']],
  });
}

export function useRetroActions() {
  const keys = [['retros']];
  const submitEntry = useApiMutation({
    mutationFn: ({ sprintId, input }: { sprintId: number; input: SubmitRetroEntryInput }) => api.retros.submitEntry(sprintId, input),
    invalidate: keys,
    onSuccess: () => toast('已送出你的回顧'),
  });
  const addAction = useApiMutation({
    mutationFn: ({ sprintId, input }: { sprintId: number; input: AddRetroActionInput }) => api.retros.addAction(sprintId, input),
    invalidate: keys,
  });
  const toggleAction = useApiMutation({
    mutationFn: ({ sprintId, actionId }: { sprintId: number; actionId: string }) => api.retros.toggleAction(sprintId, actionId),
    invalidate: keys,
  });
  const close = useApiMutation({
    mutationFn: api.retros.close,
    invalidate: keys,
    onSuccess: () => toast('回顧已結束，改善行動會顯示在下次規劃前的統整'),
  });
  return { submitEntry, addAction, toggleAction, close };
}
