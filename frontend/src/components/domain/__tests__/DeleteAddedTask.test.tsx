/** 刪除自己新增的任務：先確認、成功後關閉並提示、失敗的原因顯示在確認視窗裡 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import { ApiError, type Task } from '@/types';
import { DeleteAddedTask } from '../DeleteAddedTask';

vi.mock('@/services', () => ({ USE_MOCK: true, api: { tasks: { remove: vi.fn() } } }));
vi.mock('@/stores/toast.store', () => ({ toast: vi.fn() }));
const remove = vi.mocked(api.tasks.remove);

const TASK = { id: 'S-301', title: '補登入頁面', epic: '手動任務', state: 'TODO', assigneeId: 'm2' } as unknown as Task;

function renderIt(task: Task = TASK) {
  const onDeleted = vi.fn();
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  const invalidate = vi.spyOn(qc, 'invalidateQueries');
  render(
    <QueryClientProvider client={qc}>
      <DeleteAddedTask task={task} onDeleted={onDeleted} />
    </QueryClientProvider>,
  );
  return { onDeleted, invalidate };
}

beforeEach(() => {
  remove.mockReset();
  vi.mocked(toast).mockReset();
});

describe('DeleteAddedTask', () => {
  it('按下「刪除這個任務」先出現確認視窗，說明不會動 GitHub、依賴會移除、無法復原；還沒有真的刪除', async () => {
    const user = userEvent.setup();
    renderIt();
    await user.click(screen.getByRole('button', { name: /刪除這個任務/ }));
    expect(screen.getByText(/刪除 S-301「補登入頁面」？/)).toBeInTheDocument();
    expect(screen.getByText(/無法復原/)).toBeInTheDocument();
    expect(screen.getByText(/GitHub 上的 branch、commit 與 PR 不會被刪除/)).toBeInTheDocument();
    expect(screen.getByText(/系統裡記錄的這個任務的 commit 會一併刪除（PR 紀錄會保留）/)).toBeInTheDocument();
    expect(screen.getByText(/依賴（前置任務）會一併移除/)).toBeInTheDocument();
    expect(screen.queryByText(/已經開始做了/)).toBeNull(); // To Do：還沒有工作
    expect(remove).not.toHaveBeenCalled();
  });

  it('已經開始做（進行中或審查中）時，多一行提醒 GitHub 上已經有 commit 或 PR', async () => {
    const user = userEvent.setup();
    renderIt({ ...TASK, state: 'IN_REVIEW' } as Task);
    await user.click(screen.getByRole('button', { name: /刪除這個任務/ }));
    expect(screen.getByText(/已經開始做了/)).toBeInTheDocument();
  });

  it('確認後呼叫刪除、重新讀取相關資料、提示並通知呼叫端（關閉任務詳情）', async () => {
    remove.mockResolvedValue(undefined);
    const user = userEvent.setup();
    const { onDeleted, invalidate } = renderIt();
    await user.click(screen.getByRole('button', { name: /刪除這個任務/ }));
    await user.click(screen.getByRole('button', { name: '刪除' }));
    await waitFor(() => expect(onDeleted).toHaveBeenCalledTimes(1));
    expect(remove).toHaveBeenCalledWith('S-301');
    expect(toast).toHaveBeenCalledWith('已刪除 S-301');
    const keys = invalidate.mock.calls.map((c) => (c[0] as { queryKey: readonly unknown[] }).queryKey);
    expect(keys).toEqual(
      expect.arrayContaining([['tasks'], ['sprints'], ['backlog'], ['activity'], ['notifications'], ['github', 'branch-checks']]),
    );
  });

  it('「先不要」不會刪除', async () => {
    const user = userEvent.setup();
    const { onDeleted } = renderIt();
    await user.click(screen.getByRole('button', { name: /刪除這個任務/ }));
    await user.click(screen.getByRole('button', { name: '先不要' }));
    expect(remove).not.toHaveBeenCalled();
    expect(onDeleted).not.toHaveBeenCalled();
  });

  it.each([
    [403, 'FORBIDDEN', '只有任務的負責人或 Leader 可以刪除新增的任務'],
    [409, 'INVALID_STATE', '這個任務的狀態已經改變，不能刪除'],
  ])('後端回 %i：原因顯示在確認視窗裡，視窗不關、不通知呼叫端', async (status, code, message) => {
    remove.mockRejectedValue(new ApiError(message, status, code));
    const user = userEvent.setup();
    const { onDeleted } = renderIt();
    await user.click(screen.getByRole('button', { name: /刪除這個任務/ }));
    await user.click(screen.getByRole('button', { name: '刪除' }));
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(screen.getByText('沒有成功')).toBeInTheDocument();
    expect(onDeleted).not.toHaveBeenCalled();
    expect(toast).not.toHaveBeenCalled();
    // 失敗後可以取消，再打開時不會殘留上一次的錯誤
    await user.click(screen.getByRole('button', { name: '先不要' }));
    await user.click(screen.getByRole('button', { name: /刪除這個任務/ }));
    expect(screen.queryByText(message)).toBeNull();
  });
});
