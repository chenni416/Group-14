import { Check, GitBranch } from 'lucide-react';
import { useState } from 'react';
import { Badge, Button, Card, Input } from '@/components/ui';
import { NegotiateDialog } from '@/components/domain/NegotiateDialog';
import { useDisclosure } from '@/hooks/useDisclosure';
import { useTaskActions } from '@/hooks/useTaskActions';
import { mention } from '@/lib/format';
import type { Member, Task } from '@/types';

const Hint = ({ children }: { children: React.ReactNode }) => <span className="text-sm text-gray-500">{children}</span>;

/** 進行中、審查中、完成的狀態由 GitHub 決定，這裡只說明規則，沒有手動操作 */
const GithubHint = ({ children }: { children: React.ReactNode }) => (
  <span className="inline-flex items-center gap-2 text-sm text-gray-500">
    <GitBranch className="h-4 w-4 shrink-0 text-gray-400" strokeWidth={1.75} aria-hidden />
    {children}
  </span>
);

/** 依任務狀態與目前身分顯示可執行的操作 */
export function TaskActionBar({ task, userId, members }: { task: Task; userId: string; members: Map<string, Member> }) {
  const actions = useTaskActions();
  const negotiate = useDisclosure();
  const [note, setNote] = useState('');
  const owner = task.assigneeId === userId;
  const name = (id: string | null) => mention(members.get(id ?? '')?.name);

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
      content = <GithubHint>在這個任務的 branch 推上第一個 commit，狀態就會變成 In Progress</GithubHint>;
      break;
    case 'IN_PROGRESS':
      content = (
        <GithubHint>{name(task.assigneeId)} 開發中。開 PR 後狀態會變成 In Review</GithubHint>
      );
      break;
    case 'IN_REVIEW':
      content = <GithubHint>PR 審查在 GitHub 進行；PR 合併到預設 branch 後，狀態會變成 Done</GithubHint>;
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
      content = (
        <Badge tone="sky" dot>
          PR 已合併，任務完成
        </Badge>
      );
      break;
  }

  return (
    <Card className="flex flex-wrap items-center gap-3 p-4">
      {content}
      <NegotiateDialog task={task} open={negotiate.isOpen} onClose={negotiate.close} />
    </Card>
  );
}
