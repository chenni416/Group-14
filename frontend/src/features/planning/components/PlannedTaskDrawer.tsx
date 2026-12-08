import { Hourglass, Plus, Send, Trash2, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Avatar, Badge, Button, Callout, ConfirmDialog, Drawer, Input, Label, SegmentedControl, Select } from '@/components/ui';
import { STORY_POINT_OPTIONS } from '@/lib/constants';
import { sum } from '@/lib/format';
import { REVIEWER_LABELS, capOf, carryLoad, policyToReviewer, reviewerSummary, reviewerToPolicy } from '@/lib/planning';
import { EDITABLE_PLAN_STATES, type Member, type ReviewerAssignment, type ReviewerMode, type Sprint, type Task, type TaskState } from '@/types';
import { usePlanningMutations } from '../hooks/usePlanning';
import { LANES, laneOf } from '../lanes';

/** Sprint 啟動前可以刪除的狀態（與後端 task_edit_flow.REMOVABLE_STATES 相同） */
const REMOVABLE_STATES: TaskState[] = [...EDITABLE_PLAN_STATES, 'PENDING_MEMBER', 'ASSIGNED', 'DEFERRED'];

interface Props {
  task: Task | null;
  /** 本 Sprint 所有已送出的任務，用來計算各成員負載 */
  sprintTasks: Task[];
  /** 上輪帶入的任務：負載要算入，相依也可能指向它們 */
  carryTasks: Task[];
  sprint: Sprint;
  members: Member[];
  onClose: () => void;
}

const Field = ({ label, children }: { label: string; children: React.ReactNode }) => (
  <section>
    <Label>{label}</Label>
    {children}
  </section>
);

interface FormState {
  title: string;
  storyPoints: number;
  acceptanceCriteria: string[];
  assigneeId: string;
  reviewer: ReviewerAssignment;
}

const toForm = (t: Task): FormState => ({
  title: t.title,
  storyPoints: t.storyPoints,
  acceptanceCriteria: [...t.acceptanceCriteria],
  assigneeId: t.assigneeId,
  reviewer: policyToReviewer(t.policy),
});

/**
 * 已送出任務的完整內容。
 * 待確認／已接受為唯讀；協商退回時開放編輯並「儲存並重新發送通知」，任務回到待確認。
 */
export function PlannedTaskDrawer({ task, sprintTasks, carryTasks, sprint, members, onClose }: Props) {
  const { revise, removeTask } = usePlanningMutations();
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [form, setForm] = useState<FormState | null>(task ? toForm(task) : null);
  const [newAc, setNewAc] = useState('');
  const memberMap = new Map(members.map((m) => [m.id, m]));

  useEffect(() => {
    setForm(task ? toForm(task) : null);
    setNewAc('');
    setConfirmRemove(false);
  }, [task]);

  if (!task || !form) return null;

  const editable = task.state === 'RETURNED';
  // Sprint 啟動前都可以刪除（含成員已接受的）；啟動後只能延後
  const removable = sprint.status === 'planning' && REMOVABLE_STATES.includes(task.state);
  const lane = LANES.find((l) => l.key === laneOf(task.state));
  const leaderId = members.find((m) => m.role === 'Leader')?.id;
  // 負載不含這張任務本身（含上輪帶入任務），選單中加上這張的點數；上限為本輪 Capacity
  const carried = carryLoad(members, carryTasks);
  const loadOf = (id: string) =>
    sum(sprintTasks.filter((t) => t.assigneeId === id && t.id !== task.id).map((t) => t.storyPoints)) + (carried[id] ?? 0);
  const titleOf = new Map([...sprintTasks, ...carryTasks].map((t) => [t.id, t.title]));
  const waitFor = task.dependsOn.filter((d) => titleOf.has(d.id));
  const unlocks = sprintTasks.filter((t) => t.dependsOn.some((d) => d.id === task.id));
  const set = (patch: Partial<FormState>) => setForm((f) => (f ? { ...f, ...patch } : f));
  const addAc = () => {
    if (!newAc.trim()) return;
    set({ acceptanceCriteria: [...form.acceptanceCriteria, newAc.trim()] });
    setNewAc('');
  };
  // 樂觀更新：按下去畫面就已經是修改後的內容與「待確認」，直接關閉；失敗時畫面還原並顯示錯誤
  const save = () => {
    revise.mutate(
      {
        id: task.id,
        input: {
          title: form.title,
          storyPoints: form.storyPoints,
          acceptanceCriteria: form.acceptanceCriteria.map((a) => a.trim()).filter(Boolean),
          assigneeId: form.assigneeId,
          policy: reviewerToPolicy(form.reviewer),
        },
      },
    );
    onClose();
  };

  // 送出後會直接關閉，先在前端擋下後端一定會拒絕的內容，避免修改內容白打
  const formProblem = !form.title.trim()
    ? '請輸入任務標題'
    : !form.acceptanceCriteria.some((a) => a.trim())
      ? '至少需要一條驗收條件'
      : '';
  const assignee = memberMap.get(task.assigneeId);

  return (
    <Drawer
      open
      onClose={onClose}
      eyebrow={
        <>
          <span className="font-mono text-gray-500">{task.id}</span>
          {lane && (
            <Badge tone={lane.tone} dot>
              {lane.label}
            </Badge>
          )}
          {task.epic && <span className="text-gray-500">{task.epic}</span>}
        </>
      }
      title={editable ? '編輯與重新派工' : task.title}
      footer={
        <>
          {removable && (
            <Button variant="ghost" className="mr-auto" onClick={() => setConfirmRemove(true)}>
              <Trash2 className="h-4 w-4" strokeWidth={1.75} />
              刪除任務
            </Button>
          )}
          {editable ? (
            <>
              <Button onClick={onClose}>取消</Button>
              <Button variant="primary" disabled={!!formProblem} title={formProblem || undefined} onClick={save}>
                <Send className="h-4 w-4" strokeWidth={1.75} />
                儲存並重新發送通知
              </Button>
            </>
          ) : (
            <Button onClick={onClose}>關閉</Button>
          )}
        </>
      }
    >
      <div className="space-y-5">
        {editable && task.negotiation && (
          <Callout tone="danger" title={`${memberMap.get(task.negotiation.byId)?.name ?? '成員'} 的協商備註`}>
            {task.negotiation.reason}
            {task.negotiation.suggestId && `（建議改由 ${memberMap.get(task.negotiation.suggestId)?.name} 處理）`}
          </Callout>
        )}

        {editable && (
          <Field label="任務標題">
            <Input value={form.title} aria-label="任務標題" onChange={(e) => set({ title: e.target.value })} />
          </Field>
        )}

        <Field label="分支命名">
          <code className="block truncate rounded-xl bg-gray-50 px-3 py-2.5 font-mono text-xs text-gray-800">{task.branch}</code>
        </Field>

        <div className="grid gap-5 sm:grid-cols-[120px_1fr]">
          <Field label="評估點數">
            {editable ? (
              <Select aria-label="評估點數" value={form.storyPoints} onChange={(e) => set({ storyPoints: Number(e.target.value) })}>
                {STORY_POINT_OPTIONS.map((v) => (
                  <option key={v} value={v}>
                    {v} SP
                  </option>
                ))}
              </Select>
            ) : (
              <p className="text-sm font-semibold tabular-nums text-gray-900">{task.storyPoints} SP</p>
            )}
          </Field>
          <Field label="指派負責人">
            {editable ? (
              <Select aria-label="指派負責人" value={form.assigneeId} onChange={(e) => set({ assigneeId: e.target.value })}>
                {members.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name} · {loadOf(m.id) + form.storyPoints}/{capOf(sprint, m)} SP
                  </option>
                ))}
              </Select>
            ) : (
              <p className="flex items-center gap-2 text-sm text-gray-900">
                <Avatar member={assignee} size="xs" />
                {assignee?.name ?? '—'}
              </p>
            )}
          </Field>
        </div>

        <Field label="驗收條件">
          <ol className="space-y-1.5">
            {form.acceptanceCriteria.map((ac, i) => (
              <li key={i} className="flex items-center gap-2">
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-gray-100 text-[11px] tabular-nums text-gray-600">
                  {i + 1}
                </span>
                {editable ? (
                  <>
                    <input
                      value={ac}
                      aria-label={`驗收條件 ${i + 1}`}
                      onChange={(e) =>
                        set({ acceptanceCriteria: form.acceptanceCriteria.map((x, k) => (k === i ? e.target.value : x)) })
                      }
                      className="min-w-0 flex-1 rounded-lg border border-transparent px-2 py-1 text-sm text-gray-700 transition-colors duration-150 hover:border-gray-200 focus:border-gray-900 focus:outline-none"
                    />
                    <button
                      type="button"
                      aria-label={`刪除驗收條件 ${i + 1}`}
                      onClick={() => set({ acceptanceCriteria: form.acceptanceCriteria.filter((_, k) => k !== i) })}
                      className="flex h-6 w-6 items-center justify-center rounded-full text-gray-400 transition-colors duration-150 hover:bg-gray-100 hover:text-gray-900"
                    >
                      <X className="h-3.5 w-3.5" strokeWidth={1.75} />
                    </button>
                  </>
                ) : (
                  <span className="text-sm text-gray-700">{ac}</span>
                )}
              </li>
            ))}
          </ol>
          {editable && (
            <div className="mt-2 flex items-center gap-2">
              <Plus className="ml-1 h-4 w-4 shrink-0 text-gray-400" strokeWidth={1.75} />
              <input
                value={newAc}
                onChange={(e) => setNewAc(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && (e.preventDefault(), addAc())}
                onBlur={addAc}
                placeholder="新增驗收條件後按 Enter"
                aria-label="新增驗收條件"
                className="min-w-0 flex-1 rounded-lg border border-dashed border-gray-200 px-2 py-1.5 text-sm placeholder:text-gray-400 focus:border-gray-900 focus:outline-none"
              />
            </div>
          )}
        </Field>

        {(waitFor.length > 0 || unlocks.length > 0) && (
          <Field label="相依與排序">
            <div className="space-y-2 text-sm">
              {waitFor.map((d) => (
                <p key={d.id} className="flex gap-2 rounded-xl bg-gray-50 px-3 py-2">
                  <Hourglass className="mt-0.5 h-3.5 w-3.5 shrink-0 text-gray-400" strokeWidth={1.75} />
                  <span>
                    等 <span className="font-mono text-xs text-gray-500">{d.id}</span> {titleOf.get(d.id)} 完成後接續
                    <span className="block text-xs text-gray-500">{d.reason}</span>
                  </span>
                </p>
              ))}
              {unlocks.length > 0 && (
                <p className="text-xs text-gray-500">
                  完成後才能接續：{unlocks.map((t) => `${t.id} ${t.title}`).join('、')}
                </p>
              )}
            </div>
          </Field>
        )}

        <Field label="審查人員">
          {editable ? (
            <>
              <SegmentedControl<ReviewerMode>
                size="sm"
                aria-label="審查方式"
                value={form.reviewer.mode}
                onChange={(mode) => set({ reviewer: { mode, memberId: mode === 'member' ? form.reviewer.memberId : null } })}
                options={(Object.keys(REVIEWER_LABELS) as ReviewerMode[]).map((m) => ({ value: m, label: REVIEWER_LABELS[m] }))}
              />
              {form.reviewer.mode === 'member' && (
                <Select
                  aria-label="指定審查成員"
                  className="mt-2"
                  value={form.reviewer.memberId ?? ''}
                  onChange={(e) => set({ reviewer: { mode: 'member', memberId: e.target.value || null } })}
                >
                  <option value="">選擇審查成員</option>
                  {members
                    .filter((m) => m.id !== form.assigneeId && m.id !== leaderId)
                    .map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name} · {m.title}
                      </option>
                    ))}
                </Select>
              )}
            </>
          ) : (
            <p className="text-sm text-gray-900">{reviewerSummary(policyToReviewer(task.policy), memberMap)}</p>
          )}
        </Field>

        {task.description && (
          <Field label="技術分析">
            <p className="text-sm leading-relaxed text-gray-600">{task.description}</p>
          </Field>
        )}
      </div>
      {/* 刪除前確認（對話框疊在抽屜上方） */}
      <ConfirmDialog
        open={confirmRemove}
        onClose={() => setConfirmRemove(false)}
        loading={removeTask.isPending}
        onConfirm={() =>
          removeTask.mutate(task.id, {
            onSuccess: () => {
              setConfirmRemove(false);
              onClose();
            },
          })
        }
        title={`刪除 ${task.id}？`}
        description={`「${task.title}」會從這個 Sprint 刪除，無法復原。${
          assignee && task.state !== 'RETURNED' ? `已發送給 ${assignee.name} 的派工通知會一併撤回，並通知他不用再處理。` : ''
        }`}
        confirmLabel="刪除"
      />
    </Drawer>
  );
}
