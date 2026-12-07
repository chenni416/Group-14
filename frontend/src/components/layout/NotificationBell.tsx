import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Bell, Link2, MailOpen, MessageSquareWarning, UserCheck, Users, CalendarClock, type LucideIcon } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { cn } from '@/lib/cn';
import { relativeTime } from '@/lib/format';
import { switchProjectState } from '@/lib/projectSwitch';
import { queryKeys } from '@/lib/queryKeys';
import { useTaskDrawer } from '@/hooks/useTaskDrawer';
import { AUTH_ENABLED } from '@/lib/supabase';
import { api } from '@/services';
import { useProjectStore } from '@/stores/project.store';
import type { Notification } from '@/types';

type NoticeType = 'dependency' | 'blocker' | 'review' | 'meeting' | 'invite' | 'team';

interface Notice {
  id: string;
  type: NoticeType;
  title: string;
  detail: string;
  time: string;
  /** 點擊後要打開的任務；沒有就只標記已讀 */
  taskId?: string;
  /** 點擊後要前往的頁面與專案（資料庫的通知） */
  link?: string | null;
  projectId?: string | null;
  read?: boolean;
  /** 需要在「確認與認領」頁處理的通知：點擊只導向頁面，不標記已讀 */
  actionable?: boolean;
}

/** Demo 用的寫死通知：根據 dependency 與自己的任務（只在 mock 模式顯示） */
const DEMO_NOTICES: Notice[] = [
  { id: 'n1', type: 'dependency', title: '前置任務已完成', detail: 'S-211 已完成，你可以開始依賴它的工作', time: '10 分鐘前', taskId: 'S-211' },
  { id: 'n2', type: 'review', title: '有新的審查請求', detail: '李雅婷 請你審查 S-231「通知中心 UI 設計稿」', time: '1 小時前', taskId: 'S-231' },
  { id: 'n3', type: 'blocker', title: '成員回報阻礙', detail: '王思妤 在 S-213 回報：等待 API 規格確認', time: '3 小時前', taskId: 'S-213' },
  { id: 'n4', type: 'meeting', title: 'Sprint 會議提醒', detail: 'Sprint 3 規劃會議將於明天 14:00 開始', time: '昨天' },
];

/**
 * 後端的通知只有一個狀態欄位：pending（待處理）／done（已處理）。
 * 標記已讀會把通知改成 done，「確認與認領」頁就會把它當成已處理、隱藏接受與認領按鈕，
 * 但任務本身沒有被接受。所以只有純資訊（info）的通知可以點擊就標記已讀；
 * 其他通知在成員實際接受、認領、回應後，由後端改成 done。
 */
const isActionable = (n: Notification) => n.type !== 'info';

/**
 * 待處理的通知在通知鈴裡「看過了」的紀錄（只存在這台瀏覽器）。
 * 只影響通知鈴的未讀標示，不會改變通知在「確認與認領」頁的待處理狀態。
 */
const SEEN_KEY = 'taskline.seenNotifications';
const SEEN_LIMIT = 200;
function loadSeen(): string[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(SEEN_KEY) ?? '[]');
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : [];
  } catch {
    return [];
  }
}
function saveSeen(ids: string[]) {
  try {
    localStorage.setItem(SEEN_KEY, JSON.stringify(ids.slice(-SEEN_LIMIT)));
  } catch {
    // 無法寫入（例如無痕模式）時只在這次瀏覽有效
  }
}

/** 任務相關通知的標題（都在「確認與認領」頁處理） */
const TASK_TITLES: Partial<Record<Notification['type'], string>> = {
  invite: '任務指派',
  review: '審查請求',
  pool: '可認領的審查',
  returned: '協商退回',
  plan: '任務調整',
  issue: '問題回報',
  proposal: '新提案',
  mention: '有人提到你',
};

/**
 * 資料庫的通知轉成畫面用的格式。
 * - 專案邀請（type = invite、沒有任務）與團隊動態（type = info）：後端給 link（加入頁、團隊頁）
 * - 任務相關的通知：後端沒有 link，點擊後前往「確認與認領」頁處理
 * - 任務動態（type = info、有任務，例如「已接受任務指派」）：點擊後標為已讀，並前往「確認與認領」頁
 */
function toNotice(n: Notification): Notice {
  const projectInvite = n.type === 'invite' && !n.taskId;
  const taskNotice = n.type !== 'info' && !projectInvite;
  const taskInfo = n.type === 'info' && Boolean(n.taskId);
  return {
    id: n.id,
    type: projectInvite ? 'invite' : n.type === 'review' || n.type === 'pool' ? 'review' : 'team',
    title: taskNotice ? (TASK_TITLES[n.type] ?? '任務通知') : projectInvite ? '專案邀請' : taskInfo ? '任務動態' : '團隊動態',
    detail: n.text,
    time: relativeTime(n.createdAt),
    link: n.link ?? (taskNotice || taskInfo ? '/inbox' : null),
    projectId: n.projectId,
    read: n.status === 'done',
    actionable: isActionable(n),
  };
}

const TYPE_STYLE: Record<NoticeType, { icon: LucideIcon; className: string }> = {
  dependency: { icon: Link2, className: 'bg-sky-50 text-accent-sky' },
  review: { icon: UserCheck, className: 'bg-violet-50 text-accent-violet' },
  blocker: { icon: MessageSquareWarning, className: 'bg-orange-50 text-accent-orange' },
  meeting: { icon: CalendarClock, className: 'bg-gray-100 text-gray-600' },
  invite: { icon: MailOpen, className: 'bg-sky-50 text-accent-sky' },
  team: { icon: Users, className: 'bg-violet-50 text-accent-violet' },
};

export function NotificationBell() {
  const [open, setOpen] = useState(false);
  /** 示範通知的已讀 id（只存在畫面上） */
  const [readIds, setReadIds] = useState<string[]>([]);
  /** 待處理的通知已在通知鈴看過（不會改變它的待處理狀態） */
  const [seenIds, setSeenIds] = useState<string[]>(loadSeen);
  const markSeen = (ids: string[]) =>
    setSeenIds((prev) => {
      const next = [...prev.filter((id) => !ids.includes(id)), ...ids];
      saveSeen(next);
      return next;
    });
  const ref = useRef<HTMLDivElement>(null);
  const drawer = useTaskDrawer();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const currentId = useProjectStore((s) => s.currentId);

  // GitHub 登入時讀資料庫的通知；示範模式用寫死的通知
  // 新通知由後端即時推播（S-242）；推播斷線時仍每 60 秒更新一次當作備援，切回分頁、打開通知鈴時也會馬上更新
  const { data } = useQuery({
    queryKey: queryKeys.notifications,
    queryFn: api.notifications.list,
    enabled: AUTH_ENABLED,
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  });

  // 即時推播：通知新增或狀態改變時重新抓通知，未讀數字不用重新整理頁面就會更新
  useEffect(() => {
    if (!AUTH_ENABLED) return;
    return api.notifications.subscribe(() => void qc.invalidateQueries({ queryKey: queryKeys.notifications }));
  }, [qc]);
  const NOTICES: Notice[] = AUTH_ENABLED ? (data ?? []).map(toNotice) : DEMO_NOTICES;
  const isRead = (n: Notice) => (AUTH_ENABLED ? Boolean(n.read) || seenIds.includes(n.id) : readIds.includes(n.id));
  const unread = NOTICES.filter((n) => !isRead(n)).length;
  const refresh = () => qc.invalidateQueries({ queryKey: queryKeys.notifications });
  // 樂觀更新：先把通知在畫面上標成已讀，再在背景通知後端（連 Supabase 每個請求約 1 秒）
  const markReadLocally = async (ids: string[]) => {
    await qc.cancelQueries({ queryKey: queryKeys.notifications });
    qc.setQueryData<Notification[]>(queryKeys.notifications, (list) =>
      list?.map((n) => (ids.includes(n.id) ? { ...n, status: 'done' } : n)),
    );
  };
  const markReadOnServer = (ids: string[]) =>
    Promise.all(ids.map((id) => api.notifications.markRead(id)))
      // 不論成功或失敗都重新抓一次，確保畫面跟資料庫一致（失敗時已讀會被還原）
      .catch(() => undefined)
      .finally(() => void refresh());

  // 點擊面板外面時自動關閉
  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onClick);
    return () => document.removeEventListener('mousedown', onClick);
  }, [open]);

  const handleClick = async (n: Notice) => {
    if (!AUTH_ENABLED) {
      setReadIds((ids) => (ids.includes(n.id) ? ids : [...ids, n.id]));
      if (n.taskId) {
        drawer.open(n.taskId);
        setOpen(false);
      }
      return;
    }
    // 待處理的通知只導向頁面，由使用者在頁面上決定是否接受（不在這裡標記已讀）
    if (n.actionable) markSeen([n.id]);
    else if (!n.read) {
      await markReadLocally([n.id]);
      void markReadOnServer([n.id]);
    }
    if (!n.link) return;
    setOpen(false);
    // 通知屬於別的專案：抵達通知的頁面後才切換專案（跳頁被擋下時不會先換掉目前的專案）
    navigate(n.link, n.projectId && n.projectId !== currentId ? { state: switchProjectState(n.projectId) } : undefined);
  };

  const markAll = async () => {
    if (!AUTH_ENABLED) return setReadIds(NOTICES.map((n) => n.id));
    // 「全部標為已讀」也只處理純資訊的通知，避免待接受的任務被當成已處理
    // 待處理的通知只在通知鈴標為看過，仍留在確認與認領頁等你處理
    const unreadNotices = NOTICES.filter((n) => !isRead(n));
    markSeen(unreadNotices.filter((n) => n.actionable).map((n) => n.id));
    const infoIds = unreadNotices.filter((n) => !n.actionable).map((n) => n.id);
    if (!infoIds.length) return;
    await markReadLocally(infoIds);
    void markReadOnServer(infoIds);
  };

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-label="通知"
        onClick={() => {
          // 打開通知鈴時抓最新的通知：畫面先顯示目前的清單，新通知約 1 秒後出現
          if (!open && AUTH_ENABLED) void refresh();
          setOpen((v) => !v);
        }}
        className={cn(
          'relative flex h-10 w-10 items-center justify-center rounded-full border transition-colors duration-150',
          open ? 'border-neutral-900 bg-neutral-900 text-white' : 'border-gray-200 bg-white text-gray-600 hover:bg-gray-50',
        )}
      >
        <Bell className="h-4 w-4" strokeWidth={1.75} />
        {unread > 0 && (
          <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-accent-orange px-1 text-[10px] font-medium tabular-nums text-white">
            {unread}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 top-12 z-40 w-80 rounded-2xl border border-gray-100 bg-white p-2 shadow-card">
          <div className="flex items-center justify-between px-3 py-2">
            <span className="text-sm font-semibold text-gray-900">通知</span>
            <button
              type="button"
              onClick={() => void markAll()}
              className="text-xs text-gray-500 transition-colors duration-150 hover:text-gray-900"
            >
              全部標為已讀
            </button>
          </div>
          {NOTICES.length === 0 && <p className="px-3 pb-4 pt-2 text-sm text-gray-500">目前沒有通知</p>}
          <ul className="max-h-[min(28rem,calc(100vh-8rem))] overflow-y-auto">
            {NOTICES.map((n) => {
              const { icon: Icon, className } = TYPE_STYLE[n.type];
              const read = isRead(n);
              return (
                <li key={n.id}>
                  <button
                    type="button"
                    onClick={() => void handleClick(n)}
                    className="flex w-full items-start gap-3 rounded-xl px-3 py-2.5 text-left transition-colors duration-150 hover:bg-gray-50"
                  >
                    <span className={cn('mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full', className)}>
                      <Icon className="h-3.5 w-3.5" strokeWidth={2} />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className={cn('block text-sm', read ? 'text-gray-500' : 'font-medium text-gray-900')}>
                        {n.title}
                      </span>
                      <span className="mt-0.5 block text-xs text-gray-500">{n.detail}</span>
                      <span className="mt-1 block text-[11px] text-gray-400">{n.time}</span>
                    </span>
                    {!read && <span className="mt-2 h-2 w-2 shrink-0 rounded-full bg-accent-orange" aria-label="未讀" />}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}