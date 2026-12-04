export interface DiffLine {
  type: 'same' | 'add' | 'del';
  text: string;
}

/** 逐行比較兩份文字（最長共同子序列）：Prompt 的差異顯示用，行數很少所以直接用最單純的做法 */
export function diffLines(a: string[], b: string[]): DiffLine[] {
  const n = a.length;
  const m = b.length;
  const lcs = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      lcs[i]![j] = a[i] === b[j] ? lcs[i + 1]![j + 1]! + 1 : Math.max(lcs[i + 1]![j]!, lcs[i]![j + 1]!);
    }
  }
  const out: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      out.push({ type: 'same', text: a[i]! });
      i++;
      j++;
    } else if (lcs[i + 1]![j]! >= lcs[i]![j + 1]!) {
      out.push({ type: 'del', text: a[i]! });
      i++;
    } else {
      out.push({ type: 'add', text: b[j]! });
      j++;
    }
  }
  for (; i < n; i++) out.push({ type: 'del', text: a[i]! });
  for (; j < m; j++) out.push({ type: 'add', text: b[j]! });
  return out;
}

export const hasChanges = (diff: DiffLine[]) => diff.some((d) => d.type !== 'same');
