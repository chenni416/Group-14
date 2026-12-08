import {
  carryTasks,
  createTaskRecord,
  db,
  findMember,
  findSprint,
  findTask,
  leader,
  looseTaskId,
  notify,
  nowIso,
  planningSprint,
  planTasks,
  prevSprintId,
  requireLead,
  resolveNotifications,
  sessionUser,
  sprintTasks,
  toTask,
  uid,
  type TaskRecord,
} from '@/mocks/db';
import { DELETABLE_ADDED_STATES, isAddedTask } from '@/lib/addedTask';
import { STORY_POINT_OPTIONS } from '@/lib/constants';
import { buildPrompt } from '@/mocks/handlers/prompt';
import { aiReply } from '@/mocks/handlers/chat';
import { decompose } from '@/mocks/handlers/decompose';
import { pickRank, plannedLoad, rankFor, reasonFor, suggestAll } from '@/mocks/handlers/assign';
import { generateDraft, generateTasks, storyAssistantReply, submitPlan } from '@/mocks/handlers/planning';
import { analyzeDependencies, carryOverText, findQuestions, syncCarryBlock } from '@/mocks/handlers/sprint';
import { formatSize } from '@/mocks/handlers/knowledge';
import { SAMPLE_MINUTES } from '@/mocks/data/knowledge';
import {
  addDays,
  capOf,
  carryConfirmer,
  carryOwner,
  carrySP,
  CARRY_POINTS_MAX,
  changesSinceReturn,
  deferSuggestions,
  isUnfinished,
  monthDay,
  preflight,
  snapshotOf,
  taskProblems,
  workdayLabels,
} from '@/lib/planning';
import { ApiError, BOARD_STATES, EDITABLE_PLAN_STATES, type BurndownPoint, type ChatMessage, type SetCarryInput, type Sprint, type TaskState } from '@/types';
import type {
  NotificationService,
  PlanningService,
  SprintService,
  StudioService,
  TaskService,
} from '../contracts';
import { respond } from './utils';
import { releaseBranchChecksOf } from './workspace';

const me = () => sessionUser();
const sprintOf = (task: { sprintId: number }) => db.sprints.find((s) => s.id === task.sprintId);
const nameOf = (id: string) => db.members.find((m) => m.id === id)?.name ?? '未指派';

/** 規劃中 Sprint 的完整脈絡，供核准前檢查與容量建議使用 */
function planContext(sprint: Sprint) {
  return {
    sprint,
    members: db.members,
    planTasks: planTasks(sprint.id),
    carryTasks: carryTasks(sprint.id),
    dependencies: analyzeDependencies(sprint.id),
  };
}

function deferTask(task: TaskRecord, fromSprint: string, text = task.title) {
  task.prevState = task.state;
  task.state = 'DEFERRED';
  resolveNotifications(task.id, ['returned', 'invite']);
  db.backlog.push({ id: `b${uid()}`, text, fromSprint, kind: 'deferred', taskId: task.id, usedInSprintId: null, decision: null });
}

/** 啟動 Sprint 後清掉帶入／延後決定的暫存欄位 */
const clearCarry = (task: TaskRecord) =>
  Object.assign(task, { carry: null, carryRemove: false, carryAssigneeId: null, carryPoints: null, carryStatus: null, negotiation: null });

/** 把任務從專案刪掉：一併清掉指向它的相依、它的通知與延續事項 */
function deleteTask(id: string) {
  db.tasks = db.tasks.filter((t) => t.id !== id);
  db.tasks.forEach((t) => {
    if (t.dependsOn.some((d) => d.id === id)) t.dependsOn = t.dependsOn.filter((d) => d.id !== id);
  });
  db.notifications = db.notifications.filter((n) => n.taskId !== id);
  db.backlog = db.backlog.filter((b) => b.taskId !== id);
}

/** Sprint 啟動前可以刪除的狀態；啟動後只能延後 */
const REMOVABLE_STATES: TaskState[] = [...EDITABLE_PLAN_STATES, 'PENDING_MEMBER', 'ASSIGNED', 'DEFERRED'];

/** 正在統整的上一輪 Sprint：有規劃中的 Sprint 時為它的前一個，否則為進行中的 Sprint */
const closingSprintId = () => {
  const planningId = db.project.planningSprintId;
  return planningId != null ? prevSprintId(planningId) : db.project.activeSprintId;
};

/** 上輪未完成的任務：檢查並套用帶入／延後決定（改派只記錄，啟動 Sprint 時才生效） */
function applyCarry(task: TaskRecord, input: SetCarryInput) {
  if (task.sprintId !== closingSprintId() || !isUnfinished(task)) throw new ApiError('只有上一輪未完成的任務可以帶入或延後');
  if (input.assigneeId) findMember(input.assigneeId);
  if (input.points !== undefined && (!Number.isInteger(input.points) || input.points < 1 || input.points > CARRY_POINTS_MAX))
    throw new ApiError(`本輪預估點數需為 1 到 ${CARRY_POINTS_MAX} 的整數`);
  if (input.remove && input.carry !== false) throw new ApiError('移除時 carry 需為 false');
  task.carry = input.carry;
  task.carryRemove = Boolean(input.remove);
  if (input.carry !== true) {
    task.carryAssigneeId = null;
    task.carryPoints = null;
    return;
  }
  if (input.assigneeId !== undefined)
    task.carryAssigneeId = input.assigneeId && input.assigneeId !== task.assigneeId ? input.assigneeId : null;
  if (input.points !== undefined) task.carryPoints = input.points === task.storyPoints ? null : input.points;
}

const carryInviteText = (task: TaskRecord) =>
  task.carry
    ? `上輪未完成，Leader 評估本輪需要 ${carrySP(task)} 點完成，將帶入下個 Sprint，請確認是否接受`
    : task.carryRemove
      ? '上輪未完成，Leader 決定不再進行，啟動下個 Sprint 時刪除這個任務，請確認'
      : '上輪未完成，Leader 決定延後到之後的 Sprint，請確認';

/** G2：延後或調整時通知受影響的負責人，請他同意或提出異議 */
function askPlanConfirm(task: TaskRecord, what: string) {
  if (!task.assigneeId || task.assigneeId === me().id) return;
  notify(task.assigneeId, 'plan', task.id, me().id, `${task.id} ${task.title} 將${what}，請同意或提出異議`);
}

export const tasks: TaskService = {
  list: () => respond(() => db.tasks.map(toTask)),

  create: (input) =>
    respond(() => {
      requireLead('新增任務');
      const sprint = planningSprint();
      if (input.assigneeId) findMember(input.assigneeId);
      if (!input.title.trim()) throw new ApiError('請輸入標題');
      const record = createTaskRecord(db.project, {
        id: looseTaskId(sprint.id),
        sprintId: sprint.id,
        title: input.title.trim(),
        domain: input.domain,
        storyPoints: input.storyPoints,
        storyPointsReason: input.storyPointsReason.trim(),
        assigneeId: input.assigneeId,
        state: 'DRAFT',
        origin: 'human',
        epic: '手動任務',
        story: 'Leader 新增',
        source: input.source.trim(),
        description: input.source.trim() ? `會議紀錄：「${input.source.trim()}」` : '',
        policy: { ...input.policy, targets: input.policy.mode === 'target' ? [...input.policy.targets] : [] },
      });
      // 允許空白，交給核准前檢查（createTaskRecord 會自動補預設驗收條件）
      record.acceptanceCriteria = input.acceptanceCriteria;
      db.tasks.push(record);
      return toTask(record);
    }),

  update: (id, patch) =>
    respond(() => {
      requireLead('調整任務');
      if (patch.assigneeId) findMember(patch.assigneeId);
      const task = findTask(id);
      if (!EDITABLE_PLAN_STATES.includes(task.state)) throw new ApiError('只有草稿或協商退回的任務可以編輯');
      if (patch.policy) patch.policy = { ...patch.policy, targets: patch.policy.mode === 'target' ? [...patch.policy.targets] : [] };
      Object.assign(task, patch, { edited: true });
      return toTask(task);
    }),

  // 規則同後端 task_edit_flow.remove_task：新增的任務（手動新增、從 branch 建立）可以由負責人或 Leader 刪除；
  // 其他任務只有 Leader 可以刪除規劃中的
  remove: (id) =>
    respond(() => {
      const task = db.tasks.find((t) => t.id === id);
      if (task && isAddedTask(task)) {
        const user = me();
        if (user.role !== 'Leader' && task.assigneeId !== user.id)
          throw new ApiError('只有任務的負責人或 Leader 可以刪除新增的任務', 403, 'FORBIDDEN');
        if (!DELETABLE_ADDED_STATES.includes(task.state))
          throw new ApiError(`任務目前的狀態（${task.state}）不能刪除；已完成的任務請保留`, 409, 'INVALID_STATE');
        if (sprintOf(task)?.status === 'closed') throw new ApiError('這個 Sprint 已結束，不能刪除任務', 409, 'INVALID_STATE');
        deleteTask(id);
        releaseBranchChecksOf(id); // 對應到它的 branch 檢查回到無法判斷
        return;
      }
      // 其他任務：只有 Leader 可以刪除規劃中、尚未啟動的 Sprint 任務（#93）
      requireLead('移除任務');
      const planned = findTask(id);
      if (planned.sprintId !== db.project.planningSprintId || !REMOVABLE_STATES.includes(planned.state))
        throw new ApiError('只有規劃中、尚未啟動的 Sprint 任務可以刪除；已開始的任務請改為延後', 409, 'INVALID_STATE');
      const sent = (['PENDING_MEMBER', 'RETURNED', 'ASSIGNED'] as TaskState[]).includes(planned.state);
      deleteTask(id);
      releaseBranchChecksOf(id);
      // 任務已發送給成員：告訴他不用再處理
      if (sent && planned.assigneeId && planned.assigneeId !== me().id)
        notify(planned.assigneeId, 'info', '', me().id, `Leader 刪除了任務 ${planned.id} ${planned.title}，你不需要再處理`);
    }),

  approveDrafts: () =>
    respond(() => {
      requireLead('核准任務');
      const sprint = planningSprint();
      const check = preflight(planContext(sprint));
      if (check.blocked) throw new ApiError('核准前檢查未通過：請先處理超量、缺少欄位或待釐清問題', 422, 'PREFLIGHT_FAILED');
      check.drafts.forEach((t) => {
        const record = findTask(t.id);
        record.state = 'PENDING_MEMBER';
        notify(record.assigneeId, 'invite', record.id, me().id, `預估 ${record.storyPoints} 點，請確認是否接受`);
      });
      sprint.step = 5;
      return { count: check.drafts.length };
    }),

  defer: (id) =>
    respond(() => {
      requireLead('延後任務');
      const sprint = planningSprint();
      const task = findTask(id);
      if (!EDITABLE_PLAN_STATES.includes(task.state) && task.state !== 'PENDING_MEMBER') throw new ApiError('只有草稿、協商退回或尚未被接受的任務可以延後');
      deferTask(task, sprint.name);
      askPlanConfirm(task, '延後到下一個 Sprint');
      return toTask(task);
    }),

  restore: (id) =>
    respond(() => {
      requireLead('恢復任務');
      const task = findTask(id);
      task.state = task.prevState ?? (task.origin === 'human' ? 'DRAFT' : 'AI_DRAFT');
      task.prevState = null;
      db.backlog = db.backlog.filter((b) => b.taskId !== id || b.usedInSprintId != null);
      return toTask(task);
    }),

  setCarry: (id, input) =>
    respond(() => {
      requireLead('調整延續任務');
      const task = findTask(id);
      if (task.carryStatus != null)
        throw new ApiError('派工通知已送出，需由成員協商退回後才能修改帶入或延後的決定', 409, 'CONFLICT');
      applyCarry(task, input);
      return toTask(task);
    }, 80),

  resendCarry: (id, input) =>
    respond(() => {
      requireLead('重新發送');
      const task = findTask(id);
      if (task.carryStatus !== 'returned') throw new ApiError('這個任務的決定沒有被協商退回');
      if (input.carry == null) throw new ApiError('請選擇帶入本輪或延後');
      const snapshot = () => `${task.carry}/${task.carryRemove}/${carryConfirmer(task)}/${task.carry ? carrySP(task) : ''}`;
      const before = snapshot();
      applyCarry(task, input);
      if (snapshot() === before) throw new ApiError('請先改為延後或移除、改派其他成員或調整點數，再重新發送');
      resolveNotifications(id, ['returned']);
      task.carryStatus = 'pending';
      task.negotiation = null;
      notify(carryConfirmer(task), 'invite', id, me().id, `${carryInviteText(task)}（Leader 已依協商調整）`);
      return toTask(task);
    }),

  resend: (id) =>
    respond(() => {
      requireLead('重新發送');
      const sprint = planningSprint();
      const task = findTask(id);
      if (task.state !== 'RETURNED') throw new ApiError('這個任務不在協商退回狀態');
      const problems = taskProblems(task);
      if (problems.length) throw new ApiError(`${task.id}：${problems.join('、')}`);
      const member = findMember(task.assigneeId);
      if ((plannedLoad(sprint.id)[member.id] ?? 0) > capOf(sprint, member))
        throw new ApiError(`${member.name} 超過點數上限，請調整點數或改派`);
      const changes = changesSinceReturn(task, nameOf);
      const same = task.assigneeId === task.negotiation?.byId;
      if (same && !changes.length) throw new ApiError('請先調整內容（例如點數、驗收條件）再發送給同一位成員');
      resolveNotifications(id, ['returned']);
      task.state = 'PENDING_MEMBER';
      task.negotiation = null;
      task.returnSnapshot = null;
      notify(
        task.assigneeId,
        'invite',
        id,
        me().id,
        `${same ? '已依你的協商調整後重新指派' : `預估 ${task.storyPoints} 點（重新指派）`}${changes.length ? `：${changes.join('、')}` : ''}，請確認是否接受`,
      );
      return { task: toTask(task), changes };
    }),

  suggestAssignee: (id) =>
    respond(() => {
      requireLead('重新建議負責人');
      const sprint = planningSprint();
      const task = findTask(id);
      const by = task.negotiation?.byId;
      const ranks = rankFor(task, plannedLoad(sprint.id, [task]), sprint.id).filter((r) => r.member.id !== by);
      const fits = ranks.some((r) => r.remain >= task.storyPoints);
      const best = pickRank(ranks, task.storyPoints, true);
      if (!best) throw new ApiError('沒有可指派的成員');
      Object.assign(task, {
        assigneeId: best.member.id,
        suggestedAssigneeId: best.member.id,
        edited: true,
        suggestReason:
          `${reasonFor(best)}（已排除提出協商的 ${by ? nameOf(by) : '成員'}）` +
          (fits ? '' : `。目前沒有成員有 ${task.storyPoints} SP 的剩餘點數，需調低點數、延後此任務，或調整其他任務`),
      });
      return { task: toTask(task), fits };
    }),

  resetReturn: (id) =>
    respond(() => {
      requireLead('復原修改');
      const task = findTask(id);
      const snap = task.returnSnapshot;
      if (!snap) throw new ApiError('沒有可復原的內容');
      Object.assign(task, {
        title: snap.title,
        acceptanceCriteria: [...snap.acceptanceCriteria],
        storyPoints: snap.storyPoints,
        storyPointsReason: snap.storyPointsReason,
        assigneeId: snap.assigneeId,
        policy: { ...snap.policy, targets: [...snap.policy.targets] },
      });
      return toTask(task);
    }),

  revise: (id, input) =>
    respond(() => {
      requireLead('編輯並重新派工');
      const task = findTask(id);
      if (task.state !== 'RETURNED') throw new ApiError('只有協商退回的任務可以重新派工');
      if (!input.title.trim()) throw new ApiError('請輸入任務標題');
      if (!input.acceptanceCriteria.length) throw new ApiError('至少需要一條驗收條件');
      if (input.policy.mode === 'target' && !input.policy.targets.length) throw new ApiError('請選擇指定的審查成員');
      findMember(input.assigneeId);
      resolveNotifications(id, ['returned']);
      Object.assign(task, {
        title: input.title.trim(),
        storyPoints: input.storyPoints,
        acceptanceCriteria: input.acceptanceCriteria,
        assigneeId: input.assigneeId,
        policy: input.policy,
        edited: true,
        state: 'PENDING_MEMBER',
        negotiation: null,
        returnSnapshot: null,
      });
      notify(input.assigneeId, 'invite', id, me().id, `預估 ${task.storyPoints} 點（Leader 已依協商調整），請確認是否接受`);
      return toTask(task);
    }),

  accept: (id) =>
    respond(() => {
      const task = findTask(id);
      if (task.carryStatus === 'pending') {
        if (carryConfirmer(task) !== me().id) throw new ApiError('只有被指派的成員可以確認', 403);
        task.carryStatus = 'accepted';
        resolveNotifications(id, ['invite']);
        notify(leader().id, 'info', id, me().id, task.carry ? '已接受帶入下個 Sprint' : task.carryRemove ? '已確認移除' : '已確認延後');
        return toTask(task);
      }
      if (task.assigneeId !== me().id) throw new ApiError('只有被指派的成員可以接受', 403);
      task.state = 'ASSIGNED';
      resolveNotifications(id, ['invite']);
      notify(leader().id, 'info', id, me().id, '已接受任務指派');
      return toTask(task);
    }),

  negotiate: (id, input) =>
    respond(() => {
      if (!input.reason.trim()) throw new ApiError('請填寫原因');
      const task = findTask(id);
      if (task.carryStatus === 'pending') {
        if (carryConfirmer(task) !== me().id) throw new ApiError('只有被指派的成員可以協商', 403);
        task.carryStatus = 'returned';
        task.negotiation = { byId: me().id, reason: input.reason.trim(), suggestId: input.suggestId };
        resolveNotifications(id, ['invite']);
        notify(leader().id, 'returned', id, me().id, input.reason.trim());
        return toTask(task);
      }
      task.state = 'RETURNED';
      task.negotiation = { byId: me().id, reason: input.reason.trim(), suggestId: input.suggestId, target: input.target };
      task.returnSnapshot = snapshotOf(task);
      resolveNotifications(id, ['invite']);
      notify(leader().id, 'returned', id, me().id, input.reason.trim());
      return toTask(task);
    }),

  confirmPlan: (id, status, note) =>
    respond(() => {
      const task = findTask(id);
      if (task.assigneeId !== me().id) throw new ApiError('只有被影響的負責人可以回覆', 403);
      if (status === 'object' && !note.trim()) throw new ApiError('提出異議時請填寫原因');
      task.planConfirms.push({ memberId: me().id, status, note: note.trim(), at: nowIso() });
      resolveNotifications(id, ['plan']);
      notify(leader().id, 'info', id, me().id, status === 'agree' ? '同意延後或調整' : `對延後或調整提出異議：${note.trim()}`);
      return toTask(task);
    }),
};

export const sprints: SprintService = {
  list: () => respond(() => db.sprints),

  defaults: () =>
    respond(() => {
      const last = [...db.sprints].sort((a, b) => b.id - a.id)[0]!;
      const startDate = addDays(last.endDate, 1);
      const carry = carryOverText();
      return {
        id: last.id + 1,
        name: `Sprint ${last.id + 1}`,
        startDate,
        endDate: addDays(startDate, 13),
        capacity: Object.fromEntries(db.members.map((m) => [m.id, m.capacity])),
        minutes: carry.text,
        carryCount: carry.count,
      };
    }, 80),

  create: (input) =>
    respond(() => {
      requireLead('建立 Sprint');
      if (db.project.planningSprintId != null) throw new ApiError('已經有規劃中的 Sprint，請先完成或啟動它');
      if (!input.name.trim()) throw new ApiError('請輸入 Sprint 名稱');
      if (!input.startDate || !input.endDate || input.endDate < input.startDate) throw new ApiError('請確認起訖日期');
      const id = Math.max(...db.sprints.map((s) => s.id)) + 1;
      const sprint: Sprint = {
        id,
        name: input.name.trim(),
        start: monthDay(input.startDate),
        end: monthDay(input.endDate),
        startDate: input.startDate,
        endDate: input.endDate,
        goal: input.goal.trim(),
        status: 'planning',
        capacity: Object.fromEntries(Object.entries(input.capacity).map(([k, v]) => [k, Math.max(0, Math.round(v))])),
        minutes: input.minutes,
        docs: [...input.docs],
        questions: null,
        step: 2,
        summary: null,
      };
      db.sprints.push(sprint);
      db.project.planningSprintId = id;
      // 選擇納入本輪的延續事項，標記為已帶入這個 Sprint
      db.backlog.forEach((b) => {
        if (b.usedInSprintId == null && b.decision === 'include') b.usedInSprintId = id;
      });
      return sprint;
    }),

  update: (id, patch) =>
    respond(() => {
      requireLead('修改 Sprint');
      const sprint = findSprint(id);
      if (sprint.status !== 'planning' && (patch.name != null || patch.startDate != null || patch.endDate != null || patch.capacity != null))
        throw new ApiError('只有規劃中的 Sprint 可以修改名稱、日期與 Capacity');
      if (patch.name != null && !patch.name.trim()) throw new ApiError('請輸入 Sprint 名稱');
      const startDate = patch.startDate ?? sprint.startDate;
      const endDate = patch.endDate ?? sprint.endDate;
      if (!startDate || !endDate || endDate < startDate) throw new ApiError('請確認起訖日期');
      if (patch.name != null) sprint.name = patch.name.trim();
      sprint.startDate = startDate;
      sprint.endDate = endDate;
      sprint.start = monthDay(startDate);
      sprint.end = monthDay(endDate);
      if (patch.goal != null) sprint.goal = patch.goal.trim();
      if (patch.capacity)
        sprint.capacity = Object.fromEntries(Object.entries(patch.capacity).map(([k, v]) => [k, Math.max(0, Math.round(v))]));
      if (patch.minutes != null) sprint.minutes = patch.minutes;
      if (patch.docs) sprint.docs = [...patch.docs];
      return sprint;
    }, 80),

  addDocs: (id, files) =>
    respond(() => {
      requireLead('上傳文件');
      const sprint = findSprint(id);
      sprint.docs.push(...files.map((f) => ({ name: f.name, size: formatSize(f.size) })));
      return sprint;
    }),

  analyze: (id, minutes) =>
    respond(() => {
      requireLead('分析會議紀錄');
      if (!minutes.trim()) throw new ApiError('請先貼上會議紀錄');
      const sprint = findSprint(id);
      sprint.minutes = minutes;
      sprint.questions = findQuestions(minutes, sprint.questions);
      return { unanswered: sprint.questions.filter((q) => !q.answer).length };
    }, 600),

  answer: (id, questionId, answer) =>
    respond(() => {
      requireLead('回答待釐清問題');
      const q = findSprint(id).questions?.find((x) => x.id === questionId);
      if (!q) throw new ApiError('找不到這個問題', 404);
      q.answer = answer.trim();
      return findSprint(id);
    }, 60),

  start: (id) =>
    respond(() => {
      if (me().role !== 'Leader') throw new ApiError('只有 Leader 可以啟動 Sprint', 403);
      const next = planTasks(id);
      if (!next.length || !next.every((t) => t.state === 'ASSIGNED')) throw new ApiError('仍有任務未被成員接受');
      const prevId = prevSprintId(id);
      if (prevId != null && sprintTasks(prevId).some((t) => isUnfinished(t) && t.carryStatus != null && t.carryStatus !== 'accepted'))
        throw new ApiError('仍有上輪任務的帶入或延後決定未被成員確認');
      let carriedOver = 0;
      let deferred = 0;
      let removed = 0;
      if (prevId != null) {
        const prev = findSprint(prevId);
        const all = sprintTasks(prevId).filter((t) => t.state !== 'DEFERRED');
        prev.summary = {
          total: all.reduce((a, t) => a + t.storyPoints, 0),
          done: all.filter((t) => t.state === 'DONE').reduce((a, t) => a + t.storyPoints, 0),
          tasks: all.length,
        };
        sprintTasks(prevId)
          .filter(isUnfinished)
          .forEach((t) => {
            // 決定移除：刪除任務（含指向它的相依與通知）
            if (t.carryRemove) {
              deleteTask(t.id);
              removed++;
              return;
            }
            // 尚未決定的任務視為帶入
            if (t.carry !== false) {
              t.assigneeId = carryOwner(t);
              t.storyPoints = carrySP(t);
              t.sprintId = id;
              carriedOver++;
            } else {
              deferTask(t, prev.name, `${t.id} ${t.title}`);
              deferred++;
            }
            clearCarry(t);
          });
        prev.status = 'closed';
      }
      // 延續事項：移除的刪掉，繼續保留的下次規劃再決定
      db.backlog = db.backlog.filter((b) => !(b.usedInSprintId == null && b.decision === 'remove'));
      db.backlog.forEach((b) => {
        if (b.usedInSprintId == null) b.decision = null;
      });
      next.forEach((t) => (t.state = 'TODO'));
      const sprint = findSprint(id);
      sprint.status = 'active';
      sprint.step = 5;
      db.project.activeSprintId = id;
      db.project.planningSprintId = null;
      return { carriedOver, deferred, removed };
    }),

  end: (id) =>
    respond(() => {
      requireLead('結束 Sprint');
      const sprint = findSprint(id);
      if (sprint.status !== 'active') throw new ApiError('只有進行中的 Sprint 可以結束');
      const all = sprintTasks(id).filter((t) => t.state !== 'DEFERRED');
      sprint.summary = {
        total: all.reduce((a, t) => a + t.storyPoints, 0),
        done: all.filter((t) => t.state === 'DONE').reduce((a, t) => a + t.storyPoints, 0),
        tasks: all.length,
      };
      sprint.status = 'closed';
      if (!db.retros.some((r) => r.sprintId === id)) db.retros.push({ sprintId: id, status: 'open', entries: [], actions: [] });
      return { unfinished: sprintTasks(id).filter(isUnfinished).length };
    }),

  burndown: (id) =>
    respond((): BurndownPoint[] => {
      const board = sprintTasks(id).filter((t) => (BOARD_STATES as readonly string[]).includes(t.state));
      const total = board.reduce((a, t) => a + t.storyPoints, 0);
      const done = board.filter((t) => t.state === 'DONE').reduce((a, t) => a + t.storyPoints, 0);
      const sprint = findSprint(id);
      const labels =
        id === 2
          ? ['10/27', '10/28', '10/29', '10/30', '10/31', '11/03', '11/04', '11/05', '11/06', '11/09']
          : workdayLabels(sprint.startDate, 10);
      const n = labels.length;
      const history = id === 2 ? [29, 29, 28, 28, 27, 26, 26, 25, 24].map((v) => Math.max(total - done, Math.round((v * total) / 29))) : [];
      const actual = [...history, total - done];
      return labels.map((label, i) => ({
        label,
        ideal: +(total * (1 - i / (n - 1))).toFixed(1),
        actual: actual[i] ?? null,
      }));
    }),

  backlog: () => respond(() => db.backlog, 80),

  decideBacklog: (id, decision) =>
    respond(() => {
      requireLead('處理延續事項');
      const item = db.backlog.find((b) => b.id === id);
      if (!item) throw new ApiError('找不到這個延續事項', 404, 'NOT_FOUND');
      const planningId = db.project.planningSprintId;
      if (item.usedInSprintId != null && item.usedInSprintId !== planningId) throw new ApiError('這個延續事項已經帶入其他 Sprint');
      item.decision = decision;
      // 已有規劃中的 Sprint：直接同步它的會議紀錄延續區塊
      if (planningId != null) {
        item.usedInSprintId = decision === 'include' ? planningId : null;
        syncCarryBlock(planningId);
      }
      return { ...item };
    }, 80),

  removeBacklog: (id) =>
    respond(() => {
      requireLead('移除延續事項');
      db.backlog = db.backlog.filter((b) => b.id !== id);
    }),

  dependencies: (id) => respond(() => analyzeDependencies(id), 120),

  // 模擬 AI 產生 Sprint Goal（規則同後端 services/sprint_goal.py）：取點數最多的兩個 Story
  generateGoal: (id) =>
    respond(() => {
      requireLead('產生 Sprint Goal');
      const sprint = findSprint(id);
      if (sprint.goal.trim()) throw new ApiError('Sprint Goal 已經填寫，不會由 AI 覆蓋', 409, 'GOAL_ALREADY_SET');
      const work = sprintTasks(id).filter((t) => t.state !== 'DEFERRED');
      if (work.length < 2)
        throw new ApiError(`本輪只有 ${work.length} 張 Task，內容太少，AI 產生的 Sprint Goal 會很空泛，請直接手動填寫`, 422, 'AI_INSUFFICIENT_INPUT');
      const points = new Map<string, number>();
      work.forEach((t) => points.set(t.story || t.title, (points.get(t.story || t.title) ?? 0) + t.storyPoints));
      const [first, second] = [...points.entries()].sort((a, b) => b[1] - a[1]).map(([k]) => k);
      sprint.goal = second ? `完成「${first}」並上線「${second}」` : `完成「${first}」`;
      return sprint;
    }, 800),

  // 新增前的重複檢查（示範：標題有 3 個字以上相同就提醒；只提醒，不修改任何任務）
  checkNewTask: (id, input) =>
    respond(() => {
      const others = sprintTasks(findSprint(id).id).filter((t) => t.state !== 'DEFERRED');
      // 填了 branch：示範依 branch 草擬驗收條件（branch 名稱含 empty 時示範「讀不到內容」）
      const branch = input.branch?.trim() ?? '';
      const noContent = /empty/i.test(branch);
      const suggestedCriteria = branch && !noContent ? [`${title0(input.title)}的主要流程可以在 ${branch} 上正常操作`, `${title0(input.title)}有對應的測試，CI 通過`] : [];
      const branchNote = branch && noContent ? 'GitHub 上找不到這個 branch 或還沒有 commit，沒有依 branch 產生驗收條件。' : '';
      if (!others.length) return { checked: false, summary: '', findings: [], suggestedPrerequisites: [], suggestedCriteria, branchNote };
      const findings = others
        .filter((t) => sharedKeyword(input.title, t.title) !== null)
        .slice(0, 3)
        .map((t) => {
          const same = t.title.trim() === input.title.trim();
          return {
            taskId: t.id,
            title: t.title,
            assigneeId: t.assigneeId,
            relation: same ? ('duplicate' as const) : ('overlap' as const),
            reason: `標題都提到「${sharedKeyword(input.title, t.title)}」，${same ? '兩個任務的標題一模一樣' : '範圍可能重疊'}；系統不會修改別人的任務，請先和負責人確認分工。`,
          };
        });
      // 示範用：驗收條件裡提到、而且還沒完成的其他任務，建議先完成（不是重複的那幾個）
      const wanted = input.acceptanceCriteria.join('\n');
      const flagged = new Set(findings.map((f) => f.taskId));
      const suggestedPrerequisites = others
        .filter((t) => t.state !== 'DONE' && !flagged.has(t.id) && wanted && sharedKeyword(wanted, t.title) !== null)
        .slice(0, 2)
        .map((t) => ({
          taskId: t.id,
          title: t.title,
          assigneeId: t.assigneeId,
          state: t.state,
          reason: `驗收條件提到「${sharedKeyword(wanted, t.title)}」，可能要等「${t.title}」先完成；這只是建議，系統不會修改別人的任務。`,
        }));
      return {
        checked: true,
        summary: findings.length ? `和 ${findings.length} 個任務可能重疊` : '沒有發現重複或衝突的任務',
        findings,
        suggestedPrerequisites,
        suggestedCriteria,
        branchNote,
      };
    }, 700),

  // 手動新增任務（規則同後端 task_edit_flow.add_sprint_task）
  addTask: (id, input) =>
    respond(() => {
      const sprint = findSprint(id);
      if (sprint.status === 'closed') throw new ApiError('這個 Sprint 已結束，不能再新增任務');
      const title = input.title.trim();
      if (!title) throw new ApiError('請輸入標題');
      if (!STORY_POINT_OPTIONS.includes(input.storyPoints as (typeof STORY_POINT_OPTIONS)[number]))
        throw new ApiError(`點數只能是 ${STORY_POINT_OPTIONS.join('、')}`);
      const user = me();
      const assigneeId = input.assigneeId || user.id;
      if (user.role !== 'Leader' && assigneeId !== user.id) throw new ApiError('成員只能新增指派給自己的任務', 403, 'FORBIDDEN');
      findMember(assigneeId);
      // 同一個人、同一個 Sprint、15 秒內又新增同樣標題：視為重複送出（規則同後端）
      const dupKey = `${sprint.id}|${user.id}|${title}`;
      const lastAdded = recentAdds.get(dupKey);
      if (lastAdded !== undefined && Date.now() - lastAdded < DUPLICATE_WINDOW_MS)
        throw new ApiError('剛剛已經新增過同名的任務', 409, 'DUPLICATE_TASK');
      const dependsOn = validatePrerequisites(input.dependsOn);
      const ownCriteria = input.acceptanceCriteria.map((c) => c.trim()).filter(Boolean);
      const aiAdded = [...new Set((input.aiAddedCriteria ?? []).map((c) => c.trim()).filter(Boolean))];
      if (aiAdded.some((c) => !ownCriteria.includes(c))) throw new ApiError('aiAddedCriteria 必須是驗收條件的一部分', 422, 'VALIDATION_ERROR');
      const state = sprint.status === 'active' ? 'TODO' : 'ASSIGNED';
      const record = createTaskRecord(db.project, {
        id: looseTaskId(sprint.id),
        sprintId: sprint.id,
        title,
        domain: input.domain,
        storyPoints: input.storyPoints,
        storyPointsReason: '手動新增時估計',
        assigneeId,
        state,
        origin: 'human',
        epic: '手動任務',
        story: `${user.name} 新增`,
        description: input.description.trim() || `${title}。`,
        // 全部空白時 createTaskRecord 依領域補預設驗收條件
        acceptanceCriteria: ownCriteria,
      });
      if (aiAdded.length) record.aiAddedCriteria = aiAdded;
      // 選填的 branch：用實際的名稱追蹤（不會更改 GitHub 上的任何 branch）
      const branch = input.branch?.trim();
      if (branch) {
        if (/\s/.test(branch) || branch.length > 200) throw new ApiError('branch 名稱不能有空白，長度最多 200 字', 422, 'VALIDATION_ERROR');
        if (['main', 'master'].includes(branch)) throw new ApiError(`${branch} 是預設 branch，不能指定給任務`, 422, 'VALIDATION_ERROR');
        const used = db.tasks.find((t) => t.branch === branch);
        if (used) throw new ApiError(`branch「${branch}」已經是 ${used.id} 的 branch`, 409, 'CONFLICT');
        // 名稱看起來像另一個任務的編號（例如 feat/S215-login）：容易混淆，後端會拒絕
        const looksLike = branch.match(/^[\w.-]+\/[sS](\d+)(?:-|$)/)?.[1];
        const other = looksLike ? db.tasks.find((t) => t.id === `S-${looksLike}`) : undefined;
        if (other) throw new ApiError(`branch 名稱開頭的編號 S${looksLike} 是 ${other.id} 的編號，請換一個名稱避免混淆`, 422, 'VALIDATION_ERROR');
        record.branch = branch;
      }
      record.dependsOn = dependsOn.map((id) => ({ id, reason: '新增任務時指定' }));
      recentAdds.set(dupKey, Date.now());
      db.tasks.push(record);
      if (assigneeId !== user.id)
        notify(assigneeId, 'info', record.id, user.id, `新增了任務 ${record.id}「${title}」給你，${state === 'TODO' ? '已放進看板的 To Do' : '已列入這一輪'}`);
      return toTask(record);
    }),
};

/** 示範用：標題裡取一段當作驗收條件的主詞 */
function title0(title: string): string {
  return title.trim().slice(0, 12) || '這個任務';
}

/** 重複送出的判斷：同一個人在同一個 Sprint 15 秒內新增同樣的標題 */
const DUPLICATE_WINDOW_MS = 15_000;
const recentAdds = new Map<string, number>();
const MAX_PREREQUISITES = 5;

/** 新增任務時指定的前置任務：最多 5 個、要存在、不能已完成或已延後（規則同後端） */
function validatePrerequisites(ids: string[] | undefined): string[] {
  const unique = [...new Set((ids ?? []).map((i) => i.trim()).filter(Boolean))];
  if (unique.length > MAX_PREREQUISITES) throw new ApiError(`前置任務最多 ${MAX_PREREQUISITES} 個`, 422, 'VALIDATION_ERROR');
  unique.forEach((id) => {
    const t = db.tasks.find((x) => x.id === id);
    if (!t) throw new ApiError(`找不到前置任務 ${id}`, 422, 'VALIDATION_ERROR');
    if (t.state === 'DONE' || t.state === 'DEFERRED') throw new ApiError(`${id} 已經${t.state === 'DONE' ? '完成' : '延後'}，不需要列為前置任務`, 422, 'VALIDATION_ERROR');
  });
  return unique;
}

/** 兩個標題共有的 3 個字以上的片段（示範用的重複判斷）；沒有則回傳 null */
export function sharedKeyword(a: string, b: string): string | null {
  const x = a.trim();
  const y = b.trim();
  for (let len = Math.min(x.length, y.length, 6); len >= 3; len--) {
    for (let i = 0; i + len <= x.length; i++) {
      const piece = x.slice(i, i + len);
      if (y.includes(piece)) return piece;
    }
  }
  return null;
}

/** 規劃步驟只前進不倒退（1 上輪統整、2 設定、3 Story、4 Task、5 發送） */
const advanceStep = (sprint: Sprint, step: Sprint['step']) => {
  sprint.step = Math.max(sprint.step, step) as Sprint['step'];
};

export const planning: PlanningService = {
  getSampleMinutes: () => respond(() => SAMPLE_MINUTES, 60),
  generateDraft: ({ goal, minutes }) =>
    respond(() => {
      requireLead('執行 AI 拆解');
      const sprint = planningSprint();
      if (!minutes.trim()) throw new ApiError('請先貼上會議紀錄');
      sprint.minutes = minutes;
      const draft = generateDraft(goal);
      advanceStep(sprint, 3);
      return draft;
    }, 2000),
  generateTasks: (input) =>
    respond(() => {
      requireLead('拆解 Task');
      const result = generateTasks(input);
      advanceStep(findSprint(input.sprintId), 4);
      return result;
    }, 1200),
  submitPlan: (draft) =>
    respond(() => {
      requireLead('核准規劃');
      const count = submitPlan(draft);
      advanceStep(findSprint(draft.sprintId), 5);
      return { count };
    }, 400),
  askStoryAssistant: (question, storyTitle) => respond(() => storyAssistantReply(question, storyTitle), 700),
  decompose: (sprintId) =>
    respond(() => {
      requireLead('執行 AI 拆解');
      const sprint = findSprint(sprintId);
      if (!sprint.minutes.trim()) throw new ApiError('請先貼上會議紀錄');
      if (sprint.questions == null) throw new ApiError('請先按「AI 分析會議紀錄」');
      if (sprint.questions.some((q) => !q.answer)) throw new ApiError('還有待釐清問題未回答，無法分配任務');
      const created = decompose(sprintId);
      advanceStep(sprint, 4);
      return { created };
    }, 2000),

  deferSuggested: (sprintId) =>
    respond(() => {
      requireLead('延後任務');
      const sprint = findSprint(sprintId);
      const list = deferSuggestions(planContext(sprint));
      list.forEach((t) => deferTask(findTask(t.id), sprint.name));
      return { deferred: list.length };
    }),

  rebalance: (sprintId) =>
    respond(() => {
      requireLead('重新平衡指派');
      const list = planTasks(sprintId).filter((t) => t.state === 'AI_DRAFT' && !t.edited);
      suggestAll(list, sprintId, true);
      return { updated: list.length };
    }),
};

export const notifications: NotificationService = {
  list: () => respond(() => db.notifications.filter((n) => n.toId === db.sessionUserId)),
  markRead: (id) =>
    respond(() => {
      const n = db.notifications.find((x) => x.id === id);
      if (n) n.status = 'done';
    }),
  markAllRead: () =>
    respond(() => {
      db.notifications.filter((n) => n.toId === db.sessionUserId).forEach((n) => (n.status = 'done'));
    }),
};

function ensureGreeting(taskId: string) {
  const task = findTask(taskId);
  if (!task.chat.length) {
    task.chat.push({
      id: 'greeting',
      role: 'assistant',
      text: `我已讀取 ${task.id} 的規格、${findSprint(task.sprintId).name} 目標與 ${db.docs.length} 份專案文件。有任何需要釐清的地方都可以直接問，不用重打背景；我會把結論更新到左側的 Prompt。`,
      sources: ['PRD_v2.md', 'openapi.yaml'],
    });
  }
  return task;
}

const promptState = (taskId: string) => {
  const task = findTask(taskId);
  return {
    versions: task.clarifications.map((_, v) => buildPrompt(task, v)),
    current: task.promptCursor,
    meta: task.clarifications.map((_, v) => ({ scope: task.promptMeta?.[v]?.scope ?? null, done: task.promptMeta?.[v]?.done ?? [], edited: !!task.promptMeta?.[v]?.lines })),
  };
};

export const studio: StudioService = {
  getPrompt: (taskId) => respond(() => promptState(taskId), 60),
  setPromptVersion: (taskId, version) =>
    respond(() => {
      const task = findTask(taskId);
      task.promptCursor = Math.max(0, Math.min(task.clarifications.length - 1, version));
      return promptState(taskId);
    }, 60),
  setPromptText: (taskId, lines) =>
    respond(() => {
      const task = findTask(taskId);
      const cleaned = lines.map((l) => l.trimEnd());
      while (cleaned.length && !cleaned[0]!.trim()) cleaned.shift();
      while (cleaned.length && !cleaned.at(-1)!.trim()) cleaned.pop();
      if (!cleaned.length) throw new ApiError('Prompt 不能是空的');
      if (cleaned.length > 200 || cleaned.join('').length > 20000) throw new ApiError('Prompt 太長了，請精簡後再存');
      const same = buildPrompt(task, task.promptCursor).join("|") === cleaned.join("|");
      if (!same) {
        const meta = task.clarifications.map((_, v) => task.promptMeta?.[v] ?? { scope: null, done: [] });
        const current = meta[task.promptCursor] ?? { scope: null, done: [] };
        task.clarifications = [...task.clarifications.slice(0, task.promptCursor + 1), [...(task.clarifications[task.promptCursor] ?? [])]];
        task.promptMeta = [...meta.slice(0, task.promptCursor + 1), { scope: current.scope, done: current.done, lines: cleaned }];
        task.promptCursor = task.clarifications.length - 1;
      }
      return promptState(taskId);
    }, 60),
  generatePrompt: (taskId, criteria) =>
    respond(() => {
      const task = findTask(taskId);
      const total = task.acceptanceCriteria.length;
      const chosen = criteria == null ? null : [...new Set(criteria)].sort((a, b) => a - b);
      if (chosen && (!chosen.length || chosen.some((i) => i < 0 || i >= total))) throw new ApiError('請至少選一條存在的驗收條件');
      const done = task.acceptanceCriteria.map((_, i) => i).filter((i) => task.acceptanceItems?.[i]?.ai === 'met');
      const meta = task.clarifications.map((_, v) => task.promptMeta?.[v] ?? { scope: null, done: [] });
      const current = task.clarifications[task.promptCursor] ?? [];
      task.clarifications = [...task.clarifications.slice(0, task.promptCursor + 1), [...current]];
      task.promptMeta = [...meta.slice(0, task.promptCursor + 1), { scope: chosen && chosen.length === total ? null : chosen, done }];
      task.promptCursor = task.clarifications.length - 1;
      return promptState(taskId);
    }, 60),
  getChat: (taskId) => respond(() => ensureGreeting(taskId).chat, 60),
  ask: (taskId, question) =>
    respond((): ChatMessage => {
      const task = ensureGreeting(taskId);
      task.chat.push({ id: `${Date.now()}-u`, role: 'user', text: question });
      const reply = aiReply(task, question);
      // 和後端一樣：AI 只提出修改後的整份 Prompt，由負責人看過差異後決定要不要套用，不會自動改
      const current = buildPrompt(task, task.promptCursor);
      const line = `- ${reply.addition}`;
      const message: ChatMessage = {
        id: `${Date.now()}-a`,
        role: 'assistant',
        text: reply.answer,
        sources: reply.sources,
        promptRevision: current.includes(line) ? undefined : [...current, line],
      };
      task.chat.push(message);
      return message;
    }, 750),
};
