import { useMutation } from '@tanstack/react-query';
import { ExternalLink } from 'lucide-react';
import { useEffect, useId, useState } from 'react';
import { Badge, Button, Callout, Field, Input, Modal, Select, Textarea } from '@/components/ui';
import { useApiMutation } from '@/hooks/useApiMutation';
import { DOMAIN_KEYS, DOMAINS, STORY_POINT_OPTIONS } from '@/lib/constants';
import { TASK_OVERLAP_RELATION } from '@/lib/branchCheck';
import { friendlyError } from '@/lib/errors';
import { isLead } from '@/lib/permissions';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import { TASK_STATES } from '@/lib/constants';
import { ApiError, type AddSprintTaskInput, type Domain, type Member, type PrerequisiteSuggestion, type Sprint, type TaskOverlapFinding } from '@/types';

/** 後端對「自訂 branch」的拒絕（格式不對、已被使用、長得像別的任務編號）：顯示在 branch 欄位下面，不用大紅框 */
function branchProblem(err: unknown): string | null {
  return err instanceof ApiError && (err.code === 'VALIDATION_ERROR' || err.code === 'CONFLICT') && /branch/i.test(err.message) ? err.message : null;
}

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
 *
 * 按「新增」時先請 AI 比對本 Sprint 其他任務：發現可能重複、重疊或衝突時列出來，由新增的人決定「仍要新增」或「回去修改」；
 * 檢查失敗或沒有執行都不會擋住新增。AI 只提醒，不會修改任何人的任務。
 * 已經有自己的 branch 時可以填實際的名稱，系統就用它追蹤；不會更改 GitHub 上的任何 branch。
 * 填了 branch 時，檢查會一併讀取 branch 的 commit，由 AI 草擬驗收條件：沒有重複、沒有前置任務建議時直接加進新任務（標示「AI 新增」），
 * 否則列在提醒畫面（預設勾選，可以取消）。讀不到 branch 或 AI 不能用，只會註明，不會擋住新增。
 */

/** 新增時帶給 add 的資料：AI 草擬的驗收條件、所選前置任務、是否為自動新增、沒辦法草擬時的說明 */
interface AddExtras {
  ai: string[];
  depends: string[];
  auto: boolean;
  note: string;
}

const NO_EXTRAS: AddExtras = { ai: [], depends: [], auto: false, note: '' };

/** 去掉空白與重複，並排除使用者自己已經寫的條件 */
function cleanSuggested(suggested: string[] | undefined, own: string[]): string[] {
  const seen = new Set(own);
  const out: string[] = [];
  for (const raw of suggested ?? []) {
    const c = raw.trim();
    if (c && !seen.has(c)) {
      seen.add(c);
      out.push(c);
    }
  }
  return out;
}
export function AddTaskDialog({ open, onClose, sprint, members, me }: Props) {
  const lead = isLead(me);
  const id = useId();
  const [title, setTitle] = useState('');
  const [assigneeId, setAssigneeId] = useState(me.id);
  const [points, setPoints] = useState(2);
  const [domain, setDomain] = useState<Domain>(me.domain);
  const [criteria, setCriteria] = useState('');
  const [branch, setBranch] = useState('');
  // form：填寫中；checking：AI 正在比對；review：AI 發現可能重疊的任務，等使用者決定
  const [phase, setPhase] = useState<'form' | 'checking' | 'review'>('form');
  const [findings, setFindings] = useState<TaskOverlapFinding[]>([]);
  const [summary, setSummary] = useState('');
  const [checkNote, setCheckNote] = useState('');
  // AI 建議先完成的任務；picked 是使用者勾選要加入為前置任務的（預設都不勾）
  const [prerequisites, setPrerequisites] = useState<PrerequisiteSuggestion[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  // 填了 branch 時 AI 依 branch 草擬的驗收條件；pickedCriteria 是還勾著、會一起新增的（預設全部勾選）
  const [branchCriteria, setBranchCriteria] = useState<string[]>([]);
  const [pickedCriteria, setPickedCriteria] = useState<string[]>([]);
  const [branchNote, setBranchNote] = useState('');

  // 每次打開都從空白開始，負責人預設是自己
  useEffect(() => {
    if (!open) return;
    setTitle('');
    setAssigneeId(me.id);
    setPoints(2);
    setDomain(me.domain);
    setCriteria('');
    setBranch('');
    setPhase('form');
    setFindings([]);
    setSummary('');
    setCheckNote('');
    setPrerequisites([]);
    setPicked([]);
    setBranchCriteria([]);
    setPickedCriteria([]);
    setBranchNote('');
  }, [open, me.id, me.domain]);

  const input = (): AddSprintTaskInput => ({
    title,
    domain,
    storyPoints: points,
    assigneeId,
    acceptanceCriteria: criteria.split('\n'),
    description: '',
    ...(branch.trim() ? { branch: branch.trim() } : {}),
  });

  const ownCriteria = () => criteria.split('\n').map((c) => c.trim()).filter(Boolean);

  const add = useApiMutation({
    mutationFn: (extras: AddExtras) => {
      // 有 AI 草擬的條件：使用者自己寫的 + AI 的（使用者沒寫時只送 AI 的，不讓預設條件補進來），並標出哪幾條是 AI 的
      const body: AddSprintTaskInput = extras.ai.length
        ? { ...input(), acceptanceCriteria: [...ownCriteria(), ...extras.ai], aiAddedCriteria: extras.ai }
        : input();
      return api.sprints.addTask(sprint.id, { ...body, ...(extras.depends.length ? { dependsOn: extras.depends } : {}) });
    },
    waitForRefetch: false,
    onSuccess: (t, v) => {
      const base = `已新增 ${t.id}「${t.title}」`;
      if (v.ai.length) toast(v.auto ? `已依 branch 自動新增 ${v.ai.length} 條驗收條件（AI 新增）` : `${base}，含 ${v.ai.length} 條依 branch 草擬的驗收條件（AI 新增）`);
      else toast(v.note ? `${base}。${v.note}` : base);
      onClose();
    },
  });

  // 新增前的重複檢查：失敗不會擋住新增（不顯示錯誤提示，只在畫面上註明）
  const check = useMutation({ mutationFn: () => api.sprints.checkNewTask(sprint.id, input()) });

  async function submit() {
    // 檢查中、新增中、或正在看 AI 的提醒時，Enter 不會再送一次（避免重複新增）
    if (!title.trim() || add.isPending || phase !== 'form') return;
    add.reset();
    setCheckNote('');
    setPhase('checking');
    let extras = NO_EXTRAS;
    try {
      const result = await check.mutateAsync();
      const suggestions = result.checked ? (result.suggestedPrerequisites ?? []) : [];
      const found = result.checked ? result.findings : [];
      // 只有填了 branch 才會採用 AI 依 branch 草擬的條件（和使用者自己寫的重複的會去掉）
      const drafted = branch.trim() ? cleanSuggested(result.suggestedCriteria, ownCriteria()) : [];
      const note = branch.trim() && drafted.length === 0 ? (result.branchNote ?? '') : '';
      if (found.length > 0 || suggestions.length > 0) {
        setFindings(found);
        setPrerequisites(suggestions);
        setPicked([]);
        setSummary(result.summary);
        setBranchCriteria(drafted);
        setPickedCriteria(drafted);
        setBranchNote(note);
        setPhase('review');
        return;
      }
      // 沒有需要使用者決定的提醒：有草擬的驗收條件就直接加進去
      extras = { ai: drafted, depends: [], auto: drafted.length > 0, note };
    } catch {
      setCheckNote('AI 檢查暫時無法使用，沒有檢查就直接新增。');
    }
    setPhase('form');
    add.mutate(extras);
  }

  const busy = phase === 'checking' || add.isPending;
  const branchError = add.isError ? branchProblem(add.error) : null;
  const duplicated = add.error instanceof ApiError && add.error.code === 'DUPLICATE_TASK';
  const active = sprint.status === 'active';
  const forOther = assigneeId !== me.id;

  return (
    <Modal open={open} onClose={onClose} title="新增任務" description={`加到 ${sprint.name}`}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <Field label="標題" htmlFor={`${id}-title`}>
          <Input
            id={`${id}-title`}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="例如：補上登入失敗的錯誤訊息"
            autoFocus
            disabled={phase === 'review'}
          />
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
        <Field label="branch 名稱（選填）" htmlFor={`${id}-branch`}>
          <Input
            id={`${id}-branch`}
            value={branch}
            onChange={(e) => setBranch(e.target.value)}
            placeholder="例如：feat/login-error-message"
            className="font-mono"
            disabled={phase === 'review'}
            aria-invalid={branchError ? true : undefined}
          />
          {branchError && (
            <p className="mt-1 text-xs text-red-700" role="alert">
              {branchError}
            </p>
          )}
          <p className="mt-1 text-xs text-gray-500">
            已經開好自己的 branch 嗎？填實際的名稱，系統馬上用它追蹤這個任務的 commit 與 PR；沒有的話留空，會使用系統建議的名稱。不會更改 GitHub 上的任何 branch。
            填了 branch 時，按「新增」會讀取它的 commit，由 AI 自動草擬驗收條件並加進任務（標示「AI 新增」）；如果出現提醒畫面，你可以取消勾選不要的條件。
          </p>
        </Field>
        <Callout>
          {active
            ? '新增後會直接放進看板的 To Do，不需要負責人確認；之後狀態會依這個任務 branch 在 GitHub 上的 commit 與 PR 自動更新。'
            : '新增後直接算已接受，不需要負責人確認；啟動 Sprint 時一起進 To Do，之後狀態會依 GitHub 上的 commit 與 PR 自動更新。'}
          {forOther && ' 負責人會收到通知。'}
        </Callout>
        {phase === 'checking' && (
          <p className="text-sm text-gray-600" role="status" aria-live="polite">
            {branch.trim() ? 'AI 正在檢查是否和其他任務重複，並讀取 branch 的 commit 草擬驗收條件…' : 'AI 正在檢查是否和其他任務重複…'}
          </p>
        )}
        {checkNote && (
          <p className="text-xs text-gray-500" role="status">
            {checkNote}
          </p>
        )}
        {phase === 'review' && findings.length > 0 && (
          <Callout tone="ai" title="AI 發現可能重複或重疊的任務">
            <p className="mb-2">{summary || '新任務和下面的任務可能有關，建議先和負責人確認分工。'}</p>
            <ul className="space-y-2">
              {findings.map((f) => {
                const rel = TASK_OVERLAP_RELATION[f.relation];
                const Icon = rel.icon;
                const owner = members.find((m) => m.id === f.assigneeId)?.name;
                return (
                  <li key={f.taskId} className="rounded-xl bg-white/70 p-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={rel.tone}>
                        <Icon className="h-3 w-3" strokeWidth={2} aria-hidden />
                        {rel.label}
                      </Badge>
                      <a
                        href={`${window.location.pathname}?task=${encodeURIComponent(f.taskId)}`}
                        target="_blank"
                        rel="noreferrer"
                        aria-label={`在新分頁開啟 ${f.taskId}`}
                        className="inline-flex items-center gap-1 font-mono text-xs text-violet-700 underline-offset-2 hover:underline"
                      >
                        {f.taskId}
                        <ExternalLink className="h-3 w-3" strokeWidth={1.75} aria-hidden />
                      </a>
                      <span className="text-gray-800">{f.title}</span>
                      {owner && <span className="text-xs text-gray-500">負責人：{owner}</span>}
                    </div>
                    <p className="mt-1 text-xs leading-5 text-gray-600">{f.reason}</p>
                  </li>
                );
              })}
            </ul>
            <p className="mt-2 text-xs text-gray-500">AI 只會提醒，不會修改任何人的任務；要不要新增由你決定。</p>
          </Callout>
        )}
        {phase === 'review' && prerequisites.length > 0 && (
          <Callout tone="ai" title="AI 建議先完成的任務">
            <p className="mb-2">新任務可能要等下面的任務先完成。勾選的會列為這個任務的前置任務（顯示在「依賴與平行」）；不勾也可以直接新增。</p>
            <ul className="space-y-2">
              {prerequisites.map((p) => {
                const owner = members.find((m) => m.id === p.assigneeId)?.name;
                const stateLabel = TASK_STATES[p.state as keyof typeof TASK_STATES]?.label ?? p.state;
                const checked = picked.includes(p.taskId);
                return (
                  <li key={p.taskId} className="rounded-xl bg-white/70 p-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <label className="inline-flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => setPicked(checked ? picked.filter((x) => x !== p.taskId) : [...picked, p.taskId])}
                          aria-label={`列 ${p.taskId} 為前置任務`}
                          className="h-4 w-4 rounded border-gray-300 accent-neutral-900"
                        />
                        <span className="text-gray-800">{p.title}</span>
                      </label>
                      <a
                        href={`${window.location.pathname}?task=${encodeURIComponent(p.taskId)}`}
                        target="_blank"
                        rel="noreferrer"
                        aria-label={`在新分頁開啟 ${p.taskId}`}
                        className="inline-flex items-center gap-1 font-mono text-xs text-violet-700 underline-offset-2 hover:underline"
                      >
                        {p.taskId}
                        <ExternalLink className="h-3 w-3" strokeWidth={1.75} aria-hidden />
                      </a>
                      <Badge>{stateLabel}</Badge>
                      {owner && <span className="text-xs text-gray-500">負責人：{owner}</span>}
                    </div>
                    <p className="mt-1 text-xs leading-5 text-gray-600">{p.reason}</p>
                  </li>
                );
              })}
            </ul>
            <p className="mt-2 text-xs text-gray-500">AI 只會建議，不會修改任何人的任務；前置任務只記在你新增的這個任務上。</p>
          </Callout>
        )}
        {phase === 'review' && branchCriteria.length > 0 && (
          <Callout tone="ai" title="依 branch 草擬的驗收條件">
            <p className="mb-2">AI 讀了 branch 的 commit 草擬下面的驗收條件，勾選的會一起加進新任務（標示「AI 新增」）；不要的請取消勾選。</p>
            <ul className="space-y-1.5">
              {branchCriteria.map((c) => {
                const on = pickedCriteria.includes(c);
                return (
                  <li key={c} className="rounded-xl bg-white/70 p-2.5">
                    <label className="flex items-start gap-2">
                      <input
                        type="checkbox"
                        checked={on}
                        onChange={() => setPickedCriteria(on ? pickedCriteria.filter((x) => x !== c) : [...pickedCriteria, c])}
                        aria-label={`加入驗收條件：${c}`}
                        className="mt-1 h-4 w-4 shrink-0 rounded border-gray-300 accent-neutral-900"
                      />
                      <span className="text-gray-800">{c}</span>
                    </label>
                  </li>
                );
              })}
            </ul>
            <p className="mt-2 text-xs text-gray-500">AI 只會替這個新任務草擬條件，不會修改任何人的任務；branch 名稱也不會被更改。</p>
          </Callout>
        )}
        {phase === 'review' && branchCriteria.length === 0 && branchNote && (
          <p className="text-xs text-gray-500" role="status">
            {branchNote}
          </p>
        )}
        {duplicated && (
          <Callout tone="warning" title="已經新增過了">
            剛剛已經新增過同名的任務。請到看板確認；如果真的要再加一個，請把標題改得不一樣，或過幾秒再新增。
          </Callout>
        )}
        {add.isError && phase !== 'checking' && !duplicated && !branchError && (
          <Callout tone="danger" title="新增沒有成功">
            {friendlyError(add.error).message}
            {friendlyError(add.error).hint && <span className="block text-xs">{friendlyError(add.error).hint}</span>}
          </Callout>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" onClick={onClose}>
            取消
          </Button>
          {phase === 'review' ? (
            <>
              <Button type="button" onClick={() => setPhase('form')}>
                回去修改
              </Button>
              <Button
                type="button"
                variant="primary"
                loading={add.isPending}
                disabled={add.isPending}
                onClick={() => add.mutate({ ai: pickedCriteria, depends: picked, auto: false, note: branchNote })}
              >
                {findings.length > 0 ? '仍要新增' : prerequisites.length > 0 ? '新增（含所選前置任務）' : '新增'}
              </Button>
            </>
          ) : (
            <Button type="submit" variant="primary" loading={busy} disabled={!title.trim()}>
              新增
            </Button>
          )}
        </div>
      </form>
    </Modal>
  );
}
