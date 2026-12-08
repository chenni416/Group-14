import type {
  AcceptanceCheck,
  Activity,
  AcceptanceItem,
  AcceptanceRecord,
  CriteriaChange,
  CriteriaChangeInput,
  AddRetroActionInput,
  BacklogDecision,
  BacklogItem,
  BurndownPoint,
  ChatMessage,
  AddCommentInput,
  CreateInvitationInput,
  CreateJoinCodeInput,
  CompleteInstallationInput,
  CreateProjectInput,
  CreateProposalInput,
  CreateSprintInput,
  AddSprintTaskInput,
  CreateTaskInput,
  DecideProposalInput,
  Dependency,
  ExecutionPlan,
  GenerateDraftInput,
  GenerateTasksInput,
  InviteMemberInput,
  Invitation,
  Issue,
  JoinCode,
  JoinRequest,
  LinkResult,
  KnowledgeDoc,
  Member,
  NegotiateInput,
  NewSprintDefaults,
  Notification,
  Organization,
  PlanningDraft,
  Project,
  ProjectSummary,
  PromptState,
  Proposal,
  TaskComment,
  ReportIssueInput,
  Retro,
  ReviewPolicy,
  SaveExecutionPlanInput,
  ReviseTaskInput,
  SearchHit,
  SetCarryInput,
  Sprint,
  StoryDraft,
  SubmitDeliveryInput,
  SubmitRetroEntryInput,
  SyncResult,
  Task,
  TaskCommits,
  TaskDraft,
  UpdateMeInput,
  UpdateMemberInput,
  UpdateProjectInput,
  UpdateSprintInput,
  UpdateTaskInput,
  UploadDocInput,
} from '@/types';

/**
 * 前端與後端之間的契約。UI 只依賴這些介面，
 * 由 services/index.ts 決定使用 mock 或 http 實作。
 */
export interface AuthService {
  me(): Promise<Member>;
  /** 開發用：切換示範身分（真實後端改為重新登入） */
  switchUser(memberId: string): Promise<Member>;
  /** 修改自己的顯示名稱（GitHub 登入模式） */
  updateMe(input: UpdateMeInput): Promise<Member>;
}

export interface MemberService {
  list(): Promise<Member[]>;
  invite(input: InviteMemberInput): Promise<Member>;
  update(id: string, patch: UpdateMemberInput): Promise<Member>;
  /** Leader 把成員移出目前的專案（成員帳號不受影響） */
  remove(id: string): Promise<void>;
}

export interface WorkspaceService {
  getOrganization(): Promise<Organization>;
  /** 我參與的專案（最近加入的在前） */
  listProjects(): Promise<ProjectSummary[]>;
  /** 建立專案，建立的人成為 Leader */
  createProject(input: CreateProjectInput): Promise<ProjectSummary>;
  getProject(): Promise<Project>;
  updateProject(patch: UpdateProjectInput): Promise<Project>;
  /** Leader 刪除目前的專案；confirmName 需與專案名稱相同 */
  deleteProject(confirmName: string): Promise<void>;
}

export interface DocService {
  list(): Promise<KnowledgeDoc[]>;
  upload(files: UploadDocInput[]): Promise<KnowledgeDoc[]>;
  addLink(url: string): Promise<KnowledgeDoc>;
  remove(id: string): Promise<void>;
  search(query: string): Promise<SearchHit[]>;
}

export interface SprintService {
  list(): Promise<Sprint[]>;
  /** 建立 Sprint 對話框的預設值（日期、Capacity、已帶入延續事項的會議紀錄） */
  defaults(): Promise<NewSprintDefaults>;
  create(input: CreateSprintInput): Promise<Sprint>;
  update(id: number, patch: UpdateSprintInput): Promise<Sprint>;
  addDocs(id: number, files: UploadDocInput[]): Promise<Sprint>;
  /** ① 輸入：AI 分析會議紀錄，產生待釐清問題，回傳未回答數 */
  analyze(id: number, minutes: string): Promise<{ unanswered: number }>;
  answer(id: number, questionId: string, answer: string): Promise<Sprint>;
  /** G7：結束進行中的 Sprint 並開啟回顧，回傳未完成任務數 */
  end(id: number): Promise<{ unfinished: number }>;
  /** 啟動 Sprint：上個 Sprint 的未完成任務依選擇帶入或延後 */
  start(id: number): Promise<{ carriedOver: number; deferred: number }>;
  burndown(id: number): Promise<BurndownPoint[]>;
  /** 延續事項（下次建立 Sprint 時自動帶入會議紀錄） */
  backlog(): Promise<BacklogItem[]>;
  /** 上輪統整：延續事項納入本輪、繼續保留或移除（移除在啟動 Sprint 時生效） */
  decideBacklog(id: string, decision: BacklogDecision | null): Promise<BacklogItem>;
  removeBacklog(id: string): Promise<void>;
  /** AI 相依性分析：本次任務與上一個 Sprint 的相依性 */
  dependencies(id: number): Promise<Dependency[]>;
  /** S-251：Sprint Goal 未填寫時，AI 依本輪 Story 與 Task 產生一句並寫回；已填寫時不覆蓋（409 GOAL_ALREADY_SET） */
  generateGoal(id: number): Promise<Sprint>;
  /** 手動新增任務：所有成員都可以（成員只能指派給自己）；進行中的 Sprint 直接進 To Do，規劃中的直接算已接受 */
  addTask(id: number, input: AddSprintTaskInput): Promise<Task>;
}

/**
 * Reviewer 對每條驗收條件的判斷（沿用 AI 時為 null）。
 * ai、evidence 是 Reviewer 審查時看到的 AI 判斷與證據，後端原樣存進驗收紀錄（AI 檢查不保存，審查時也不重算）。
 */
export type ReviewItemsInput = (Pick<AcceptanceItem, 'reviewer' | 'note'> & Partial<Pick<AcceptanceItem, 'ai' | 'evidence'>>)[];

export interface ReviewResult {
  completed: boolean;
  approvals: number;
  required: number;
}

export interface TaskService {
  list(): Promise<Task[]>;
  create(input: CreateTaskInput): Promise<Task>;
  update(id: string, patch: UpdateTaskInput): Promise<Task>;
  remove(id: string): Promise<void>;
  /** 核准所有草稿並發送指派邀請（會先做核准前檢查），回傳數量 */
  approveDrafts(): Promise<{ count: number }>;
  /** 延後到下個 Sprint（記錄到延續事項） */
  defer(id: string): Promise<Task>;
  restore(id: string): Promise<Task>;
  /** 上輪未完成的任務：帶入本輪（可改派，啟動 Sprint 時套用）或延後；送出派工後不能再改 */
  setCarry(id: string, input: SetCarryInput): Promise<Task>;
  /** 成員協商退回帶入／延後決定後，Leader 修改並重新發送確認 */
  resendCarry(id: string, input: SetCarryInput): Promise<Task>;
  /** 協商退回：修改後發送給目前負責人（可以是原成員） */
  resend(id: string): Promise<{ task: Task; changes: string[] }>;
  /** 協商退回：AI 重新建議負責人（排除提出協商的成員） */
  suggestAssignee(id: string): Promise<{ task: Task; fits: boolean }>;
  /** 協商退回：復原到退回當下的內容 */
  resetReturn(id: string): Promise<Task>;
  /** 協商退回後編輯任務並重新發送指派邀請（回到待確認） */
  revise(id: string, input: ReviseTaskInput): Promise<Task>;
  accept(id: string): Promise<Task>;
  negotiate(id: string, input: NegotiateInput): Promise<Task>;
  claimReview(id: string): Promise<Task>;
  startDevelopment(id: string): Promise<Task>;
  /** G5：送審時一併提交交付內容（PR 連結只是文字，不串 GitHub） */
  submitForReview(id: string, delivery?: SubmitDeliveryInput): Promise<Task>;
  /** G5：核准；帶入 items 時一併記錄逐條驗收判斷與證據 */
  approveReview(id: string, items?: ReviewItemsInput): Promise<ReviewResult>;
  requestChanges(id: string, note: string, items?: ReviewItemsInput): Promise<Task>;
  /** Leader 對「PR 合併就自動完成、還沒審查過」的任務補上審查紀錄 */
  retroactiveReview(id: string, note: string, items?: ReviewItemsInput): Promise<Task>;
  /** G2：成員對延後或調整的回覆 */
  confirmPlan(id: string, status: 'agree' | 'object', note: string): Promise<Task>;
  updatePolicy(id: string, policy: ReviewPolicy): Promise<Task>;
}

export interface PlanningService {
  getSampleMinutes(): Promise<string>;
  /** AI 分析會議紀錄，產生 Story 切分草稿（尚未拆解 Task，供 Leader 審核） */
  generateDraft(input: GenerateDraftInput): Promise<PlanningDraft>;
  /** 依確認後的 Story 拆解 Task（全部未指派） */
  generateTasks(input: GenerateTasksInput): Promise<TaskDraft[]>;
  /** 核准規劃：建立任務並發送指派邀請，回傳任務數 */
  submitPlan(draft: PlanningDraft): Promise<{ count: number }>;
  /** 與 AI 對話微調 Story 切分，回傳回覆文字 */
  /** [v0.2 修改] 帶上目前的 Story 草稿，後端才看得到 Story（草稿只存在前端） */
  askStoryAssistant(question: string, storyTitle: string | null, stories?: StoryDraft[]): Promise<string>;
  /** ② AI 拆解規劃中 Sprint 的會議紀錄（待釐清問題需全部回答），回傳新增數 */
  decompose(sprintId: number): Promise<{ created: number }>;
  /** 依 AI 容量建議延後任務 */
  deferSuggested(sprintId: number): Promise<{ deferred: number }>;
  /** AI 重新平衡指派：只調整 Leader 沒動過的 AI 草稿 */
  rebalance(sprintId: number): Promise<{ updated: number }>;
}

export interface NotificationService {
  /** 目前登入者的通知 */
  list(): Promise<Notification[]>;
  markRead(id: string): Promise<void>;
  markAllRead(): Promise<void>;
}

/** 即時更新的回呼：收到對應的變動時呼叫，畫面據此重新讀取資料 */
export interface RealtimeHandlers {
  /** 我的通知有變動 */
  onNotifications?: () => void;
  /** 目前專案的任務、Sprint、延續事項有變動 */
  onProject?: () => void;
}

export interface RealtimeService {
  /**
   * 即時更新（S-242）：訂閱我的通知與目前專案（projectId）的變動，斷線會自動重連並補上錯過的變動。
   * 回傳取消訂閱的函式；切換專案時要取消後重新訂閱。
   */
  subscribe(handlers: RealtimeHandlers, projectId: string | null): () => void;
}

export interface StudioService {
  getPrompt(taskId: string): Promise<PromptState>;
  setPromptVersion(taskId: string, version: number): Promise<PromptState>;
  /** 修改整份 Prompt（或套用 AI 建議的修改）：存成新版本，原本的版本保留 */
  setPromptText(taskId: string, lines: string[]): Promise<PromptState>;
  /** 依選擇的驗收條件（0 起算的位置；null 代表全部）產生新版本的 Prompt */
  generatePrompt(taskId: string, criteria: number[] | null): Promise<PromptState>;
  getChat(taskId: string): Promise<ChatMessage[]>;
  ask(taskId: string, question: string): Promise<ChatMessage>;
}

/** G3：成員的執行計畫 */
export interface ExecutionService {
  list(): Promise<ExecutionPlan[]>;
  get(taskId: string): Promise<ExecutionPlan | null>;
  /** AI 依任務規格、依賴與專案文件產生計畫建議（尚未確認） */
  suggest(taskId: string): Promise<ExecutionPlan>;
  save(taskId: string, input: SaveExecutionPlanInput): Promise<ExecutionPlan>;
  confirm(taskId: string): Promise<ExecutionPlan>;
  toggleItem(taskId: string, itemId: string): Promise<ExecutionPlan>;
  toggleCheckpoint(taskId: string, checkpointId: string): Promise<ExecutionPlan>;
}

/** G4：問題回報（Report → Assign Owner → Respond → Resolve / Replan） */
export interface IssueService {
  list(): Promise<Issue[]>;
  report(input: ReportIssueInput): Promise<Issue>;
  assign(id: string, ownerId: string): Promise<Issue>;
  respond(id: string, text: string): Promise<Issue>;
  resolve(id: string): Promise<Issue>;
  replan(id: string): Promise<Issue>;
}

/** G4：提案（任何人可提案與留言，Leader 決策） */
export interface ProposalService {
  list(): Promise<Proposal[]>;
  create(input: CreateProposalInput): Promise<Proposal>;
  comment(id: string, text: string): Promise<Proposal>;
  decide(id: string, input: DecideProposalInput): Promise<Proposal>;
}

/** 任務留言區（單層留言串，@ 標注會通知對方） */
export interface CommentService {
  list(taskId: string): Promise<TaskComment[]>;
  add(taskId: string, input: AddCommentInput): Promise<TaskComment>;
  /** 把目前登入者在這項任務的 @ 通知標為已處理 */
  markRead(taskId: string): Promise<void>;
}

/** G5：AI 驗收檢查與驗收紀錄 */
/** 驗收條件的修改：Leader 直接生效，負責人與審查者變成等 Leader 決定的建議 */
export interface CriteriaService {
  list(taskId: string): Promise<CriteriaChange[]>;
  propose(taskId: string, input: CriteriaChangeInput): Promise<CriteriaChange>;
  decide(taskId: string, changeId: string, accept: boolean, note?: string): Promise<CriteriaChange>;
}

export interface AcceptanceService {
  check(taskId: string): Promise<AcceptanceCheck>;
  /** 勾選或取消勾選一條驗收條件（負責人與審查者都可以） */
  setTick(taskId: string, index: number, checked: boolean): Promise<Task>;
  records(taskId: string): Promise<AcceptanceRecord[]>;
}

/** G7：Sprint 回顧與改善行動 */
export interface RetroService {
  get(sprintId: number): Promise<Retro>;
  list(): Promise<Retro[]>;
  submitEntry(sprintId: number, input: SubmitRetroEntryInput): Promise<Retro>;
  addAction(sprintId: number, input: AddRetroActionInput): Promise<Retro>;
  toggleAction(sprintId: number, actionId: string): Promise<Retro>;
  close(sprintId: number): Promise<Retro>;
}

/** 用 GitHub 帳號邀請成員：Leader 建立、對方在加入專案頁接受（不寄信） */
export interface InvitationService {
  /** 目前專案的邀請（Leader） */
  list(): Promise<Invitation[]>;
  create(input: CreateInvitationInput): Promise<Invitation>;
  revoke(id: string): Promise<void>;
  /** 寄給我、還沒處理的邀請 */
  mine(): Promise<Invitation[]>;
  /** 接受後回傳加入的專案 id */
  accept(id: string): Promise<{ projectId: string }>;
  decline(id: string): Promise<void>;
}

/** 邀請碼加入：Leader 產生邀請碼，成員輸入後送出申請，Leader 同意才加入 */
export interface JoinCodeService {
  /** 目前有效的邀請碼（Leader）；沒有時為 null */
  current(): Promise<JoinCode | null>;
  /** 產生新的邀請碼，同時停用舊的（Leader） */
  create(input: CreateJoinCodeInput): Promise<JoinCode>;
  revoke(): Promise<void>;
  /** 待審核的加入申請（Leader） */
  listRequests(): Promise<JoinRequest[]>;
  approve(id: string): Promise<void>;
  reject(id: string): Promise<void>;
  /** 輸入邀請碼送出加入申請 */
  submit(code: string): Promise<JoinRequest>;
  /** 我送出、還在等待審核的申請 */
  mine(): Promise<JoinRequest[]>;
  cancel(id: string): Promise<void>;
}

/** GitHub repo 連結（Leader；流程見 backend/app/services/github_link.py） */
export interface GithubService {
  /** GitHub App 安裝網址（含簽章過的 state） */
  installUrl(): Promise<{ url: string }>;
  /** 安裝完成後回到 /github/callback：驗證並綁定 repo */
  completeInstallation(input: CompleteInstallationInput): Promise<LinkResult>;
  /** 從授權的 repo 中選擇要連結的 */
  chooseRepository(repoFullName: string): Promise<LinkResult>;
  unlink(): Promise<void>;
  /** 同步 branch、commit、PR，並推進任務狀態。平常由 webhook 自動同步，畫面上沒有按鈕；保留作為漏掉事件時的補救 */
  sync(): Promise<SyncResult>;
  /** 任務 branch 上的 commit */
  taskCommits(taskId: string): Promise<TaskCommits>;
}

export interface ActivityService {
  /** 目前專案的最新動態（新的在前） */
  list(): Promise<Activity[]>;
}

export interface Services {
  auth: AuthService;
  members: MemberService;
  invitations: InvitationService;
  joinCodes: JoinCodeService;
  workspace: WorkspaceService;
  docs: DocService;
  sprints: SprintService;
  tasks: TaskService;
  planning: PlanningService;
  notifications: NotificationService;
  studio: StudioService;
  execution: ExecutionService;
  issues: IssueService;
  proposals: ProposalService;
  comments: CommentService;
  acceptance: AcceptanceService;
  criteria: CriteriaService;
  retros: RetroService;
  github: GithubService;
  activity: ActivityService;
  realtime: RealtimeService;
}
