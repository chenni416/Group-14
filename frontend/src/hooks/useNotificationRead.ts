import { useQueryClient } from '@tanstack/react-query';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { useNotificationSeenStore } from '@/stores/notificationSeen.store';
import type { Notification } from '@/types';

/**
 * 需要成員處理（接受、認領、回應）的通知：標已讀時只記在瀏覽器，不改後端狀態，
 * 否則「確認與認領」頁會把它當成已處理。只有純資訊（info）的通知會在後端標成 done。
 */
export const isActionable = (n: Notification) => n.type !== 'info';

/**
 * 會出現在「確認與認領」頁的通知：目前專案的任務通知與問題、提案。
 * 通知是跨專案的；專案邀請、加入申請這類帳號層級的通知不在這頁（在加入專案頁與團隊頁）。
 */
export const isInboxNotice = (n: Notification, projectId: string | null) =>
  (n.taskId !== '' || n.type === 'proposal' || n.type === 'issue') && (!n.projectId || n.projectId === projectId);

/** 通知的已讀／未讀（通知鈴與「確認與認領」頁共用） */
export function useNotificationRead() {
  const qc = useQueryClient();
  const seenIds = useNotificationSeenStore((s) => s.seenIds);
  const markSeen = useNotificationSeenStore((s) => s.markSeen);

  /** 已處理的通知一律算已讀；待處理的看這台瀏覽器有沒有看過 */
  const isUnread = (n: Notification) => n.status !== 'done' && !seenIds.includes(n.id);

  const markRead = async (list: Notification[]) => {
    const unread = list.filter(isUnread);
    markSeen(unread.filter(isActionable).map((n) => n.id));
    const infoIds = unread.filter((n) => !isActionable(n)).map((n) => n.id);
    if (!infoIds.length) return;
    // 樂觀更新：先在畫面上標成已讀，再在背景通知後端
    await qc.cancelQueries({ queryKey: queryKeys.notifications });
    qc.setQueryData<Notification[]>(queryKeys.notifications, (prev) =>
      prev?.map((n) => (infoIds.includes(n.id) ? { ...n, status: 'done' } : n)),
    );
    void Promise.all(infoIds.map((id) => api.notifications.markRead(id)))
      // 不論成功或失敗都重新抓一次，確保畫面跟資料庫一致（失敗時已讀會被還原）
      .catch(() => undefined)
      .finally(() => void qc.invalidateQueries({ queryKey: queryKeys.notifications }));
  };

  return { isUnread, markRead };
}
