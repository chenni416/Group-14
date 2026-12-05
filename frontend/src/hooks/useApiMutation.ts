import { useMutation, useQueryClient, type MutationKey, type QueryClient, type QueryKey } from '@tanstack/react-query';
import { errorText } from '@/lib/errors';
import { toast } from '@/stores/toast.store';

interface Options<TVars, TData> {
  mutationFn: (vars: TVars) => Promise<TData>;
  mutationKey?: MutationKey;
  /** 成功後要重新抓取的 query；預設為任務相關資料 */
  invalidate?: QueryKey[];
  onSuccess?: (data: TData, vars: TVars) => void;
  /**
   * 樂觀更新：送出請求前先改畫面上的快取，不用等後端回應才看到變化。
   * 回傳一個「還原」函式，請求失敗時會呼叫它，把畫面改回原本的樣子。
   */
  optimistic?: (vars: TVars, qc: QueryClient) => Promise<() => void>;
  /**
   * 同一個 scope 的請求會排隊、一個做完才送下一個，確保後端照按的順序存。
   * 搭配 optimistic 時必填 mutationKey：還有同類請求在排隊時先不重新抓資料，避免畫面跳回舊值。
   */
  scope?: string;
  /**
   * 成功後要不要等重新抓取完成才算結束（預設要等）。
   * 設成 false：後端確認成功就結束（按鈕恢復、跳出提示），重新抓取改在背景進行；
   * 適合已經用回傳資料更新畫面的操作。
   */
  waitForRefetch?: boolean;
}

const TASK_KEYS: QueryKey[] = [['tasks'], ['notifications'], ['sprints'], ['backlog']];

/** 統一處理錯誤提示與快取失效的 mutation */
export function useApiMutation<TVars = void, TData = unknown>({
  mutationFn,
  mutationKey,
  invalidate = TASK_KEYS,
  onSuccess,
  optimistic,
  scope,
  waitForRefetch = true,
}: Options<TVars, TData>) {
  const qc = useQueryClient();
  return useMutation({
    mutationKey,
    mutationFn,
    scope: scope ? { id: scope } : undefined,
    onMutate: async (vars) => ({ rollback: await optimistic?.(vars, qc) }),
    onSuccess: async (data, vars) => {
      // 樂觀更新時，如果後面還有同類請求在排隊（例如連按 1、2、3），
      // 這時重新抓到的是「做到一半」的資料，會把畫面蓋回舊值，所以等最後一個做完再抓
      const othersPending = optimistic && mutationKey && qc.isMutating({ mutationKey }) > 1;
      if (!othersPending) {
        const refetch = Promise.all(invalidate.map((queryKey) => qc.invalidateQueries({ queryKey })));
        if (waitForRefetch) await refetch;
      }
      onSuccess?.(data, vars);
    },
    onError: (err, _vars, context) => {
      context?.rollback?.();
      // 樂觀更新失敗：還原後重新抓一次，確保畫面跟資料庫一致
      if (optimistic) void Promise.all(invalidate.map((queryKey) => qc.invalidateQueries({ queryKey })));
      toast(errorText(err));
    },
  });
}
