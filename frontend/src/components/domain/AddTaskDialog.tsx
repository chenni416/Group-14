import { useEffect, useId, useState } from 'react';
import { Button, Callout, Field, Input, Modal, Select, Textarea } from '@/components/ui';
import { useApiMutation } from '@/hooks/useApiMutation';
import { DOMAIN_KEYS, DOMAINS, STORY_POINT_OPTIONS } from '@/lib/constants';
import { isLead } from '@/lib/permissions';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import type { Domain, Member, Sprint } from '@/types';

interface Props {
  open: boolean;
  onClose: () => void;
  sprint: Sprint;
  members: Member[];
  me: Member;
}

/**
 * 手動新增任務（Active Board、Sprint 規劃的派工追蹤）。
 * 所有成員都可以新增；成員只能指派給自己，Leader 可以指派給任何人。不經過負責人確認：
 * 進行中的 Sprint 直接進 To Do，規劃中的 Sprint 直接算已接受，啟動時一起進 To Do。
 */
export function AddTaskDialog({ open, onClose, sprint, members, me }: Props) {
  const lead = isLead(me);
  const id = useId();
  const [title, setTitle] = useState('');
  const [assigneeId, setAssigneeId] = useState(me.id);
  const [points, setPoints] = useState(2);
  const [domain, setDomain] = useState<Domain>(me.domain);
  const [criteria, setCriteria] = useState('');

  // 每次打開都從空白開始，負責人預設是自己
  useEffect(() => {
    if (!open) return;
    setTitle('');
    setAssigneeId(me.id);
    setPoints(2);
    setDomain(me.domain);
    setCriteria('');
  }, [open, me.id, me.domain]);

  const add = useApiMutation({
    mutationFn: () =>
      api.sprints.addTask(sprint.id, {
        title,
        domain,
        storyPoints: points,
        assigneeId,
        acceptanceCriteria: criteria.split('\n'),
        description: '',
      }),
    waitForRefetch: false,
    onSuccess: (t) => {
      toast(`已新增 ${t.id}「${t.title}」`);
      onClose();
    },
  });

  const active = sprint.status === 'active';
  const forOther = assigneeId !== me.id;

  return (
    <Modal open={open} onClose={onClose} title="新增任務" description={`加到 ${sprint.name}`}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (title.trim() && !add.isPending) add.mutate();
        }}
      >
        <Field label="標題" htmlFor={`${id}-title`}>
          <Input id={`${id}-title`} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="例如：補上登入失敗的錯誤訊息" autoFocus />
        </Field>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="負責人" htmlFor={`${id}-assignee`}>
            {/* 成員只能加給自己 */}
            <Select id={`${id}-assignee`} value={assigneeId} onChange={(e) => setAssigneeId(e.target.value)} disabled={!lead}>
              {(lead ? members : [me]).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.id === me.id ? `${m.name}（我）` : m.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="點數" htmlFor={`${id}-points`}>
            <Select id={`${id}-points`} value={points} onChange={(e) => setPoints(Number(e.target.value))}>
              {STORY_POINT_OPTIONS.map((p) => (
                <option key={p} value={p}>
                  {p} SP
                </option>
              ))}
            </Select>
          </Field>
          <Field label="領域" htmlFor={`${id}-domain`}>
            <Select id={`${id}-domain`} value={domain} onChange={(e) => setDomain(e.target.value as Domain)}>
              {DOMAIN_KEYS.map((d) => (
                <option key={d} value={d}>
                  {DOMAINS[d].label}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <Field label="驗收條件（選填，一行一條）" htmlFor={`${id}-criteria`}>
          <Textarea
            id={`${id}-criteria`}
            rows={3}
            value={criteria}
            onChange={(e) => setCriteria(e.target.value)}
            placeholder="留空的話，會依領域帶入預設的驗收條件"
          />
        </Field>
        <Callout>
          {active ? '新增後直接放進看板的 To Do，不需要負責人確認。' : '新增後直接算已接受，啟動 Sprint 時一起進 To Do。'}
          {forOther && ' 負責人會收到通知。'}
        </Callout>
        <div className="flex justify-end gap-2">
          <Button type="button" onClick={onClose}>
            取消
          </Button>
          <Button type="submit" variant="primary" loading={add.isPending} disabled={!title.trim()}>
            新增
          </Button>
        </div>
      </form>
    </Modal>
  );
}
