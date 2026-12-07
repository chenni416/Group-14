/**
 * S-251：Sprint 總覽的 Sprint Goal（mock AI API）
 * 涵蓋：AI 產生成功、載入中、失敗後重新產生、手動填寫、已填寫時只能手動修改
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/services';
import { deferred } from '@/test/deferred';
import { ApiError, type Sprint } from '@/types';
import { SprintGoalCard } from '../SprintGoalCard';

vi.mock('@/services', () => ({
  USE_MOCK: true,
  api: { sprints: { generateGoal: vi.fn(), update: vi.fn() } },
}));

const generateGoal = vi.mocked(api.sprints.generateGoal);
const update = vi.mocked(api.sprints.update);

const SPRINT = { id: 3, name: 'Sprint 3', goal: '' } as Sprint;
const GOAL = '讓成員能在任務內與 AI 對話微調 Prompt';

function renderCard(sprint: Sprint = SPRINT, lead = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <SprintGoalCard sprint={sprint} lead={lead} />
    </QueryClientProvider>,
  );
}

describe('Sprint 總覽的 Sprint Goal（SprintGoalCard）', () => {
  beforeEach(() => {
    generateGoal.mockReset();
    update.mockReset();
  });

  it('沒有 Sprint Goal 時，Leader 可以請 AI 產生', async () => {
    const pending = deferred<Sprint>();
    generateGoal.mockReturnValueOnce(pending.promise);
    const user = userEvent.setup();
    renderCard();

    expect(screen.getByText('尚未設定 Sprint Goal')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /請 AI 產生/ }));

    expect(await screen.findByText(/AI 正在依本輪的 Story 與 Task 產生/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /請 AI 產生/ })).toBeDisabled();
    expect(generateGoal).toHaveBeenCalledWith(3);

    pending.resolve({ ...SPRINT, goal: GOAL });
    await vi.waitFor(() => expect(screen.queryByText(/AI 正在依本輪/)).not.toBeInTheDocument());
  });

  it('AI 失敗時顯示原因，可以重新產生', async () => {
    generateGoal.mockRejectedValueOnce(new ApiError('AI 服務回應逾時，請重試', 504, 'AI_TIMEOUT')).mockResolvedValueOnce({ ...SPRINT, goal: GOAL });
    const user = userEvent.setup();
    renderCard();

    await user.click(screen.getByRole('button', { name: /請 AI 產生/ }));

    expect(await screen.findByText('Sprint Goal 沒有產生成功')).toBeInTheDocument();
    expect(screen.getByText('AI 服務回應逾時，請重試')).toBeInTheDocument();
    expect(screen.getByText('尚未設定 Sprint Goal')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /重新產生/ }));
    await vi.waitFor(() => expect(generateGoal).toHaveBeenCalledTimes(2));
    await vi.waitFor(() => expect(screen.queryByText('Sprint Goal 沒有產生成功')).not.toBeInTheDocument());
  });

  it('AI 失敗後可以改成手動填寫', async () => {
    generateGoal.mockRejectedValueOnce(new ApiError('本輪只有 1 張 Task，內容太少', 422, 'AI_INSUFFICIENT_INPUT'));
    update.mockResolvedValueOnce({ ...SPRINT, goal: '完成登入' });
    const user = userEvent.setup();
    renderCard();

    await user.click(screen.getByRole('button', { name: /請 AI 產生/ }));
    await screen.findByText('Sprint Goal 沒有產生成功');

    await user.click(screen.getByRole('button', { name: /手動填寫/ }));
    await user.type(screen.getByRole('textbox', { name: 'Sprint Goal' }), '  完成登入  ');
    await user.click(screen.getByRole('button', { name: '儲存' }));

    expect(update).toHaveBeenCalledWith(3, { goal: '完成登入' });
    await vi.waitFor(() => expect(screen.queryByRole('textbox', { name: 'Sprint Goal' })).not.toBeInTheDocument());
  });

  it('已經有 Sprint Goal 時不顯示 AI 產生，只能手動編輯', async () => {
    update.mockResolvedValueOnce({ ...SPRINT, goal: '新的目標' });
    const user = userEvent.setup();
    renderCard({ ...SPRINT, goal: GOAL });

    expect(screen.getByText(GOAL)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /請 AI 產生/ })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /編輯/ }));
    const box = screen.getByRole('textbox', { name: 'Sprint Goal' });
    expect(box).toHaveValue(GOAL);
    await user.clear(box);
    await user.type(box, '新的目標');
    await user.click(screen.getByRole('button', { name: '儲存' }));

    expect(update).toHaveBeenCalledWith(3, { goal: '新的目標' });
    expect(generateGoal).not.toHaveBeenCalled();
  });

  it('成員只看得到內容，沒有產生或編輯按鈕', () => {
    renderCard(SPRINT, false);
    expect(screen.getByText('尚未設定 Sprint Goal')).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});
