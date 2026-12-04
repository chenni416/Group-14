import { useApiMutation } from '@/hooks/useApiMutation';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import type { Project, UpdateProjectInput, UploadDocInput } from '@/types';

export function useOnboardingMutations() {
  const updateProject = useApiMutation({
    mutationFn: (patch: UpdateProjectInput) => api.workspace.updateProject(patch),
    invalidate: [['project']],
    mutationKey: ['project', 'update'],
    // 連續修改時排隊送出，後端才會照按的順序存
    scope: 'project-update',
    // 改 Review 策略等專案設定時先更新畫面，不用等後端
    optimistic: async (patch, qc) => {
      await qc.cancelQueries({ queryKey: queryKeys.project });
      const before = qc.getQueryData<Project>(queryKeys.project);
      qc.setQueryData<Project>(queryKeys.project, (p) => (p ? { ...p, ...patch } : p));
      return () => qc.setQueryData(queryKeys.project, before);
    },
  });
  const upload = useApiMutation({
    mutationFn: (files: UploadDocInput[]) => api.docs.upload(files),
    invalidate: [['docs']],
    onSuccess: (docs) => toast(`已上傳 ${docs.length} 份文件，開始建立索引`),
  });
  const addLink = useApiMutation({
    mutationFn: (url: string) => api.docs.addLink(url),
    invalidate: [['docs']],
  });
  const removeDoc = useApiMutation({ mutationFn: api.docs.remove, invalidate: [['docs']] });
  return { updateProject, upload, addLink, removeDoc };
}
