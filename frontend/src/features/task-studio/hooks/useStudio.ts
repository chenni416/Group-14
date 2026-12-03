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
      await qc.cancelQueries({ queryKey: queryKeys.chat(taskId) });
      qc.setQueryData<ChatMessage[]>(queryKeys.chat(taskId), (prev = []) => [
        ...prev,
        { id: `pending-${Date.now()}`, role: 'user', text: question },
      ]);
    },
    onError: (err) => toast(err instanceof Error ? err.message : '傳送失敗'),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: queryKeys.chat(taskId) });
      qc.invalidateQueries({ queryKey: queryKeys.prompt(taskId) });
    },
  });
}
