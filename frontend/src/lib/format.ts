export function relativeTime(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return '';
  const minutes = (now - new Date(iso).getTime()) / 60_000;
  if (minutes < 1) return '剛剛';
  if (minutes < 60) return `${Math.round(minutes)} 分鐘前`;
  const hours = minutes / 60;
  if (hours < 24) return `${Math.round(hours)} 小時前`;
  return `${Math.floor(hours / 24)} 天前`;
}

/** 本機時間的絕對時間，例如 2026/12/08 14:03；沒有時間或格式錯誤時回傳空字串 */
export function absoluteTime(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}/${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export const sum = (values: number[]) => values.reduce((a, b) => a + b, 0);

export const mention = (name: string | undefined) => `@${name ?? '未知成員'}`;
