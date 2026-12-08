import { useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { useApiMutation } from '@/hooks/useApiMutation';
import { errorText } from '@/lib/errors';
import { applyCarry, patchAll, patchCache, replaceTask, resolveNotifications, updateTasks } from '@/lib/optimistic';
import { queryKeys } from '@/lib/queryKeys';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import type {
  BacklogDecision,
  BacklogItem,
  CreateTaskInput,
  GenerateDraftInput,
  GenerateTasksInput,
  PlanningDraft,
  ReviseTaskInput,
  SetCarryInput,
  Sprint,
  Task,
  UpdateSprintInput,
  UpdateTaskInput,
} from '@/types';
import { usePlanningStore } from '../store';

export const DECOMPOSE_KEY = ['planning', 'decompose'];
export const ANALYZE_KEY = ['planning', 'analyze'];

export function usePlanningMutations() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { loadDraft, appendTasks, setStage, reset } = usePlanningStore();

  /* ---- 規劃草稿（Planning Studio） ---- */
  const generate = useApiMutation({
    mutationFn: (input: GenerateDraftInput) => api.planning.generateDraft(input),
    invalidate: [['sprints']],
    onSuccess: (draft) => {
      loadDraft(draft);
      toast(`AI 切分出 ${draft.stories.length} 個 Story，請確認範疇與預估點數`);
    },
  });

  const generateTasks = useApiMutation({
    mutationKey: ['planning', 'generate-tasks'],
    mutationFn: (input: GenerateTasksInput) => api.planning.generateTasks(input),
    invalidate: [['sprints']],
    onSuccess: (tasks, input) => {
      appendTasks(tasks);
      setStage('tasks');
      toast(`已依 ${input.stories.length} 個 Story 拆解出 ${tasks.length} 張 Task，全部進入未指派`);
    },
  });

  // 派工後會跳到收件匣：後端確認成功就跳轉，任務與通知在背景重新抓取，不用等全部抓完
  const submit = useApiMutation({
    mutationFn: (draft: PlanningDraft) => api.planning.submitPlan(draft),
    waitForRefetch: false,
    onSuccess: ({ count }, draft) => {
      reset();
      toast(`已確認派工並通知成員（共 ${count} 張任務），進入確認與認領`);
      navigate('/inbox');
      // S-251：Leader 沒有填 Sprint Goal 時，請 AI 依剛核准的 Story 與 Task 產生一句（已填寫的不會呼叫）
      const sprint = qc.getQueryData<Sprint[]>(queryKeys.sprints)?.find((s) => s.id === draft.sprintId);
      if (sprint && !sprint.goal.trim()) {
        api.sprints
          .generateGoal(draft.sprintId)
          .then((s) => toast(`AI 已產生 Sprint Goal：${s.goal}`))
          .catch((err) => toast(`Sprint Goal 沒有產生成功：${errorText(err)}。可以到 Sprint 總覽重新產生或手動填寫`))
          .finally(() => void qc.invalidateQueries({ queryKey: queryKeys.sprints }));
      }
    },
  });

  // 協商退回後重新派工：按下去馬上顯示修改後的內容與「待確認」（和後端 task_negotiation.revise 相同），失敗時還原並提示
  const revise = useApiMutation({
    mutationFn: ({ id, input }: { id: string; input: ReviseTaskInput }) => api.tasks.revise(id, input),
    mutationKey: ['tasks', 'revise'],
    waitForRefetch: false,
    optimistic: ({ id, input }, qc) =>
      patchAll(
        patchCache<Task[]>(
          qc,
          queryKeys.tasks,
          updateTasks([id], (t) => ({
            ...t,
            ...input,
            title: input.title.trim(),
            edited: true,
            state: 'PENDING_MEMBER',
            negotiation: null,
            returnSnapshot: null,
          })),
        ),
        resolveNotifications(qc, id, ['returned']),
      ),
    onSuccess: (t) => {
      replaceTask(qc, t);
      toast(`已更新 ${t.id} 並重新發送通知，任務回到待確認`);
    },
  });

  const updateGoal = useApiMutation({
    mutationFn: ({ id, goal }: { id: number; goal: string }) => api.sprints.update(id, { goal }),
    invalidate: [['sprints']],
  });

  /* ---- ① 輸入 ---- */
  const updateSprint = useApiMutation({
    mutationFn: ({ id, patch }: { id: number; patch: UpdateSprintInput }) => api.sprints.update(id, patch),
    invalidate: [['sprints']],
  });
  const addDocs = useApiMutation({
    mutationFn: ({ id, files }: { id: number; files: File[] }) =>
      api.sprints.addDocs(id, files.map((f) => ({ name: f.name, size: f.size }))),
    invalidate: [['sprints']],
    onSuccess: (_s, { files }) => toast(`已加入 ${files.length} 份文件`),
  });
  const analyze = useApiMutation({
    mutationKey: ANALYZE_KEY,
    mutationFn: ({ id, minutes }: { id: number; minutes: string }) => api.sprints.analyze(id, minutes),
    invalidate: [['sprints']],
  });
  const answer = useApiMutation({
    mutationFn: ({ id, questionId, answer }: { id: number; questionId: string; answer: string }) =>
      api.sprints.answer(id, questionId, answer),
    invalidate: [['sprints']],
  });

  /* ---- ② AI 拆解 ---- */
  const decompose = useApiMutation({
    mutationKey: DECOMPOSE_KEY,
    mutationFn: (sprintId: number) => api.planning.decompose(sprintId),
    onSuccess: ({ created }) => toast(created ? `AI 拆解出 ${created} 項任務，請審核調整後核准` : '沒有偵測到新的待辦項目'),
  });

  /* ---- ③ 審核調整 ---- */
  const updateTask = useApiMutation({
    mutationFn: ({ id, patch }: { id: string; patch: UpdateTaskInput }) => api.tasks.update(id, patch),
    invalidate: [['tasks'], ['sprints']],
  });
  const removeTask = useApiMutation({
    mutationFn: api.tasks.remove,
    onSuccess: (_r, id) => toast(`已刪除 ${id}`),
  });
  const createTask = useApiMutation({
    mutationFn: (input: CreateTaskInput) => api.tasks.create(input),
    onSuccess: (t) => toast(`已新增 ${t.id}`),
  });
  const deferTask = useApiMutation({
    mutationFn: api.tasks.defer,
    onSuccess: (t) => toast(`${t.id} 已延後，下次建立 Sprint 時會自動帶入會議紀錄`),
  });
  const restoreTask = useApiMutation({ mutationFn: api.tasks.restore });
  /* ---- 上輪統整 ---- */
  // 帶入／延後、納入本輪：Leader 自己的規劃決定，按下去先更新畫面（樂觀更新），失敗時還原並提示；
  // 同類請求排隊依序送出，連續修改時後端照按的順序存
  const setCarry = useApiMutation({
    mutationFn: ({ id, input }: { id: string; input: SetCarryInput }) => api.tasks.setCarry(id, input),
    invalidate: [['tasks']],
    mutationKey: ['tasks', 'carry'],
    scope: 'tasks-carry',
    waitForRefetch: false,
    optimistic: ({ id, input }, qc) => patchCache<Task[]>(qc, queryKeys.tasks, updateTasks([id], (t) => applyCarry(t, input))),
  });
  const setCarryMany = useApiMutation({
    mutationFn: ({ ids, carry }: { ids: string[]; carry: boolean }) =>
      Promise.all(ids.map((id) => api.tasks.setCarry(id, { carry }))),
    invalidate: [['tasks']],
    mutationKey: ['tasks', 'carry'],
    scope: 'tasks-carry',
    waitForRefetch: false,
    optimistic: ({ ids, carry }, qc) => patchCache<Task[]>(qc, queryKeys.tasks, updateTasks(ids, (t) => applyCarry(t, { carry }))),
    onSuccess: (_r, { ids, carry }) => toast(`已將 ${ids.length} 項任務設為${carry ? '帶入本輪' : '延後'}`),
  });
  // 上輪帶入／延後的決定被退回後重新發送：按下去馬上顯示新的決定與「待確認」（和後端 task_negotiation.resend_carry 相同）
  const resendCarry = useApiMutation({
    mutationFn: ({ id, input }: { id: string; input: SetCarryInput }) => api.tasks.resendCarry(id, input),
    mutationKey: ['tasks', 'resendCarry'],
    waitForRefetch: false,
    optimistic: ({ id, input }, qc) =>
      patchAll(
        patchCache<Task[]>(
          qc,
          queryKeys.tasks,
          updateTasks([id], (t) => ({ ...applyCarry(t, input), carryStatus: 'pending', negotiation: null })),
        ),
        resolveNotifications(qc, id, ['returned']),
      ),
    onSuccess: (t) => {
      replaceTask(qc, t);
      toast(`已更新 ${t.id} 的決定並重新發送通知`);
    },
  });
  const decideBacklog = useApiMutation({
    mutationFn: ({ id, decision }: { id: string; decision: BacklogDecision }) => api.sprints.decideBacklog(id, decision),
    invalidate: [['backlog'], ['sprints']],
    mutationKey: ['backlog', 'decide'],
    scope: 'backlog-decide',
    waitForRefetch: false,
    optimistic: ({ id, decision }, qc) =>
      patchCache<BacklogItem[]>(qc, queryKeys.backlog, (list) => list.map((b) => (b.id === id ? { ...b, decision } : b))),
  });
  const deferSuggested = useApiMutation({
    mutationFn: (sprintId: number) => api.planning.deferSuggested(sprintId),
    onSuccess: ({ deferred }) => toast(`已延後 ${deferred} 項任務，並記錄到延續事項`),
  });
  const rebalance = useApiMutation({
    mutationFn: (sprintId: number) => api.planning.rebalance(sprintId),
    onSuccess: ({ updated }) => toast(`已重新平衡 ${updated} 項 AI 草稿的指派`),
  });

  /* ---- 協商退回 ---- */
  const resend = useApiMutation({
    mutationFn: api.tasks.resend,
    onSuccess: ({ task, changes }) =>
      toast(changes.length ? `已調整並重新發送 ${task.id}` : `已重新發送 ${task.id} 的指派邀請`),
  });
  const suggestAssignee = useApiMutation({
    mutationFn: api.tasks.suggestAssignee,
    onSuccess: ({ fits }) =>
      toast(fits ? 'AI 已重新建議負責人' : '沒有成員有足夠的剩餘點數，建議調低點數或延後此任務'),
  });
  const resetReturn = useApiMutation({ mutationFn: api.tasks.resetReturn });

  /* ---- ④ 核准發送 ---- */
  const approveDrafts = useApiMutation({
    mutationFn: () => api.tasks.approveDrafts(),
    onSuccess: ({ count }) => toast(`已核准 ${count} 項任務並發送指派邀請`),
  });

  return {
    generate,
    generateTasks,
    submit,
    revise,
    updateGoal,
    updateSprint,
    addDocs,
    analyze,
    answer,
    decompose,
    updateTask,
    removeTask,
    createTask,
    deferTask,
    restoreTask,
    setCarry,
    setCarryMany,
    resendCarry,
    decideBacklog,
    deferSuggested,
    rebalance,
    resend,
    suggestAssignee,
    resetReturn,
    approveDrafts,
  };
}
