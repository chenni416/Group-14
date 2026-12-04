import { useState } from 'react';
import { Badge, Button, Callout, Card, Field, Input, Modal, Textarea } from '@/components/ui';
import { useCriteriaActions } from '@/hooks/useCollab';
import { mention, relativeTime } from '@/lib/format';
import type { CriteriaChange, CriteriaOp, Member, Task } from '@/types';

/** 要改哪一條、怎麼改：index 為 null 代表新增 */
export interface EditTarget {
  op: CriteriaOp;
  index: number | null;
}

const TITLE: Record<CriteriaOp, string> = { replace: '修改這條驗收條件', add: '新增驗收條件', remove: '刪除這條驗收條件' };

/**
 * 修改驗收條件的對話框。Leader 的修改會立刻生效；負責人與審查者送出的是「建議」，要等 Leader 決定。
 * 原因一定要寫：會留在修改紀錄裡，也會通知負責人與審查者
 */
export function CriteriaChangeDialog({ task, target, direct, onClose }: { task: Task; target: EditTarget | null; direct: boolean; onClose: () => void }) {
  const { propose } = useCriteriaActions(task.id);
  const current = target && target.index != null ? (task.acceptanceCriteria[target.index] ?? '') : '';
  const [text, setText] = useState('');
  const [reason, setReason] = useState('');
  if (!target) return null;
  const needsText = target.op !== 'remove';
  const value = text || (target.op === 'replace' ? current : '');
  const ready = reason.trim().length >= 2 && (!needsText || value.trim().length >= 2) && !(target.op === 'replace' && value.trim() === current);
  // 送出鍵為什麼是灰的：直接說缺什麼，不要讓使用者自己猜
  const why =
    reason.trim().length < 2
      ? '請寫明為什麼要改（至少 2 個字）'
      : needsText && value.trim().length < 2
        ? '驗收條件至少要 2 個字'
        : target.op === 'replace' && value.trim() === current
          ? '內容和原本一樣，沒有要修改的地方'
          : '';
  const close = () => {
    setText('');
    setReason('');
    onClose();
  };
  return (
    <Modal open onClose={close} title={direct ? TITLE[target.op] : `建議：${TITLE[target.op]}`} className="max-w-lg">
      <Callout tone={direct ? 'warning' : 'neutral'} className="mb-4">
        {direct
          ? '你是 Leader，修改會立刻生效，並通知負責人與審查者。只有被改的這一條會重置勾選與 AI 判斷，其他條件保留。審查中的核准會被清掉，要依新的條件重新審查。'
          : '這是建議，要等 Leader 接受才會生效，Leader 會收到通知。'}
      </Callout>
      {target.op !== 'add' && (
        <p className="mb-3 rounded-2xl bg-gray-50 px-3 py-2 text-sm text-gray-700">
          <span className="mr-1.5 text-xs text-gray-500">第 {(target.index ?? 0) + 1} 條</span>
          {current}
        </p>
      )}
      {needsText && (
        <Field label={target.op === 'add' ? '新的驗收條件' : '改成'} htmlFor="criteria-text">
          <Textarea id="criteria-text" rows={3} maxLength={200} value={value} onChange={(e) => setText(e.target.value)} placeholder="寫成可以判斷有沒有做到的一句話，例如「登入失敗時回傳 401」" />
        </Field>
      )}
      {needsText && <p className="mt-1 text-right text-[11px] tabular-nums text-gray-400">{value.length} / 200 字</p>}
      <Field label="為什麼要改（必填）" htmlFor="criteria-reason" className="mt-3">
        <Input id="criteria-reason" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="例如：實作時發現原本的做法行不通" />
      </Field>
      {!ready && why && (
        <p className="mt-3 text-xs text-gray-500" aria-live="polite">
          {why}
        </p>
      )}
      <div className="mt-5 flex justify-end gap-2">
        <Button onClick={close}>取消</Button>
        <Button
          variant="primary"
          loading={propose.isPending}
          disabled={!ready}
          onClick={() => propose.mutate({ op: target.op, position: target.index, text: value, reason }, { onSuccess: close })}
        >
          {direct ? '修改' : '送出建議'}
        </Button>
      </div>
    </Modal>
  );
}

const STATUS: Record<CriteriaChange['status'], { label: string; tone: 'sky' | 'orange' | 'neutral' }> = {
  applied: { label: '已生效', tone: 'sky' },
  pending: { label: '等 Leader 決定', tone: 'orange' },
  declined: { label: '已婉拒', tone: 'neutral' },
};

function ChangeLine({ change }: { change: CriteriaChange }) {
  const where = change.position != null ? `第 ${change.position + 1} 條` : '';
  if (change.op === 'add') return <p className="text-sm text-emerald-800">＋ {change.newText}</p>;
  if (change.op === 'remove')
    return (
      <p className="text-sm text-gray-500 line-through">
        {where}：{change.oldText}
      </p>
    );
  return (
    <p className="text-sm">
      <span className="text-gray-500 line-through">{change.oldText}</span>
      <span className="mx-1.5 text-gray-400">→</span>
      <span className="text-gray-900">{change.newText}</span>
    </p>
  );
}

/** 修改紀錄：誰、什麼時候、改了什麼、為什麼；Leader 可以在這裡接受或婉拒等待中的建議 */
export function CriteriaHistory({ taskId, changes, isLeader, memberMap }: { taskId: string; changes: CriteriaChange[]; isLeader: boolean; memberMap: Map<string, Member> }) {
  const { decide } = useCriteriaActions(taskId);
  const [declining, setDeclining] = useState<string | null>(null);
  const [note, setNote] = useState('');
  if (!changes.length) return null;
  const pending = changes.filter((c) => c.status === 'pending').length;
  return (
    <Card className="p-5">
      <details open={pending > 0 && isLeader}>
        <summary className="cursor-pointer text-sm font-medium text-gray-700">
          驗收條件的修改紀錄（{changes.length}）{pending > 0 && <Badge tone="orange">{pending} 個建議等待決定</Badge>}
        </summary>
        <ul className="mt-4 space-y-3">
          {changes.map((c) => (
            <li key={c.id} className="rounded-2xl border border-gray-100 p-3">
              <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-gray-500">
                <Badge tone={STATUS[c.status].tone}>{STATUS[c.status].label}{c.revision ? ` · 第 ${c.revision} 次修改` : ''}</Badge>
                <span>
                  {mention(memberMap.get(c.requestedBy)?.name)} {c.kind === 'suggestion' ? '建議' : '修改'}・{relativeTime(c.createdAt)}
                </span>
              </div>
              <ChangeLine change={c} />
              <p className="mt-1 text-xs text-gray-600">原因：{c.reason}</p>
              {c.status === 'declined' && c.decidedNote && <p className="mt-1 text-xs text-gray-600">婉拒說明：{c.decidedNote}</p>}
              {c.status === 'pending' && isLeader && (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  {declining === c.id ? (
                    <>
                      <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="婉拒的原因（選填）" aria-label="婉拒的原因" className="min-w-[180px] flex-1" />
                      <Button size="xs" loading={decide.isPending} onClick={() => decide.mutate({ changeId: c.id, accept: false, note }, { onSuccess: () => setDeclining(null) })}>
                        確認婉拒
                      </Button>
                      <Button size="xs" onClick={() => setDeclining(null)}>
                        取消
                      </Button>
                    </>
                  ) : (
                    <>
                      <Button size="xs" variant="primary" loading={decide.isPending} onClick={() => decide.mutate({ changeId: c.id, accept: true })}>
                        接受
                      </Button>
                      <Button size="xs" onClick={() => { setDeclining(c.id); setNote(''); }}>
                        婉拒
                      </Button>
                    </>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
      </details>
    </Card>
  );
}
