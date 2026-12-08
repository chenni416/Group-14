import { useQueryClient, type QueryKey } from '@tanstack/react-query';
import { useEffect } from 'react';
import { queryKeys } from '@/lib/queryKeys';
import { AUTH_ENABLED } from '@/lib/supabase';
import { api } from '@/services';
import { useProjectStore } from '@/stores/project.store';

/** 專案有變動時要重新讀取的資料：看板、任務詳情（含驗收、commit 等 ['tasks', …] 底下的資料）、Sprint、延續事項、最新動態 */
const PROJECT_KEYS: QueryKey[] = [queryKeys.tasks, queryKeys.sprints, queryKeys.backlog, queryKeys.activity];

/**
 * 即時更新（S-242）：別人改了任務、Sprint 或送來通知時，畫面自動重新讀取，不用重新整理網頁。
 * 放在 AppShell，整個網站只開一條連線；切換專案時重新訂閱新的專案。示範模式（mock）不需要。
 */
export function useRealtime() {
  const qc = useQueryClient();
  const projectId = useProjectStore((s) => s.currentId);

  useEffect(() => {
    if (!AUTH_ENABLED) return;
    const refresh = (keys: QueryKey[]) => {
      // 自己正在送出修改時先不抓：修改完成後本來就會重新讀取，避免把樂觀更新的畫面蓋回舊值
      if (qc.isMutating() > 0) return;
      keys.forEach((queryKey) => void qc.invalidateQueries({ queryKey }));
    };
    return api.realtime.subscribe(
      {
        onNotifications: () => refresh([queryKeys.notifications]),
        onProject: () => refresh(PROJECT_KEYS),
      },
      projectId,
    );
  }, [qc, projectId]);
}
