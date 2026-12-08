/**
 * S-132：AI 驗收檢查的前端流程測試（mock AI API）
 * 涵蓋：送出請求成功、載入中、失敗後重試
 *
 * 用真正的 useRunAcceptanceCheck（與 DeliveryTab 相同的接法）搭配 AcceptanceCriteria，
 * 只把 api.acceptance.check 換成可控制的假回應，不會呼叫後端或 AI。
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useRunAcceptanceCheck } from '@/hooks/useCollab';
import { api } from '@/services';
import { deferred } from '@/test/deferred';
import { ApiError, EMPTY_ITEM, type AcceptanceCheck, type Task } from '@/types';
import { AcceptanceCriteria } from '../AcceptanceCriteria';

vi.mock('@/services', () => ({
  USE_MOCK: true,
  api: { acceptance: { check: vi.fn() } },
}));

const check = vi.mocked(api.acceptance.check);

const TASK = {
  id: 'S-132',
  title: 'AI 介面前端自動化測試',
  acceptanceCriteria: ['撰寫自動化測試並通過', '涵蓋成功、載入中與失敗重試'],
  acceptanceItems: [EMPTY_ITEM, EMPTY_ITEM],
} as unknown as Task;

const RESULT: AcceptanceCheck = {
  taskId: 'S-132',
  items: [
    { ac: '撰寫自動化測試並通過', ai: 'met', evidence: '新增 vitest 測試且全部通過', reviewer: null, note: '' },
    { ac: '涵蓋成功、載入中與失敗重試', ai: 'met', evidence: '三種狀態各有一個測試', reviewer: null, note: '' },
  ],
  deliverablesComplete: true,
  missingDeliverables: [],
  goalMatch: [],
  tests: 'passed',
  testSummary: '全部通過',
  unfinished: [],
  questions: [],
  changedFiles: [],
  summary: '兩條驗收條件看起來都符合',
};

/** 與 DeliveryTab 相同的接法：按鈕呼叫 mutation，載入中與錯誤交給 AcceptanceCriteria 顯示 */
function Harness() {
  const run = useRunAcceptanceCheck(TASK.id);
  return (
    <AcceptanceCriteria
      task={TASK}
      showDescription={false}
      review={{
        items: TASK.acceptanceItems!,
        canAsk: true,
        asking: run.isPending,
        onAsk: () => run.mutate(),
        askError: run.error,
        check: run.data,
        stale: false,
      }}
    />
  );
}

function renderWithQuery(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe('AI 驗收檢查（AcceptanceCriteria + useRunAcceptanceCheck）', () => {
  beforeEach(() => {
    check.mockReset();
  });

  it('送出請求成功：顯示 AI 的總結', async () => {
    check.mockResolvedValueOnce(RESULT);
    const user = userEvent.setup();
    renderWithQuery(<Harness />);

    await user.click(screen.getByRole('button', { name: /請 AI 幫我看/ }));

    expect(await screen.findByText('兩條驗收條件看起來都符合')).toBeInTheDocument();
    expect(check).toHaveBeenCalledTimes(1);
    expect(check).toHaveBeenCalledWith('S-132');
    expect(screen.queryByText('AI 檢查沒有成功')).not.toBeInTheDocument();
  });

  it('載入中：顯示進度，按鈕不能重複按', async () => {
    const pending = deferred<AcceptanceCheck>();
    check.mockReturnValueOnce(pending.promise);
    const user = userEvent.setup();
    renderWithQuery(<Harness />);

    const button = screen.getByRole('button', { name: /請 AI 幫我看/ });
    await user.click(button);

    expect(await screen.findByText('AI 正在檢查驗收條件')).toBeInTheDocument();
    expect(button).toBeDisabled();
    await user.click(button);
    expect(check).toHaveBeenCalledTimes(1);

    pending.resolve(RESULT);
    expect(await screen.findByText('兩條驗收條件看起來都符合')).toBeInTheDocument();
    expect(screen.queryByText('AI 正在檢查驗收條件')).not.toBeInTheDocument();
    expect(button).toBeEnabled();
  });

  it('失敗後重試：顯示錯誤與建議，按「再試一次」後成功', async () => {
    check
      .mockRejectedValueOnce(new ApiError('AI 回應逾時', 504, 'AI_TIMEOUT'))
      .mockResolvedValueOnce(RESULT);
    const user = userEvent.setup();
    renderWithQuery(<Harness />);

    await user.click(screen.getByRole('button', { name: /請 AI 幫我看/ }));

    expect(await screen.findByText('AI 檢查沒有成功')).toBeInTheDocument();
    expect(screen.getByText('AI 回應逾時')).toBeInTheDocument();
    expect(screen.getByText('可以直接重試，通常是 AI 服務暫時比較慢')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '再試一次' }));

    expect(await screen.findByText('兩條驗收條件看起來都符合')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText('AI 檢查沒有成功')).not.toBeInTheDocument());
    expect(check).toHaveBeenCalledTimes(2);
  });

  it('顯示 AI 檢查同步時間與每條的判斷（資料來自資料庫，不必先按按鈕）', () => {
    const task = {
      ...TASK,
      acceptanceItems: [
        { ...EMPTY_ITEM, ai: 'met', aiReason: '測試檔已新增', aiAt: '2026-12-08T06:03:00Z' },
        EMPTY_ITEM,
      ],
    } as unknown as Task;
    renderWithQuery(
      <AcceptanceCriteria
        task={task}
        showDescription={false}
        review={{ items: task.acceptanceItems!, canAsk: true, asking: false, onAsk: () => {}, stale: false }}
      />,
    );
    expect(screen.getByText('AI 檢查同步時間')).toBeInTheDocument();
    expect(screen.getByText('測試檔已新增')).toBeInTheDocument();
    expect(screen.getByText(/AI 判斷符合 1 \/ 2 條/)).toBeInTheDocument();
  });
});
