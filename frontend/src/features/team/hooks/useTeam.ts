import { useApiMutation } from '@/hooks/useApiMutation';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import type { CreateInvitationInput, Invitation, InviteMemberInput, Member, UpdateMemberInput } from '@/types';

export function useTeamMutations() {
  const invite = useApiMutation({
    mutationFn: (input: InviteMemberInput) => api.members.invite(input),
    invalidate: [['members']],
    onSuccess: () => toast('已送出邀請'),
  });
  const update = useApiMutation({
    mutationFn: ({ id, patch }: { id: string; patch: UpdateMemberInput }) => api.members.update(id, patch),
    invalidate: [['members'], ['me']],
    mutationKey: ['members', 'update'],
    // 連續修改時排隊送出，後端才會照按的順序存（最後按的那個才是最後的值）
    scope: 'members-update',
    // 改領域、標籤、職稱、capacity 時先更新畫面，不用等後端（連 Supabase 約 2 秒）
    optimistic: async ({ id, patch }, qc) => {
      // 先停掉正在抓的成員清單，避免舊資料晚一步回來把畫面蓋回去
      await qc.cancelQueries({ queryKey: queryKeys.members });
      const before = qc.getQueryData<Member[]>(queryKeys.members);
      qc.setQueryData<Member[]>(queryKeys.members, (list) => list?.map((m) => (m.id === id ? { ...m, ...patch } : m)));
      return () => qc.setQueryData(queryKeys.members, before);
    },
  });
  const remove = useApiMutation({
    mutationFn: (member: Member) => api.members.remove(member.id),
    invalidate: [['members'], ['org']],
    onSuccess: (_, member) => toast(`已將 ${member.name} 移出專案`),
  });
  // 用 GitHub 帳號邀請：對方登入後在「加入專案」頁接受
  const createInvitation = useApiMutation({
    mutationFn: (input: CreateInvitationInput) => api.invitations.create(input),
    invalidate: [['invitations']],
    onSuccess: (inv) => toast(`已邀請 @${inv.githubLogin}，對方登入後在「加入專案」頁接受`),
  });
  const revokeInvitation = useApiMutation({
    mutationFn: (inv: Invitation) => api.invitations.revoke(inv.id),
    invalidate: [['invitations']],
    onSuccess: (_, inv) => toast(`已撤銷對 @${inv.githubLogin} 的邀請`),
  });
  return { invite, update, remove, createInvitation, revokeInvitation };
}
