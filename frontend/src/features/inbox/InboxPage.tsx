import { CheckCheck, Inbox } from 'lucide-react';
import { useState } from 'react';
import { Button, Callout, Card, CardHeader, EmptyState, PageHeader, PageSkeleton, ProgressBar, SegmentedControl } from '@/components/ui';
import { NegotiateDialog } from '@/components/domain/NegotiateDialog';
import { StateFlow } from '@/components/domain/StateFlow';
import { useCurrentUser, useMemberMap, useNotifications, useSprintContext } from '@/hooks/queries';
import { isInboxNotice, useNotificationRead } from '@/hooks/useNotificationRead';
import { cn } from '@/lib/cn';
import { sum } from '@/lib/format';
import { capOf, carryOwner, carrySP } from '@/lib/planning';
import { useProjectStore } from '@/stores/project.store';
import { useUiStore, type InboxFilter } from '@/stores/ui.store';
import type { Notification, Task } from '@/types';
import { NotificationItem } from './components/NotificationItem';

const FILTERS = [
  { value: 'all' as const, label: '全部' },
  { value: 'invite' as const, label: '指派邀請' },
  { value: 'review' as const, label: 'Review' },
  { value: 'returned' as const, label: '協商退回' },
  { value: 'collab' as const, label: '問題與提案' },
];

export function InboxPage() {
  const { data: me } = useCurrentUser();
  const { data: notifications, isLoading } = useNotifications();
  const ctx = useSprintContext();
  const members = useMemberMap();
  const { inboxFilter, setInboxFilter } = useUiStore();
  const [negotiating, setNegotiating] = useState<Task | null>(null);
  const currentId = useProjectStore((s) => s.currentId);
  const { isUnread, markRead } = useNotificationRead();

  if (isLoading || ctx.isLoading || !me) return <PageSkeleton />;

  const taskMap = new Map(ctx.allTasks.map((t) => [t.id, t]));
  const all = notifications ?? [];
  // 只列這個專案的任務通知（isInboxNotice）：通知是跨專案的，任務編號（例如 S-111）在不同專案會重複，
  // 用目前專案的任務去對應別的專案的通知，會顯示錯的任務與狀態。
  // 同一個任務最新的一則指派通知
  const latestInvite = new Map<string, Notification>();
  for (const n of all) {
    if (n.type !== 'invite' || !n.taskId) continue;
    const prev = latestInvite.get(n.taskId);
    if (!prev || n.createdAt > prev.createdAt) latestInvite.set(n.taskId, n);
  }
  // 舊版點通知鈴會把指派通知直接標成已處理，但任務其實還沒被接受：
  // 任務仍在等成員確認時，最新的那則指派通知照待處理顯示，才看得到接受按鈕
  const effective = (n: Notification): Notification =>
    n.type === 'invite' &&
    n.status === 'done' &&
    latestInvite.get(n.taskId)?.id === n.id &&
    taskMap.get(n.taskId)?.state === 'PENDING_MEMBER'
      ? { ...n, status: 'pending' }
      : n;
  const inbox = all.filter((n) => isInboxNotice(n, currentId)).map(effective);
  // 這個專案收件匣裡還沒讀過的通知（不分上方的類型篩選）
  const unread = inbox.filter(isUnread);
  const list = inbox
    .filter(
      (n) =>
        inboxFilter === 'all' ||
        n.type === inboxFilter ||
        (inboxFilter === 'review' && n.type === 'pool') ||
        (inboxFilter === 'collab' && ['issue', 'proposal', 'plan', 'mention'].includes(n.type)),
    );
  const mine = ctx.planningTasks.filter((t) => t.assigneeId === me.id);
  // 上輪帶入給我的任務（以本輪預估點數計）：確認後算已接受，其餘算待確認
  const myCarry = ctx.carryTasks.filter((t) => t.carry === true && carryOwner(t) === me.id);
  const carryAccepted = sum(myCarry.filter((t) => t.carryStatus === 'accepted').map(carrySP));
  const carryPending = sum(myCarry.filter((t) => t.carryStatus !== 'accepted').map(carrySP));
  const accepted = sum(mine.filter((t) => t.state === 'ASSIGNED').map((t) => t.storyPoints)) + carryAccepted;
  const pending = sum(mine.filter((t) => t.state === 'PENDING_MEMBER').map((t) => t.storyPoints)) + carryPending;
  const cap = capOf(ctx.planning, me);

  return (
    <>
      <PageHeader
        eyebrow="Action Required Inbox"
        title="確認與認領"
        actions={
          <>
            <SegmentedControl<InboxFilter> options={FILTERS} value={inboxFilter} onChange={setInboxFilter} aria-label="通知類型" />
            {/* 全部已讀：只清掉未讀標示；待接受、待認領的項目仍保留按鈕，等你處理 */}
            <Button size="sm" disabled={!unread.length} onClick={() => void markRead(unread)}>
              <CheckCheck className="h-3.5 w-3.5" strokeWidth={1.75} />
              全部已讀{unread.length > 0 && <span className="tabular-nums">（{unread.length}）</span>}
            </Button>
          </>
        }
      />
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="space-y-3">
          {list.length ? (
            list.map((n) => {
              const task = taskMap.get(n.taskId);
              return task || n.type === 'proposal' || n.refId ? (
                <NotificationItem
                  key={n.id}
                  notification={n}
                  task={task}
                  members={members}
                  unread={isUnread(n)}
                  onRead={() => void markRead([n])}
                  onNegotiate={setNegotiating}
                />
              ) : null;
            })
          ) : (
            <Card>
              <EmptyState icon={Inbox} title="沒有待處理的項目" description="試試從右上角切換成其他成員" />
            </Card>
          )}
        </div>
        <div className="space-y-6">
          <Card>
            <CardHeader title={`我的 ${ctx.planning?.name ?? 'Sprint'} 承接量`} />
            <div className="mb-3 flex items-baseline justify-between text-sm">
              <span className="text-gray-500 tabular-nums">
                已接受 {accepted} SP · 待確認 {pending} SP
              </span>
              <span className={cn('font-semibold tabular-nums', accepted + pending > cap && 'text-red-600')}>
                {accepted + pending} / {cap}
              </span>
            </div>
            <ProgressBar
              max={cap}
              size="lg"
              segments={[
                { value: accepted, tone: 'sky', label: '已接受' },
                { value: pending, tone: 'orange', label: '待確認' },
              ]}
              label="承接量"
            />
            {myCarry.length > 0 && (
              <p className="mt-2 text-xs tabular-nums text-gray-500">
                含上輪帶入 {myCarry.length} 項 · {carryAccepted + carryPending} SP
              </p>
            )}
            <Callout className="mt-4">
              雙向確認：Leader 核准後任務只是「邀請」，必須由你接受才會鎖定；時間不足可以協商，任務會退回 Leader 重新指派。
            </Callout>
          </Card>
          <Card>
            <CardHeader title="狀態流程" />
            <StateFlow />
          </Card>
        </div>
      </div>
      <NegotiateDialog task={negotiating} open={!!negotiating} onClose={() => setNegotiating(null)} />
    </>
  );
}
