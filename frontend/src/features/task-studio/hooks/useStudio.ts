import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { errorText } from '@/lib/errors';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import type { ChatMessage } from '@/types';

export const usePrompt = (taskId: string) =>
  useQuery({ queryKey: queryKeys.prompt(taskId), queryFn: () => api.studio.getPrompt(taskId) });

export const useChat = (taskId: string) =>
  useQuery({ queryKey: queryKeys.chat(taskId), queryFn: () => api.studio.getChat(taskId) });

export function useSetPromptVersion(taskId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (version: number) => api.studio.setPromptVersion(taskId, version),
    onSuccess: (state) => qc.setQueryData(queryKeys.prompt(taskId), state),
  });
}

/** 修改整份 Prompt（負責人自己編輯，或套用 AI 建議的修改）：存成新版本 */
export function useSetPromptText(taskId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (lines: string[]) => api.studio.setPromptText(taskId, lines),
    onSuccess: (state) => {
      qc.setQueryData(queryKeys.prompt(taskId), state);
      toast(`已存成 Prompt v${state.current + 1}`);
    },
    onError: (err) => toast(errorText(err)),
  });
}

/** AI 在對話中建議的新版整份 Prompt（還沒套用）；只存在這次瀏覽，重新整理後就沒有了 */
export const usePromptProposal = (taskId: string) =>
  useQuery<string[] | null>({
    queryKey: queryKeys.promptProposal(taskId),
    queryFn: () => null,
    enabled: false,
    staleTime: Infinity,
    gcTime: Infinity,
  });

export function useClearPromptProposal(taskId: string) {
  const qc = useQueryClient();
  return () => qc.setQueryData(queryKeys.promptProposal(taskId), null);
}

/** 依選擇的驗收條件產生新版本的 Prompt */
export function useGeneratePrompt(taskId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (criteria: number[] | null) => api.studio.generatePrompt(taskId, criteria),
    onSuccess: (state) => {
      qc.setQueryData(queryKeys.prompt(taskId), state);
      toast(`已產生 Prompt v${state.current + 1}`);
    },
    onError: (err) => toast(errorText(err)),
  });
}

/** 送出問題：先樂觀地顯示使用者訊息，回覆後同步 Prompt 版本 */
export function useAsk(taskId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (question: string) => api.studio.ask(taskId, question),
    onMutate: async (question) => {
      qc.setQueryData(queryKeys.promptProposal(taskId), null); // 新的問題：上一個還沒處理的建議不再適用
      await qc.cancelQueries({ queryKey: queryKeys.chat(taskId) });
      qc.setQueryData<ChatMessage[]>(queryKeys.chat(taskId), (prev = []) => [
        ...prev,
        { id: `pending-${Date.now()}`, role: 'user', text: question },
      ]);
    },
    onSuccess: (reply) => {
      // 對話紀錄重新讀取後不含建議的內容（只在這次回覆裡），所以另外記下來
      qc.setQueryData(queryKeys.promptProposal(taskId), reply.promptRevision ?? null);
    },
    onError: (err) => toast(errorText(err)),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: queryKeys.chat(taskId) });
      qc.invalidateQueries({ queryKey: queryKeys.prompt(taskId) });
    },
  });
}
