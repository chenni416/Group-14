import type { Services } from '../contracts';
import { AI_REQUEST, SYNC_REQUEST, data, http } from './client';
import { subscribeRealtime } from './realtimeStream';

/**
 * 真實後端實作。端點為預留的 REST 設計，串接時依後端 OpenAPI 調整即可，
 * UI 元件不需要修改。
 */
export const httpServices: Services = {
  auth: {
    me: () => data(http.get('/me')),
    // 切換身分只有 mock 模式（示範用）；真實登入一律用自己的 GitHub 帳號，UserSwitcher 不會呼叫這裡
    switchUser: () => Promise.reject(new Error('正式環境不能切換身分')),
    updateMe: (input) => data(http.patch('/me', input)),
  },
  members: {
    list: () => data(http.get('/members')),
    invite: (input) => data(http.post('/members', input)),
    update: (id, patch) => data(http.patch(`/members/${id}`, patch)),
    remove: (id) => data(http.delete(`/members/${id}`)),
  },
  invitations: {
    list: () => data(http.get('/invitations')),
    create: (input) => data(http.post('/invitations', input)),
    revoke: (id) => data(http.delete(`/invitations/${id}`)),
    mine: () => data(http.get('/invitations/mine')),
    accept: (id) => data(http.post(`/invitations/${id}/accept`)),
    decline: (id) => data(http.post(`/invitations/${id}/decline`)),
  },
  joinCodes: {
    current: () => data(http.get('/join-codes/current')),
    create: (input) => data(http.post('/join-codes', input)),
    revoke: () => data(http.delete('/join-codes/current')),
    listRequests: () => data(http.get('/join-requests')),
    approve: (id) => data(http.post(`/join-requests/${id}/approve`)),
    reject: (id) => data(http.post(`/join-requests/${id}/reject`)),
    submit: (code) => data(http.post('/join-requests', { code })),
    mine: () => data(http.get('/join-requests/mine')),
    cancel: (id) => data(http.delete(`/join-requests/${id}`)),
  },
  workspace: {
    getOrganization: () => data(http.get('/organization')),
    listProjects: () => data(http.get('/projects')),
    createProject: (input) => data(http.post('/projects', input)),
    deleteProject: (confirmName) => data(http.delete('/project', { data: { confirmName } })),
    getProject: () => data(http.get('/project')),
    updateProject: (patch) => data(http.patch('/project', patch)),
  },
  docs: {
    list: () => data(http.get('/docs')),
    upload: (files) => data(http.post('/docs', { files })),
    addLink: (url) => data(http.post('/docs/links', { url })),
    remove: (id) => data(http.delete(`/docs/${id}`)),
    search: (query) => data(http.get('/docs/search', { params: { q: query } })),
  },
  sprints: {
    list: () => data(http.get('/sprints')),
    defaults: () => data(http.get('/sprints/defaults')),
    create: (input) => data(http.post('/sprints', input)),
    update: (id, patch) => data(http.patch(`/sprints/${id}`, patch)),
    addDocs: (id, files) => data(http.post(`/sprints/${id}/docs`, { files })),
    analyze: (id, minutes) => data(http.post(`/sprints/${id}/analyze`, { minutes }, AI_REQUEST)),
    answer: (id, questionId, answer) => data(http.put(`/sprints/${id}/questions/${questionId}`, { answer })),
    end: (id) => data(http.post(`/sprints/${id}/end`)),
    start: (id) => data(http.post(`/sprints/${id}/start`)),
    burndown: (id) => data(http.get(`/sprints/${id}/burndown`)),
    backlog: () => data(http.get('/backlog')),
    decideBacklog: (id, decision) => data(http.put(`/backlog/${id}/decision`, { decision })),
    removeBacklog: (id) => data(http.delete(`/backlog/${id}`)),
    dependencies: (id) => data(http.get(`/sprints/${id}/dependencies`)),
    generateGoal: (id) => data(http.post(`/sprints/${id}/goal/generate`, undefined, AI_REQUEST)),
    addTask: (id, input) => data(http.post(`/sprints/${id}/tasks`, input)),
  },
  tasks: {
    list: () => data(http.get('/tasks')),
    create: (input) => data(http.post('/tasks', input)),
    update: (id, patch) => data(http.patch(`/tasks/${id}`, patch)),
    remove: (id) => data(http.delete(`/tasks/${id}`)),
    approveDrafts: () => data(http.post('/tasks/drafts/approve')),
    defer: (id) => data(http.post(`/tasks/${id}/defer`)),
    restore: (id) => data(http.post(`/tasks/${id}/restore`)),
    setCarry: (id, input) => data(http.put(`/tasks/${id}/carry`, input)),
    resendCarry: (id, input) => data(http.post(`/tasks/${id}/carry/resend`, input)),
    resend: (id) => data(http.post(`/tasks/${id}/resend`)),
    suggestAssignee: (id) => data(http.post(`/tasks/${id}/suggest-assignee`, undefined, AI_REQUEST)),
    resetReturn: (id) => data(http.post(`/tasks/${id}/reset-return`)),
    revise: (id, input) => data(http.put(`/tasks/${id}/revise`, input)),
    accept: (id) => data(http.post(`/tasks/${id}/accept`)),
    negotiate: (id, input) => data(http.post(`/tasks/${id}/negotiate`, input)),
    confirmPlan: (id, status, note) => data(http.post(`/tasks/${id}/plan-confirm`, { status, note })),
  },
  planning: {
    getSampleMinutes: () => data(http.get('/planning/minutes/sample')),
    generateDraft: (input) => data(http.post('/planning/drafts', input, AI_REQUEST)),
    generateTasks: (input) => data(http.post('/planning/drafts/tasks', input, AI_REQUEST)),
    submitPlan: (draft) => data(http.post('/planning/drafts/submit', draft)),
    // [v0.2 修改] 一併送出 Story 草稿
    askStoryAssistant: (question, storyTitle, stories) =>
      data(http.post('/planning/drafts/chat', { question, storyTitle, stories }, AI_REQUEST)),
    decompose: (sprintId) => data(http.post(`/sprints/${sprintId}/decompose`, undefined, AI_REQUEST)),
    deferSuggested: (sprintId) => data(http.post(`/sprints/${sprintId}/defer-suggested`, undefined, AI_REQUEST)),
    rebalance: (sprintId) => data(http.post(`/sprints/${sprintId}/rebalance`, undefined, AI_REQUEST)),
  },
  notifications: {
    list: () => data(http.get('/notifications')),
    markRead: (id) => data(http.post(`/notifications/${id}/read`)),
    markAllRead: () => data(http.post('/notifications/read-all')),
  },
  studio: {
    getPrompt: (taskId) => data(http.get(`/tasks/${taskId}/prompt`)),
    setPromptVersion: (taskId, version) => data(http.put(`/tasks/${taskId}/prompt/current`, { version })),
    setPromptText: (taskId, lines) => data(http.put(`/tasks/${taskId}/prompt/text`, { lines })),
    generatePrompt: (taskId, criteria) => data(http.post(`/tasks/${taskId}/prompt/generate`, { criteria })),
    getChat: (taskId) => data(http.get(`/tasks/${taskId}/chat`)),
    ask: (taskId, question) => data(http.post(`/tasks/${taskId}/chat`, { question }, AI_REQUEST)),
  },
  execution: {
    list: () => data(http.get('/execution-plans')),
    get: (taskId) => data(http.get(`/tasks/${taskId}/execution-plan`)),
    suggest: (taskId) => data(http.post(`/tasks/${taskId}/execution-plan/suggest`, undefined, AI_REQUEST)),
    save: (taskId, input) => data(http.put(`/tasks/${taskId}/execution-plan`, input)),
    confirm: (taskId) => data(http.post(`/tasks/${taskId}/execution-plan/confirm`)),
    toggleItem: (taskId, itemId) => data(http.post(`/tasks/${taskId}/execution-plan/items/${itemId}/toggle`)),
    toggleCheckpoint: (taskId, checkpointId) => data(http.post(`/tasks/${taskId}/execution-plan/checkpoints/${checkpointId}/toggle`)),
  },
  comments: {
    list: (taskId) => data(http.get(`/tasks/${taskId}/comments`)),
    add: (taskId, input) => data(http.post(`/tasks/${taskId}/comments`, input)),
    markRead: (taskId) => data(http.post(`/tasks/${taskId}/comments/read`)),
  },
  issues: {
    list: () => data(http.get('/issues')),
    report: (input) => data(http.post('/issues', input)),
    assign: (id, ownerId) => data(http.post(`/issues/${id}/assign`, { ownerId })),
    respond: (id, text) => data(http.post(`/issues/${id}/respond`, { text })),
    resolve: (id) => data(http.post(`/issues/${id}/resolve`)),
    replan: (id) => data(http.post(`/issues/${id}/replan`)),
  },
  proposals: {
    list: () => data(http.get('/proposals')),
    create: (input) => data(http.post('/proposals', input)),
    comment: (id, text) => data(http.post(`/proposals/${id}/comments`, { text })),
    decide: (id, input) => data(http.post(`/proposals/${id}/decide`, input)),
  },
  acceptance: {
    check: (taskId) => data(http.post(`/tasks/${taskId}/acceptance/check`, undefined, AI_REQUEST)),
    records: (taskId) => data(http.get(`/tasks/${taskId}/acceptance/records`)),
  },
  criteria: {
    list: (taskId) => data(http.get(`/tasks/${taskId}/criteria/changes`)),
    propose: (taskId, input) => data(http.post(`/tasks/${taskId}/criteria/changes`, input)),
    decide: (taskId, changeId, accept, note = '') =>
      data(http.post(`/tasks/${taskId}/criteria/changes/${changeId}/decision`, { accept, note })),
  },
  activity: {
    list: () => data(http.get('/activity')),
  },
  realtime: {
    subscribe: (handlers, projectId) => subscribeRealtime(handlers, { projectId }),
  },
  retros: {
    get: (sprintId) => data(http.get(`/sprints/${sprintId}/retro`)),
    list: () => data(http.get('/retros')),
    submitEntry: (sprintId, input) => data(http.post(`/sprints/${sprintId}/retro/entries`, input)),
    addAction: (sprintId, input) => data(http.post(`/sprints/${sprintId}/retro/actions`, input)),
    toggleAction: (sprintId, actionId) => data(http.post(`/sprints/${sprintId}/retro/actions/${actionId}/toggle`)),
    close: (sprintId) => data(http.post(`/sprints/${sprintId}/retro/close`)),
  },
  github: {
    installUrl: () => data(http.get('/github/install-url')),
    completeInstallation: (input) => data(http.post('/github/installations', input)),
    chooseRepository: (repoFullName) => data(http.put('/github/repository', { repoFullName })),
    unlink: () => data(http.delete('/github/repository')),
    sync: () => data(http.post('/github/sync', undefined, SYNC_REQUEST)),
    taskCommits: (taskId) => data(http.get(`/tasks/${taskId}/commits`)),
  },
};
