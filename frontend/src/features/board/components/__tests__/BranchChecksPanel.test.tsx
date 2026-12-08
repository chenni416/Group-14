/**
 * 新 branch 檢查面板：每種狀態都能顯示、重新檢查的成功／載入中／失敗重試、點任務開啟詳情。
 * 只把 api.github 換成可控制的假回應，不會呼叫後端或 AI。
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/services';
import { deferred } from '@/test/deferred';
import { ApiError, type BranchCheck, type BranchCheckStatus } from '@/types';
import { BranchChecksPanel } from '../BranchChecksPanel';

vi.mock('@/services', () => ({
  USE_MOCK: false,
  api: { github: { branchChecks: vi.fn(), recheckBranchCheck: vi.fn() } },
}));

const list = vi.mocked(api.github.branchChecks);
const recheck = vi.mocked(api.github.recheckBranchCheck);

const make = (status: BranchCheckStatus, over: Partial<BranchCheck> = {}): BranchCheck => ({
  id: `bc-${status}`,
  branch: `feat/${status}-branch`,
  branchUrl: `https://github.com/o/r/tree/feat/${status}-branch`,
  authorLogin: 'alice',
  authorMemberId: 'm1',
  prNumber: null,
  prTitle: null,
  status,
  matchedTaskId: null,
  addedCriteria: [],
  conflictTaskIds: [],
  reason: `${status} 的理由`,
  checkedAt: '2026-12-08T06:03:00Z',
  createdAt: '2026-12-08T06:00:00Z',
  ...over,
});

const ALL: [BranchCheckStatus, string][] = [
  ['pending', '檢查中'],
  ['linked', '已連結任務'],
  ['criteria_added', '已新增驗收條件'],
  ['conflict', '與其他任務衝突'],
  ['needs_attention', '需要確認'],
  ['unassigned', '找不到對應成員'],
  ['failed', '檢查失敗'],
  ['unclear', '無法判斷'],
];

function renderPanel(ui: ReactNode = <BranchChecksPanel onOpenTask={() => {}} />) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe('BranchChecksPanel（新 branch 檢查）', () => {
  beforeEach(() => {
    list.mockReset();
    recheck.mockReset();
  });

  it('每種狀態都顯示文字標籤（不只靠顏色）、branch 連結與理由', async () => {
    list.mockResolvedValue(ALL.map(([s]) => make(s)));
    renderPanel();

    for (const [status, label] of ALL) {
      expect(await screen.findByText(label)).toBeInTheDocument();
      expect(screen.getByText(`${status} 的理由`)).toBeInTheDocument();
      const link = screen.getByRole('link', { name: `在 GitHub 查看 branch feat/${status}-branch` });
      expect(link).toHaveAttribute('href', `https://github.com/o/r/tree/feat/${status}-branch`);
      expect(link).toHaveAttribute('target', '_blank');
    }
  });

  it('顯示 PR 標題、新增的驗收條件、衝突的任務與 AI 檢查時間，並說明 AI 不會改 branch 名稱', async () => {
    list.mockResolvedValue([
      make('criteria_added', { prNumber: 36, prTitle: '為 AI 呼叫加上速率限制', matchedTaskId: 'S-213', addedCriteria: ['超過速率限制時回傳 429'] }),
      make('conflict', { conflictTaskIds: ['S-221', 'S-232'] }),
    ]);
    renderPanel();

    expect(await screen.findByText(/PR #36/)).toBeInTheDocument();
    expect(screen.getByText(/為 AI 呼叫加上速率限制/)).toBeInTheDocument();
    expect(screen.getByText('新增到任務：')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'S-213' })).toBeInTheDocument();
    expect(screen.getByText('超過速率限制時回傳 429')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'S-221' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'S-232' })).toBeInTheDocument();
    expect(screen.getAllByText(/AI 檢查於 2026\/12\/08/).length).toBe(2);
    expect(screen.getByText(/不會更改 branch 名稱/)).toBeInTheDocument();
  });

  it('點任務編號會通知上層開啟任務詳情', async () => {
    list.mockResolvedValue([make('linked', { matchedTaskId: 'S-241' })]);
    const onOpenTask = vi.fn();
    const user = userEvent.setup();
    renderPanel(<BranchChecksPanel onOpenTask={onOpenTask} />);

    await user.click(await screen.findByRole('button', { name: 'S-241' }));
    expect(onOpenTask).toHaveBeenCalledWith('S-241');
  });

  it('還沒有檢查過時顯示提示；沒有任何 branch 時顯示空狀態', async () => {
    list.mockResolvedValueOnce([make('failed', { checkedAt: null })]);
    const { unmount } = renderPanel();
    expect(await screen.findByText('還沒有檢查過')).toBeInTheDocument();
    unmount();

    list.mockResolvedValueOnce([]);
    renderPanel();
    expect(await screen.findByText('沒有新的 branch')).toBeInTheDocument();
  });

  it('重新檢查成功：呼叫 API，並重新讀取列表', async () => {
    list.mockResolvedValue([make('failed')]);
    recheck.mockResolvedValueOnce(make('linked'));
    const user = userEvent.setup();
    renderPanel();

    await user.click(await screen.findByRole('button', { name: '重新檢查 feat/failed-branch' }));
    expect(recheck).toHaveBeenCalledWith('bc-failed');
    await waitFor(() => expect(list.mock.calls.length).toBeGreaterThan(1));
  });

  it('重新檢查載入中：只有那一筆停用，其他筆不受影響，也不能重複送出', async () => {
    list.mockResolvedValue([make('failed'), make('unclear')]);
    const pending = deferred<BranchCheck>();
    recheck.mockReturnValueOnce(pending.promise);
    const user = userEvent.setup();
    renderPanel();

    const button = await screen.findByRole('button', { name: '重新檢查 feat/failed-branch' });
    await user.click(button);
    expect(button).toBeDisabled();
    expect(screen.getByRole('button', { name: '重新檢查 feat/unclear-branch' })).toBeEnabled();
    await user.click(button);
    expect(recheck).toHaveBeenCalledTimes(1);

    pending.resolve(make('linked'));
    await waitFor(() => expect(button).toBeEnabled());
  });

  it('重新檢查失敗：顯示錯誤與「再試一次」，按下後成功', async () => {
    list.mockResolvedValue([make('failed')]);
    recheck.mockRejectedValueOnce(new ApiError('AI 回應逾時', 504, 'AI_TIMEOUT')).mockResolvedValueOnce(make('linked'));
    const user = userEvent.setup();
    renderPanel();

    await user.click(await screen.findByRole('button', { name: '重新檢查 feat/failed-branch' }));
    expect(await screen.findByText('重新檢查沒有成功')).toBeInTheDocument();
    expect(screen.getByText('AI 回應逾時')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '再試一次 feat/failed-branch' }));
    await waitFor(() => expect(screen.queryByText('重新檢查沒有成功')).not.toBeInTheDocument());
    expect(recheck).toHaveBeenCalledTimes(2);
  });

  it('讀取列表失敗：顯示錯誤，按「再試一次」重新讀取', async () => {
    list.mockRejectedValueOnce(new ApiError('讀取失敗', 500, 'INTERNAL')).mockResolvedValueOnce([make('linked')]);
    const user = userEvent.setup();
    renderPanel();

    expect(await screen.findByText('讀取檢查結果失敗')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '再試一次' }));
    expect(await screen.findByText('已連結任務')).toBeInTheDocument();
  });
});
