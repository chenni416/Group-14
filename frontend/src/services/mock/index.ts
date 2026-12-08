import type { Services } from '../contracts';
import { notifications, planning, sprints, studio, tasks } from './tasks';
import { acceptance, activity, comments, execution, issues, proposals, retros } from './collab';
import { criteria } from './criteria';
import { auth, docs, github, invitations, joinCodes, members, workspace } from './workspace';

export const mockServices: Services = {
  auth,
  members,
  invitations,
  joinCodes,
  workspace,
  docs,
  sprints,
  tasks,
  planning,
  notifications,
  studio,
  execution,
  issues,
  proposals,
  comments,
  acceptance,
  criteria,
  retros,
  github,
  activity,
  // 模擬資料都在同一個瀏覽器裡，沒有別人會改資料，不需要即時更新
  realtime: { subscribe: () => () => undefined },
};
