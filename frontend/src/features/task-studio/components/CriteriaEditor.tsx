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
 * 修改驗收條件的對話框。任何成員的修改都會立刻生效，不需要 Leader 同意。
 * 原因可以不填，但建議簡短說明：會留在修改紀錄裡（誰、何時、改了什麼），也會通知負責人
 */
export function CriteriaChangeDialog({ task, target, onClose }: { task: Task; target: EditTarget | null; onClose: () => void }) {
  const { propose } = useCriteriaActions(task.id);
  const current = target && target.index != null ? (task.acceptanceCriteria[target.index] ?? '') : '';
  const [text, setText] = useState('');
  const [reason, setReason] = useState('');
  if (!target) return null;
  const needsText = target.op !== 'remove';
  const value = text || (target.op === 'replace' ? current : '');
  const ready = (!needsText || value.trim().length >= 2) && !(target.op === 'replace' && value.trim() === current);
  // 送出鍵為什麼是灰的：直接說缺什麼，不要讓使用者自己猜
  const why =
    needsText && value.trim().length < 2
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
    <Modal open onClose={close} title={TITLE[target.op]} className="max-w-lg">
      <Callout tone="warning" className="mb-4">
        修改會立刻生效，並通知負責人，修改紀錄會記下是你改的。只有被改的這一條會重置 AI 判斷，其他條件保留。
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
      <Field label="為什麼要改（選填）" htmlFor="criteria-reason" className="mt-3">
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
          修改
        </Button>
      </div>
    </Modal>
  );
}

const STATUS: Record<CriteriaChange['status'], { label: string; tone: 'sky' | 'orange' | 'neutral' }> = {
  applied: { label: '已生效', tone: 'sky' },
  // 舊資料裡可能還有「建議」：不再有核准流程，只照實顯示當時的狀態
  pending: { label: '舊的建議（未處理）', tone: 'orange' },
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

/** 修改紀錄：誰、什麼時候、改了什麼、為什麼；所有成員都看得到，用來追蹤驗收條件是誰改的 */
export function CriteriaHistory({ changes, memberMap }: { changes: CriteriaChange[]; memberMap: Map<string, Member> }) {
  if (!changes.length) return null;
  return (
    <Card className="p-5">
      <details open>
        <summary className="cursor-pointer text-sm font-medium text-gray-700">驗收條件的修改紀錄（{changes.length}）</summary>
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
              {c.reason && <p className="mt-1 text-xs text-gray-600">原因：{c.reason}</p>}
              {c.status === 'declined' && c.decidedNote && <p className="mt-1 text-xs text-gray-600">婉拒說明：{c.decidedNote}</p>}
            </li>
          ))}
        </ul>
      </details>
    </Card>
  );
}
