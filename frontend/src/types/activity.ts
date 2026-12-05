/** Dashboard 的最新動態，對應後端 app/schemas/activity.py */
export type ActivityType = 'done' | 'pr' | 'review' | 'claim';

export interface Activity {
  id: string;
  /** 做這件事的專案成員；PR 作者不是專案成員時為 null，名字看 actorName */
  memberId: string | null;
  actorName: string;
  type: ActivityType;
  /** 任務編號；PR 沒有對應任務時為空字串 */
  taskId: string;
  text: string;
  /** 發生時間（ISO 8601） */
  at: string;
}
