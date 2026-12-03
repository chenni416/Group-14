import { Check, GitPullRequest, Play, Zap } from 'lucide-react';
import { useState } from 'react';
import { Badge, Button, Card, ConfirmDialog, Input } from '@/components/ui';
import { NegotiateDialog } from '@/components/domain/NegotiateDialog';
import { useDisclosure } from '@/hooks/useDisclosure';
import { useTaskActions } from '@/hooks/useTaskActions';
import { useTaskDrawer } from '@/hooks/useTaskDrawer';
import { useAcceptanceCheck } from '@/hooks/useCollab';
import { buildReviewItems, changesNoteDraft, unconfirmedCriteria } from '@/lib/acceptance';
import { REVIEW_POLICIES } from '@/lib/constants';
import { mention } from '@/lib/format';
import { canClaim, canReview } from '@/lib/permissions';
import type { Member, Task } from '@/types';

const Hint = ({ children }: { children: React.ReactNode }) => <span className="text-sm text-gray-500">{children}</span>;

/** 依任務狀態與目前身分顯示可執行的操作 */
export function TaskActionBar({ task, userId, members }: { task: Task; userId: string; members: Map<string, Member> }) {
  const actions = useTaskActions();
  const negotiate = useDisclosure();
  const drawer = useTaskDrawer();
  const { data: check } = useAcceptanceCheck(task.id);
  const [note, setNote] = useState('');
  const [confirmApprove, setConfirmApprove] = useState(false);
  const unconfirmed = unconfirmedCriteria(task);
  const reviewItems = buildReviewItems(task, check);
  const ciFailed = task.pr?.tests === 'failed';
  const owner = task.assigneeId === userId;
  const name = (id: string | null) => mention(members.get(id ?? '')?.name);
  const p = task.policy;

  let content: React.ReactNode = null;
  switch (task.state) {
    case 'PENDING_MEMBER':
      content = owner ? (
        <>
          <Button variant="primary" loading={actions.accept.isPending} onClick={() => actions.accept.mutate(task.id)}>
            <Check className="h-4 w-4" strokeWidth={2} />
            接受 Accept
          </Button>
          <Button onClick={negotiate.open}>協商轉移 / 拒絕</Button>
        </>
      ) : (
        <Hint>等待 {name(task.assigneeId)} 確認</Hint>
      );
      break;
    case 'AI_DRAFT':
    case 'DRAFT':
      content = <Hint>草稿：Leader 核准後才會發送指派邀請</Hint>;
      break;
    case 'RETURNED':
      content = <Hint>已退回 Leader 重新指派</Hint>;
      break;
    case 'ASSIGNED':
      content = <Hint>已接受，等待 Leader 啟動 Sprint</Hint>;
      break;
    case 'TODO':
      content = owner ? (
        <Button variant="primary" loading={actions.startDev.isPending} onClick={() => actions.startDev.mutate(task.id)}>
          <Play className="h-4 w-4" strokeWidth={1.75} />
          開始開發
        </Button>
      ) : (
        <Hint>只有 {name(task.assigneeId)} 可以開始（可切換身分）</Hint>
      );
      break;
    case 'IN_PROGRESS':
      content = owner ? (
        <>
          <Button variant="primary" onClick={() => drawer.setTab('delivery')}>
            <GitPullRequest className="h-4 w-4" strokeWidth={1.75} />
            提交交付並送審
          </Button>
          <Hint>到「交付與驗收」填寫 PR 與交付內容；將套用：{REVIEW_POLICIES[p.mode].label}</Hint>
        </>
      ) : (
        <Hint>{name(task.assigneeId)} 開發中</Hint>
      );
      break;
    case 'IN_REVIEW':
      if (canClaim(task, userId)) {
        content = (
          <Button variant="primary" loading={actions.claim.isPending} onClick={() => actions.claim.mutate(task.id)}>
            <Zap className="h-4 w-4" strokeWidth={1.75} />
            Claim Review
          </Button>
        );
      } else if (canReview(task, userId)) {
        content = (
          <>
            <Input
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="審查意見（要求修改時必填）"
              aria-label="審查意見"
              className="min-w-[200px] flex-1 rounded-full"
            />
            {unconfirmed.length > 0 && !note && (
              <Button size="sm" onClick={() => setNote(changesNoteDraft(task))}>
                帶入未確認條件
              </Button>
            )}
            <Button
              variant="primary"
              loading={actions.approve.isPending}
              onClick={() => (unconfirmed.length > 0 || ciFailed ? setConfirmApprove(true) : actions.approve.mutate({ id: task.id, items: reviewItems }))}
            >
              <Check className="h-4 w-4" strokeWidth={2} />
              核准
            </Button>
            <Button
              loading={actions.requestChanges.isPending}
              onClick={() => actions.requestChanges.mutate({ id: task.id, note, items: reviewItems }, { onSuccess: () => setNote('') })}
            >
              要求修改
            </Button>
          </>
        );
      } else {
        const waiting =
          p.mode === 'pool' && !task.reviewerId
            ? '開放認領中（負責人不能審查自己的任務）'
            : `等待 ${p.mode === 'target' ? p.targets.filter((x) => !task.approvals.includes(x)).map(name).join('、') : name(task.reviewerId)} 審查`;
        content = <Hint>{waiting}</Hint>;
      }
      break;
    case 'DEFERRED':
      content = owner ? (
        <>
          <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="異議原因（提出異議時必填）" aria-label="異議原因" className="min-w-[200px] flex-1 rounded-full" />
          <Button variant="primary" loading={actions.confirmPlan.isPending} onClick={() => actions.confirmPlan.mutate({ id: task.id, status: 'agree', note: '' })}>
            同意延後
          </Button>
          <Button loading={actions.confirmPlan.isPending} onClick={() => actions.confirmPlan.mutate({ id: task.id, status: 'object', note }, { onSuccess: () => setNote('') })}>
            提出異議
          </Button>
        </>
      ) : (
        <Hint>已延後到下一個 Sprint，等待 {name(task.assigneeId)} 回覆</Hint>
      );
      break;
    case 'DONE':
      content =
        task.completionSource === 'github_merge' ? (
          <Badge tone="orange" dot>PR 合併後自動完成，尚未審查</Badge>
        ) : (
          <Badge tone="sky" dot>已通過審查</Badge>
        );
      break;
  }

  return (
    <Card className="flex flex-wrap items-center gap-3 p-4">
      {content}
      <NegotiateDialog task={task} open={negotiate.isOpen} onClose={negotiate.close} />
      <ConfirmDialog
        open={confirmApprove}
        onClose={() => setConfirmApprove(false)}
        title={unconfirmed.length > 0 ? `還有 ${unconfirmed.length} 條驗收條件沒確認` : 'CI 沒有通過'}
        description={
          unconfirmed.length > 0
            ? (
              <>
                核准後，這些條件會在驗收紀錄裡記為「未確認」。要先回去確認，還是直接核准？
                <ul className="mt-2 list-disc space-y-0.5 pl-5 text-gray-800">
                  {unconfirmed.map(({ index, text }) => (
                    <li key={index}>
                      第 {index + 1} 條：{text}
                    </li>
                  ))}
                </ul>
              </>
            )
            : '要先確認失敗的原因，還是直接核准？'
        }
        warning={ciFailed && unconfirmed.length > 0 ? 'PR 的 CI 也沒有通過。' : undefined}
        confirmLabel="仍要核准"
        cancelLabel="回去確認"
        loading={actions.approve.isPending}
        onConfirm={() => actions.approve.mutate({ id: task.id, items: reviewItems }, { onSuccess: () => setConfirmApprove(false) })}
      />
    </Card>
  );
}
