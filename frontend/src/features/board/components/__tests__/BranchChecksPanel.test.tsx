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
import { ApiError, type BranchCheck, type BranchCheckStatus, type CreateTaskFromBranchResult, type Task } from '@/types';
import { BranchChecksPanel } from '../BranchChecksPanel';

vi.mock('@/services', () => ({
  USE_MOCK: false,
  api: { github: { branchChecks: vi.fn(), recheckBranchCheck: vi.fn(), createTaskFromBranch: vi.fn() } },
}));

const list = vi.mocked(api.github.branchChecks);
const recheck = vi.mocked(api.github.recheckBranchCheck);
const createTask = vi.mocked(api.github.createTaskFromBranch);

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
  ['task_created', '已建立任務'],
];

function renderPanel(ui: ReactNode = <BranchChecksPanel onOpenTask={() => {}} />) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe('BranchChecksPanel（新 branch 檢查）', () => {
  beforeEach(() => {
    list.mockReset();
    recheck.mockReset();
    createTask.mockReset();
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

  it('重新檢查被限制次數（429）：顯示「太頻繁、請等一分鐘」，仍然可以再試', async () => {
    list.mockResolvedValue([make('failed')]);
    recheck.mockRejectedValueOnce(new ApiError('AI 服務目前較忙碌，請稍後再試', 429, 'AI_RATE_LIMITED'));
    const user = userEvent.setup();
    renderPanel();
    await user.click(await screen.findByRole('button', { name: /重新檢查/ }));
    expect(await screen.findByText(/AI 服務目前較忙碌/)).toBeInTheDocument();
    expect(screen.getByText('AI 檢查太頻繁了，請等一分鐘再試')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /再試一次/ })).toBeEnabled();
  });

  it('讀取列表失敗：顯示錯誤，按「再試一次」重新讀取', async () => {
    list.mockRejectedValueOnce(new ApiError('讀取失敗', 500, 'INTERNAL')).mockResolvedValueOnce([make('linked')]);
    const user = userEvent.setup();
    renderPanel();

    expect(await screen.findByText('讀取檢查結果失敗')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '再試一次' }));
    expect(await screen.findByText('已連結任務')).toBeInTheDocument();
  });

  describe('從 branch 建立任務', () => {
    const created = (over: Partial<CreateTaskFromBranchResult> = {}): CreateTaskFromBranchResult => ({
      task: { id: 'S-301', title: '登入頁改版', epic: '延伸任務' } as Task,
      check: make('task_created', { matchedTaskId: 'S-301' }),
      overlaps: [],
      usedFallback: false,
      ...over,
    });

    it('只有找不到對應成員（unassigned）與無法判斷（unclear）的 branch 有「建立任務」', async () => {
      list.mockResolvedValue(ALL.map(([st]) => make(st)));
      renderPanel();
      await screen.findByText('已建立任務');
      expect(screen.getAllByRole('button', { name: /^建立任務：/ })).toHaveLength(2);
      expect(screen.getByRole('button', { name: '建立任務：feat/unassigned-branch' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: '建立任務：feat/unclear-branch' })).toBeInTheDocument();
      for (const st of ['pending', 'linked', 'criteria_added', 'conflict', 'needs_attention', 'failed', 'task_created']) {
        expect(screen.queryByRole('button', { name: `建立任務：feat/${st}-branch` })).toBeNull();
      }
    });

    it('建立成功：呼叫 API、顯示新任務連結，點任務會開啟詳情，並重新讀取列表', async () => {
      list.mockResolvedValue([make('unassigned')]);
      createTask.mockResolvedValueOnce(created());
      const onOpenTask = vi.fn();
      const user = userEvent.setup();
      renderPanel(<BranchChecksPanel onOpenTask={onOpenTask} />);

      await user.click(await screen.findByRole('button', { name: '建立任務：feat/unassigned-branch' }));
      expect(createTask).toHaveBeenCalledWith('bc-unassigned');
      expect(await screen.findByText(/已建立延伸任務/)).toBeInTheDocument();
      expect(screen.getByText(/沒有更改 branch 名稱/)).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: 'S-301' }));
      expect(onOpenTask).toHaveBeenCalledWith('S-301');
      await waitFor(() => expect(list.mock.calls.length).toBeGreaterThan(1));
    });

    it('建立中：只有那一筆停用，不能重複送出', async () => {
      list.mockResolvedValue([make('unassigned'), make('unclear')]);
      const pending = deferred<CreateTaskFromBranchResult>();
      createTask.mockReturnValueOnce(pending.promise);
      const user = userEvent.setup();
      renderPanel();

      const button = await screen.findByRole('button', { name: '建立任務：feat/unassigned-branch' });
      await user.click(button);
      expect(button).toBeDisabled();
      expect(screen.getByRole('button', { name: '建立任務：feat/unclear-branch' })).toBeEnabled();
      await user.click(button);
      expect(createTask).toHaveBeenCalledTimes(1);

      pending.resolve(created());
      await waitFor(() => expect(button).toBeEnabled());
    });

    it('建立時 AI 發現重疊的任務：列出關係與理由，並說明不會修改別人的任務；AI 草擬不可用時說明改用 PR／commit', async () => {
      list.mockResolvedValue([make('unclear')]);
      createTask.mockResolvedValueOnce(
        created({
          usedFallback: true,
          overlaps: [{ taskId: 'S-221', title: '雙欄介面', assigneeId: 'm2', relation: 'overlap', reason: '都在改規劃頁排版' }],
        }),
      );
      const user = userEvent.setup();
      renderPanel();

      await user.click(await screen.findByRole('button', { name: '建立任務：feat/unclear-branch' }));
      expect(await screen.findByText('範圍重疊')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'S-221' })).toBeInTheDocument();
      expect(screen.getByText('都在改規劃頁排版')).toBeInTheDocument();
      expect(screen.getByText(/不會修改別人的任務/)).toBeInTheDocument();
      expect(screen.getByText(/AI 草擬暫時無法使用/)).toBeInTheDocument();
    });

    it('AI 建議的前置任務已存成依賴：列出並說明只記在新任務上；舊版後端沒有這個欄位時不顯示', async () => {
      list.mockResolvedValue([make('unassigned'), make('unclear')]);
      createTask
        .mockResolvedValueOnce(
          created({
            suggestedPrerequisites: [{ taskId: 'S-215', title: '登入 API', assigneeId: 'm2', state: 'IN_PROGRESS', reason: 'AI 建議' }],
          }),
        )
        .mockResolvedValueOnce(created());
      const onOpenTask = vi.fn();
      const user = userEvent.setup();
      renderPanel(<BranchChecksPanel onOpenTask={onOpenTask} />);

      await user.click(await screen.findByRole('button', { name: '建立任務：feat/unassigned-branch' }));
      expect(await screen.findByText(/AI 建議的前置任務已加入/)).toBeInTheDocument();
      expect(screen.getByText('登入 API')).toBeInTheDocument();
      expect(screen.getByText(/不會修改別人的任務/)).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: 'S-215' }));
      expect(onOpenTask).toHaveBeenCalledWith('S-215');

      await user.click(screen.getByRole('button', { name: '建立任務：feat/unclear-branch' }));
      await waitFor(() => expect(createTask).toHaveBeenCalledTimes(2));
      await waitFor(() => expect(screen.getAllByText(/已建立延伸任務/)).toHaveLength(2));
      expect(screen.getAllByText(/AI 建議的前置任務已加入/)).toHaveLength(1);
    });

    it('AI 檢查次數已達上限而改用 PR／commit 草擬：顯示說明與後端記錄的原因', async () => {
      list.mockResolvedValue([make('unclear')]);
      createTask.mockResolvedValueOnce(
        created({ usedFallback: true, check: make('task_created', { matchedTaskId: 'S-301', reason: 'AI 檢查次數已達上限，標題改用 PR 標題。' }) }),
      );
      const user = userEvent.setup();
      renderPanel();
      await user.click(await screen.findByRole('button', { name: '建立任務：feat/unclear-branch' }));
      expect(await screen.findByText(/AI 檢查次數已達上限，標題改用 PR 標題。/)).toBeInTheDocument();
      expect(screen.getByText(/AI 草擬暫時無法使用/)).toBeInTheDocument();
    });

    it('失敗（例如 403）：顯示後端的原因與「再試一次」，按下後成功', async () => {
      list.mockResolvedValue([make('unassigned', { authorMemberId: 'm9' })]);
      createTask
        .mockRejectedValueOnce(new ApiError('只有 branch 的作者或 Leader 可以從這個 branch 建立任務', 403, 'FORBIDDEN'))
        .mockResolvedValueOnce(created());
      const user = userEvent.setup();
      renderPanel();

      await user.click(await screen.findByRole('button', { name: '建立任務：feat/unassigned-branch' }));
      expect(await screen.findByText('建立任務沒有成功')).toBeInTheDocument();
      expect(screen.getByText(/只有 branch 的作者或 Leader/)).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: '再試一次建立任務：feat/unassigned-branch' }));
      expect(await screen.findByText(/已建立延伸任務/)).toBeInTheDocument();
      expect(screen.queryByText('建立任務沒有成功')).toBeNull();
      expect(createTask).toHaveBeenCalledTimes(2);
    });

    it('已建立任務的 branch：顯示「新建立的任務」與任務連結', async () => {
      list.mockResolvedValue([make('task_created', { matchedTaskId: 'S-301' })]);
      renderPanel();
      expect(await screen.findByText('新建立的任務：')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'S-301' })).toBeInTheDocument();
    });
  });
});
