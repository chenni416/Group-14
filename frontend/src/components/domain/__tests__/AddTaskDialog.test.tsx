/**
 * 手動新增任務：成員只能加給自己、Leader 可以指派給任何人；送出的內容與 Sprint 狀態對應的說明。
 * 新增前先請 AI 比對其他任務（發現重疊時由使用者決定）；檢查失敗或沒有執行都不會擋住新增；branch 名稱選填。
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/services';
import { deferred } from '@/test/deferred';
import { ApiError, type Member, type Sprint, type Task, type TaskOverlapCheck } from '@/types';
import { AddTaskDialog } from '../AddTaskDialog';

vi.mock('@/services', () => ({ USE_MOCK: true, api: { sprints: { addTask: vi.fn(), checkNewTask: vi.fn() } } }));
const addTask = vi.mocked(api.sprints.addTask);
const checkNewTask = vi.mocked(api.sprints.checkNewTask);

const LEAD = { id: 'm1', name: '念慈', role: 'Leader', domain: 'BE' } as Member;
const BOT = { id: 'm2', name: '家寧', role: 'Member', domain: 'FE' } as Member;
const ACTIVE = { id: 2, name: 'Sprint 2', status: 'active' } as Sprint;
const PLANNING = { id: 3, name: 'Sprint 3', status: 'planning' } as Sprint;

const NOT_CHECKED: TaskOverlapCheck = { checked: false, summary: '', findings: [] };
const OVERLAP: TaskOverlapCheck = {
  checked: true,
  summary: '和 S-221 可能重複',
  findings: [{ taskId: 'S-221', title: '登入錯誤訊息', assigneeId: 'm1', relation: 'duplicate', reason: '兩個任務都在補登入失敗的訊息' }],
};

function renderDialog(me: Member, sprint: Sprint = ACTIVE) {
  const onClose = vi.fn();
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <AddTaskDialog open onClose={onClose} sprint={sprint} members={[LEAD, BOT]} me={me} />
    </QueryClientProvider>,
  );
  return { onClose };
}

describe('AddTaskDialog', () => {
  beforeEach(() => {
    addTask.mockReset().mockResolvedValue({ id: 'S-201', title: '補錯誤訊息' } as Task);
    checkNewTask.mockReset().mockResolvedValue(NOT_CHECKED);
  });

  it('成員只能指派給自己；送出後關閉', async () => {
    const user = userEvent.setup();
    const { onClose } = renderDialog(BOT);
    const assignee = screen.getByLabelText('負責人');
    expect(assignee).toBeDisabled();
    expect(screen.getAllByRole('option', { name: /家寧/ })).toHaveLength(1);
    expect(screen.queryByRole('option', { name: /念慈/ })).toBeNull();

    expect(screen.getByRole('button', { name: '新增' })).toBeDisabled(); // 沒有標題不能送出
    await user.type(screen.getByLabelText('標題'), '補錯誤訊息');
    await user.type(screen.getByLabelText(/驗收條件/), '顯示原因{enter}{enter}可以重試');
    await user.click(screen.getByRole('button', { name: '新增' }));

    await vi.waitFor(() =>
      expect(addTask).toHaveBeenCalledWith(2, {
        title: '補錯誤訊息',
        domain: 'FE',
        storyPoints: 2,
        assigneeId: 'm2',
        acceptanceCriteria: ['顯示原因', '', '可以重試'],
        description: '',
      }),
    );
    await vi.waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it('Leader 可以指派給別人，並提示負責人會收到通知', async () => {
    const user = userEvent.setup();
    renderDialog(LEAD);
    expect(screen.getByText(/新增後會直接放進看板的 To Do，不需要負責人確認；之後狀態會依這個任務 branch 在 GitHub 上的 commit 與 PR 自動更新/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText('負責人'), 'm2');
    expect(screen.getByText(/負責人會收到通知/)).toBeInTheDocument();
    await user.type(screen.getByLabelText('標題'), '補錯誤訊息');
    await user.selectOptions(screen.getByLabelText('點數'), '5');
    await user.click(screen.getByRole('button', { name: '新增' }));
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledWith(2, expect.objectContaining({ assigneeId: 'm2', storyPoints: 5, domain: 'BE' })));
  });

  it('規劃中的 Sprint：說明會直接算已接受', () => {
    renderDialog(LEAD, PLANNING);
    expect(screen.getByText(/直接算已接受，不需要負責人確認；啟動 Sprint 時一起進 To Do，之後狀態會依 GitHub 上的 commit 與 PR 自動更新/)).toBeInTheDocument();
  });

  describe('branch 名稱（選填）', () => {
    it('填了就隨請求送出（兩次呼叫都帶），說明不會更改 GitHub 上的 branch', async () => {
      const user = userEvent.setup();
      renderDialog(BOT);
      expect(screen.getByText(/不會更改 GitHub 上的任何 branch/)).toBeInTheDocument();
      await user.type(screen.getByLabelText('標題'), '補錯誤訊息');
      await user.type(screen.getByLabelText(/branch 名稱/), '  feat/login-error  ');
      await user.click(screen.getByRole('button', { name: '新增' }));
      await vi.waitFor(() => expect(addTask).toHaveBeenCalledWith(2, expect.objectContaining({ branch: 'feat/login-error' })));
      expect(checkNewTask).toHaveBeenCalledWith(2, expect.objectContaining({ branch: 'feat/login-error' }));
    });

    it('留空就不送 branch 欄位', async () => {
      const user = userEvent.setup();
      renderDialog(BOT);
      await user.type(screen.getByLabelText('標題'), '補錯誤訊息');
      await user.click(screen.getByRole('button', { name: '新增' }));
      await vi.waitFor(() => expect(addTask).toHaveBeenCalled());
      expect(addTask.mock.calls[0]![1]).not.toHaveProperty('branch');
    });

    it('後端說 branch 不合法或已被使用時，在畫面上顯示原因，不關閉', async () => {
      addTask.mockRejectedValue(new ApiError('branch「feat/x」已經是 S-210 的 branch', 409, 'CONFLICT'));
      const user = userEvent.setup();
      const { onClose } = renderDialog(BOT);
      await user.type(screen.getByLabelText('標題'), '補錯誤訊息');
      await user.type(screen.getByLabelText(/branch 名稱/), 'feat/x');
      await user.click(screen.getByRole('button', { name: '新增' }));
      // 原因顯示在 branch 欄位下面（不是大紅框）
      expect(await screen.findByRole('alert')).toHaveTextContent(/已經是 S-210 的 branch/);
      expect(screen.queryByText('新增沒有成功')).toBeNull();
      expect(onClose).not.toHaveBeenCalled();
    });
  });

  describe('新增前的 AI 重複檢查', () => {
    async function fillAndSubmit() {
      const user = userEvent.setup();
      const { onClose } = renderDialog(BOT);
      await user.type(screen.getByLabelText('標題'), '補登入錯誤訊息');
      await user.click(screen.getByRole('button', { name: '新增' }));
      return { user, onClose };
    }

    it('檢查期間顯示載入中，還沒有新增', async () => {
      const pending = deferred<TaskOverlapCheck>();
      checkNewTask.mockReturnValue(pending.promise);
      await fillAndSubmit();
      expect(await screen.findByText(/AI 正在檢查是否和其他任務重複/)).toBeInTheDocument();
      expect(addTask).not.toHaveBeenCalled();
      pending.resolve(NOT_CHECKED);
      await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    });

    it('發現重疊：列出任務、關係與理由，有「仍要新增」與「回去修改」，AI 不會自己新增', async () => {
      checkNewTask.mockResolvedValue(OVERLAP);
      await fillAndSubmit();
      expect(await screen.findByText('AI 發現可能重複或重疊的任務')).toBeInTheDocument();
      expect(screen.getByText('可能重複')).toBeInTheDocument(); // 文字標籤，不只靠顏色
      expect(screen.getByText('登入錯誤訊息')).toBeInTheDocument();
      expect(screen.getByText(/兩個任務都在補登入失敗的訊息/)).toBeInTheDocument();
      expect(screen.getByText(/負責人：念慈/)).toBeInTheDocument();
      const link = screen.getByRole('link', { name: '在新分頁開啟 S-221' });
      expect(link).toHaveAttribute('target', '_blank');
      expect(link.getAttribute('href')).toContain('?task=S-221');
      expect(screen.getByText(/AI 只會提醒，不會修改任何人的任務/)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: '仍要新增' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: '回去修改' })).toBeInTheDocument();
      expect(addTask).not.toHaveBeenCalled();
    });

    it('「仍要新增」才真的新增並關閉', async () => {
      checkNewTask.mockResolvedValue(OVERLAP);
      const { user, onClose } = await fillAndSubmit();
      await user.click(await screen.findByRole('button', { name: '仍要新增' }));
      await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
      await vi.waitFor(() => expect(onClose).toHaveBeenCalled());
    });

    it('「回去修改」回到表單，沒有新增；再按新增會重新檢查', async () => {
      checkNewTask.mockResolvedValue(OVERLAP);
      const { user } = await fillAndSubmit();
      await user.click(await screen.findByRole('button', { name: '回去修改' }));
      expect(screen.queryByText('AI 發現可能重複或重疊的任務')).toBeNull();
      expect(screen.getByLabelText('標題')).toBeEnabled();
      expect(addTask).not.toHaveBeenCalled();
      await user.click(screen.getByRole('button', { name: '新增' }));
      await vi.waitFor(() => expect(checkNewTask).toHaveBeenCalledTimes(2));
    });

    it('AI 沒有執行（checked=false）：直接新增，不顯示重疊提醒', async () => {
      const { onClose } = await fillAndSubmit();
      await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
      expect(screen.queryByText('AI 發現可能重複或重疊的任務')).toBeNull();
      await vi.waitFor(() => expect(onClose).toHaveBeenCalled());
    });

    it('檢查失敗不會擋住新增', async () => {
      checkNewTask.mockRejectedValue(new ApiError('AI 暫時無法使用', 503, 'AI_UNAVAILABLE'));
      const { onClose } = await fillAndSubmit();
      await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
      await vi.waitFor(() => expect(onClose).toHaveBeenCalled());
    });
  });
});
