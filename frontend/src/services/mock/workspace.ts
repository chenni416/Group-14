import { MOCK_BRANCH_CHECKS } from '@/mocks/data/branchChecks';
import { createTaskRecord, db, findMember, looseTaskId, requireLead, sessionUser, toTask, uid } from '@/mocks/db';
import { formatSize, guessDocKind, searchKnowledge } from '@/mocks/handlers/knowledge';
import type { Invitation, JoinCode, KnowledgeDoc } from '@/types';
import { ApiError } from '@/types';
import type {
  AuthService,
  DocService,
  GithubService,
  InvitationService,
  JoinCodeService,
  MemberService,
  WorkspaceService,
} from '../contracts';
import { respond } from './utils';
import { DEMO_PROJECTS } from '@/stores/project.store';

export const auth: AuthService = {
  me: () => respond(() => findMember(db.sessionUserId), 80),
  switchUser: (memberId) =>
    respond(() => {
      db.sessionUserId = findMember(memberId).id;
      return findMember(memberId);
    }, 80),
  // mock 成員沒有 GitHub 帳號：有輸入名稱時直接改名
  updateMe: (input) =>
    respond(() => {
      const me = findMember(db.sessionUserId);
      const name = input.displayName?.trim();
      if (name) me.name = name;
      return { ...me };
    }, 80),
};

// 示範模式的邀請：只存在記憶體，重新整理就清空；示範身分不會收到邀請
const mockInvitations: Invitation[] = [];

export const invitations: InvitationService = {
  list: () => respond(() => mockInvitations.filter((i) => i.status === 'pending')),
  create: (input) =>
    respond(() => {
      requireLead('邀請成員');
      const login = input.githubLogin.trim().replace(/^@/, '').toLowerCase();
      if (!login) throw new ApiError('請輸入 GitHub 帳號');
      const inv: Invitation = {
        id: `inv${uid()}`,
        projectId: 'taskline',
        projectName: db.project.name,
        githubLogin: login,
        role: input.role ?? 'Member',
        title: input.title ?? '',
        domain: input.domain ?? null,
        capacity: input.capacity ?? 0,
        status: 'pending',
        invitedByName: findMember(db.sessionUserId).name,
        createdAt: new Date().toISOString(),
      };
      mockInvitations.unshift(inv);
      return inv;
    }),
  revoke: (id) =>
    respond(() => {
      const inv = mockInvitations.find((i) => i.id === id);
      if (inv) inv.status = 'revoked';
    }),
  mine: () => respond(() => []),
  accept: () =>
    respond(() => {
      throw new ApiError('示範模式沒有收到的邀請');
    }),
  decline: () => respond(() => undefined),
};

// 示範模式的邀請碼：只存在記憶體；示範模式沒有別的帳號，不會有加入申請
let mockJoinCode: JoinCode | null = null;
const randomCode = () =>
  Array.from({ length: 6 }, () => 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'[Math.floor(Math.random() * 32)]).join('');

export const joinCodes: JoinCodeService = {
  current: () => respond(() => mockJoinCode),
  create: (input) =>
    respond(() => {
      requireLead('產生邀請碼');
      const days = input.expiresInDays === undefined ? 7 : input.expiresInDays;
      mockJoinCode = {
        code: `${db.project.prefix}-${randomCode()}`,
        role: input.role ?? 'Member',
        expiresAt: days ? new Date(Date.now() + days * 86_400_000).toISOString() : null,
        createdAt: new Date().toISOString(),
      };
      return mockJoinCode;
    }),
  revoke: () =>
    respond(() => {
      mockJoinCode = null;
    }),
  listRequests: () => respond(() => []),
  approve: () => respond(() => undefined),
  reject: () => respond(() => undefined),
  submit: () =>
    respond(() => {
      throw new ApiError('示範模式無法用邀請碼加入，請以 GitHub 登入（./dev.sh full）');
    }),
  mine: () => respond(() => []),
  cancel: () => respond(() => undefined),
};

export const members: MemberService = {
  list: () => respond(() => db.members),
  invite: (input) =>
    respond(() => {
      requireLead('邀請成員');
      if (!input.name.trim()) throw new ApiError('請輸入姓名');
      const member = { id: `m${uid()}`, ...input, email: input.email || '—' };
      db.members.push(member);
      return member;
    }),
  update: (id, patch) =>
    respond(() => {
      requireLead('編輯成員');
      const member = findMember(id);
      if (patch.role === 'Leader') {
        db.members.forEach((m) => {
          if (m.id !== id && m.role === 'Leader') m.role = 'Member';
        });
      }
      if (patch.capacity != null) patch.capacity = Math.max(1, patch.capacity);
      Object.assign(member, patch);
      return member;
    }),
  remove: (id) =>
    respond(() => {
      requireLead('移除成員');
      const member = findMember(id);
      if (member.id === db.sessionUserId) throw new ApiError('不能把自己移出專案');
      if (member.role === 'Leader') throw new ApiError('不能移除 Leader，請先把 Leader 轉給其他成員');
      db.members = db.members.filter((m) => m.id !== id);
    }),
};

export const workspace: WorkspaceService = {
  getOrganization: () => respond(() => db.org),
  // 示範模式：側邊欄列出示意專案（不能新增）
  listProjects: () =>
    respond(() =>
      DEMO_PROJECTS.map((p) => ({ id: p.id, name: p.name, prefix: p.short, role: findMember(db.sessionUserId).role })),
    ),
  createProject: () =>
    respond(() => {
      throw new ApiError('示範模式無法建立專案，請以 GitHub 登入（./dev.sh full）');
    }),
  deleteProject: () =>
    respond(() => {
      throw new ApiError('示範模式無法刪除專案，請以 GitHub 登入（./dev.sh full）');
    }),
  getProject: () => respond(() => db.project),
  updateProject: (patch) =>
    respond(() => {
      requireLead('修改專案設定');
      if (patch.prefix != null) patch.prefix = patch.prefix.toUpperCase().replace(/[^A-Z0-9]/g, '') || 'TL';
      Object.assign(db.project, patch);
      return db.project;
    }),
};

/** 模擬後端背景索引：進度逐步增加，前端以輪詢取得最新狀態 */
function simulateIndexing(doc: KnowledgeDoc) {
  const timer = setInterval(() => {
    const target = db.docs.find((d) => d.id === doc.id);
    if (!target) return clearInterval(timer);
    target.progress = Math.min(100, target.progress + 8 + Math.floor(Math.random() * 12));
    if (target.progress >= 100) clearInterval(timer);
  }, 300);
}

function addDoc(init: Pick<KnowledgeDoc, 'name' | 'kind' | 'size' | 'isLink'>): KnowledgeDoc {
  const doc: KnowledgeDoc = { id: uid(), progress: 0, chunks: 5 + Math.floor(Math.random() * 30), ...init };
  db.docs.push(doc);
  simulateIndexing(doc);
  return doc;
}

export const docs: DocService = {
  list: () => respond(() => db.docs, 120),
  upload: (files) =>
    respond(() => files.map((f) => addDoc({ name: f.name, kind: guessDocKind(f.name), size: formatSize(f.size), isLink: false }))),
  addLink: (url) =>
    respond(() => {
      const kind = /figma/i.test(url) ? 'Figma' : /notion/i.test(url) ? 'Notion' : /github/i.test(url) ? 'README' : '連結';
      return addDoc({ name: url.replace(/^https?:\/\//, '').slice(0, 40), kind, size: '連結', isLink: true });
    }),
  remove: (id) =>
    respond(() => {
      db.docs = db.docs.filter((d) => d.id !== id);
    }),
  search: (query) => respond(() => searchKnowledge(query), 400),
};

/** 示範模式沒有真正的 GitHub App 安裝流程 */
const githubUnavailable = () =>
  respond(() => {
    throw new ApiError('示範模式無法連結 GitHub，請以 GitHub 登入（./dev.sh full）');
  });

const mockBranchChecks = MOCK_BRANCH_CHECKS();

/** 任務被刪除後，原本對應到它的 branch 檢查回到「無法判斷」，可以重新檢查或再建立任務（規則同後端） */
export function releaseBranchChecksOf(taskId: string) {
  for (const check of mockBranchChecks) {
    if (check.matchedTaskId !== taskId) continue;
    Object.assign(check, {
      matchedTaskId: null,
      status: 'unclear',
      reason: '原本對應的任務已經被刪除，這個 branch 重新檢查。',
    });
  }
}

/** 讓示範資料裡「已新增驗收條件」的任務真的帶有那一條（只做一次），任務卡與驗收分頁才看得到「AI 新增」 */
let aiCriteriaApplied = false;
function applyMockAiCriteria() {
  if (aiCriteriaApplied) return;
  aiCriteriaApplied = true;
  for (const check of mockBranchChecks) {
    const task = check.status === 'criteria_added' && check.matchedTaskId ? db.tasks.find((t) => t.id === check.matchedTaskId) : undefined;
    if (!task) continue;
    task.acceptanceCriteria = [...task.acceptanceCriteria, ...check.addedCriteria];
    task.aiAddedCriteria = [...(task.aiAddedCriteria ?? []), ...check.addedCriteria];
  }
}

export const github: GithubService = {
  installUrl: githubUnavailable,
  completeInstallation: githubUnavailable,
  chooseRepository: githubUnavailable,
  unlink: githubUnavailable,
  sync: githubUnavailable,
  // 示範資料沒有連結 repo：沒有 commit
  taskCommits: () => respond(() => ({ branch: '', commits: [], syncedAt: null })),
  // 示範用的新 branch 檢查；重新檢查會讓失敗的那一筆變成已連結（示範成功的流程）
  branchChecks: () =>
    respond(() => {
      applyMockAiCriteria();
      return mockBranchChecks;
    }),
  recheckBranchCheck: (id) =>
    respond(() => {
      const found = mockBranchChecks.find((c) => c.id === id);
      if (!found) throw new ApiError('找不到這個 branch 的檢查紀錄', 404, 'NOT_FOUND');
      if (found.status === 'failed') {
        Object.assign(found, {
          status: 'unclear',
          reason: 'branch 上只有一個 commit，內容不足以判斷屬於哪個任務；請作者補充 commit 訊息或 PR 說明後重新檢查。',
        });
      }
      found.checkedAt = new Date().toISOString();
      return found;
    }, 600),
  // 示範：從沒有任務可對應的 branch 建立延伸任務（標題取 PR 標題或 branch 名稱；驗收條件示範用的草稿）
  createTaskFromBranch: (id) =>
    respond(() => {
      const found = mockBranchChecks.find((c) => c.id === id);
      if (!found) throw new ApiError('找不到這個 branch 的檢查紀錄', 404, 'NOT_FOUND');
      if (found.status !== 'unassigned' && found.status !== 'unclear') {
        throw new ApiError('這個 branch 已經有對應的任務或處理結果，不能再建立任務', 409, 'INVALID_STATE');
      }
      const user = sessionUser();
      const author = found.authorMemberId ? findMember(found.authorMemberId) : user;
      if (user.role !== 'Leader' && author.id !== user.id) {
        throw new ApiError('只有 branch 的作者或 Leader 可以從這個 branch 建立任務', 403, 'FORBIDDEN');
      }
      const sprint = db.sprints.find((s) => s.status === 'active') ?? db.sprints[0]!;
      const title = found.prTitle?.trim() || found.branch.replace(/^[\w.-]+\//, '').replace(/[-_]+/g, ' ');
      const record = createTaskRecord(db.project, {
        id: looseTaskId(sprint.id),
        sprintId: sprint.id,
        title,
        domain: author.domain,
        storyPoints: 2,
        storyPointsReason: '從 branch 建立時估計',
        assigneeId: author.id,
        state: 'TODO',
        origin: 'human',
        epic: '延伸任務',
        story: `由 branch ${found.branch} 建立`,
        description: `${title}。`,
        acceptanceCriteria: [`${title} 的實作完成並通過測試`, '成果可以在 PR 中檢視'],
      });
      record.branch = found.branch;
      db.tasks.push(record);
      Object.assign(found, {
        status: 'task_created',
        matchedTaskId: record.id,
        reason: `沒有任何任務可以對應這個 branch，已由 ${user.name} 建立延伸任務 ${record.id}，branch 連結到這個任務（沒有更改 branch 名稱）。`,
        checkedAt: new Date().toISOString(),
      });
      const related = db.tasks.find((t) => t.id !== record.id && t.assigneeId !== author.id && t.sprintId === sprint.id);
      // 示範：AI 建議的前置任務已經存成這個任務的 dependsOn（理由「AI 建議」）
      const prerequisite = db.tasks.find(
        (t) => t.id !== record.id && t.sprintId === sprint.id && t.state !== 'DONE' && t.state !== 'DEFERRED' && t.assigneeId !== author.id,
      );
      if (prerequisite) record.dependsOn = [{ id: prerequisite.id, reason: 'AI 建議' }];
      return {
        task: toTask(record),
        check: { ...found },
        overlaps: related
          ? [{ taskId: related.id, title: related.title, assigneeId: related.assigneeId, relation: 'overlap' as const, reason: '示範資料：範圍可能和這個任務有關，請先和負責人確認分工；系統不會修改別人的任務。' }]
          : [],
        usedFallback: !found.prTitle,
        suggestedPrerequisites: prerequisite
          ? [{ taskId: prerequisite.id, title: prerequisite.title, assigneeId: prerequisite.assigneeId, state: prerequisite.state, reason: 'AI 建議' }]
          : [],
      };
    }, 900),
};
