/**
 * S-132：Planning Studio「與 AI 對話微調 Story」的前端測試（mock AI API）
 * 涵蓋：送出請求成功、載入中、失敗後重試
 *
 * 只把 api.planning.askStoryAssistant 換成可控制的假回應，不會呼叫後端或 AI。
 */
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/services';
import { useToastStore } from '@/stores/toast.store';
import { deferred } from '@/test/deferred';
import { ApiError, type StoryDraft } from '@/types';
import { usePlanningStore } from '../../store';
import { StoryInsightPanel } from '../StoryInsightPanel';

vi.mock('@/services', () => ({
  USE_MOCK: true,
  api: { planning: { askStoryAssistant: vi.fn() } },
}));

const ask = vi.mocked(api.planning.askStoryAssistant);

const STORY: StoryDraft = {
  id: 'st-1',
  no: 1,
  code: 'S3-1',
  title: '任務內 AI 對話釐清規格',
  userStory: '身為成員，我想要在任務內與 AI 對話，以便釐清規格。',
  storyPoints: 5,
  scope: ['Split View 任務詳情介面'],
  rationale: '依會議紀錄第 5、6 行切分',
  sources: [],
  dependsOn: [],
  clarify: [],
};

/** 和畫面上的快速提問按鈕相同的問題 */
const QUESTION = '這個 Story 太大，幫我拆成兩個';
const CUSTOM = '可以把版本紀錄拆成另一個 Story 嗎？';

async function typeAndSend(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.type(screen.getByRole('textbox', { name: '調整 Story 切分' }), text);
  await user.click(screen.getByRole('button', { name: '送出' }));
}

describe('與 AI 對話微調 Story（StoryInsightPanel）', () => {
  beforeEach(() => {
    ask.mockReset();
    act(() => {
      usePlanningStore.setState({ storyChat: [], draft: { sprintId: 3, stories: [STORY], tasks: [] } });
      useToastStore.setState({ message: null });
    });
  });

  it('送出請求成功：顯示問題與 AI 的回答，並帶上目前的 Story', async () => {
    ask.mockResolvedValueOnce('可以拆成「對話介面」與「版本紀錄」兩個 Story');
    const user = userEvent.setup();
    render(<StoryInsightPanel story={STORY} />);

    await typeAndSend(user, CUSTOM);

    expect(await screen.findByText('可以拆成「對話介面」與「版本紀錄」兩個 Story')).toBeInTheDocument();
    expect(screen.getByText(CUSTOM)).toBeInTheDocument();
    expect(ask).toHaveBeenCalledWith(CUSTOM, STORY.title, [STORY]);
    expect(screen.getByRole('textbox', { name: '調整 Story 切分' })).toHaveValue('');
  });

  it('載入中：顯示「AI 正在思考」，不能再送出', async () => {
    const pending = deferred<string>();
    ask.mockReturnValueOnce(pending.promise);
    const user = userEvent.setup();
    render(<StoryInsightPanel story={STORY} />);

    await typeAndSend(user, QUESTION);

    expect(await screen.findByText('AI 正在思考')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: QUESTION })).toBeDisabled();
    await user.type(screen.getByRole('textbox', { name: '調整 Story 切分' }), '再問一次');
    expect(screen.getByRole('button', { name: '送出' })).toBeDisabled();
    expect(ask).toHaveBeenCalledTimes(1);

    await act(async () => pending.resolve('好的'));
    expect(await screen.findByText('好的')).toBeInTheDocument();
    expect(screen.queryByText('AI 正在思考')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '送出' })).toBeEnabled();
  });

  it('失敗後重試：顯示錯誤訊息，可以再送一次並成功', async () => {
    ask
      .mockRejectedValueOnce(new ApiError('AI 服務目前較忙碌', 429, 'AI_RATE_LIMITED'))
      .mockResolvedValueOnce('拆成兩個 Story：對話介面、版本紀錄');
    const user = userEvent.setup();
    render(<StoryInsightPanel story={STORY} />);

    await typeAndSend(user, QUESTION);

    await vi.waitFor(() => expect(useToastStore.getState().message).toBe('AI 服務目前較忙碌'));
    expect(screen.queryByText('AI 正在思考')).not.toBeInTheDocument();

    // 重試：快速提問的按鈕恢復可以按，按下後重新送出同一個問題
    await user.click(screen.getByRole('button', { name: QUESTION }));

    expect(await screen.findByText('拆成兩個 Story：對話介面、版本紀錄')).toBeInTheDocument();
    expect(ask).toHaveBeenCalledTimes(2);
  });
});
