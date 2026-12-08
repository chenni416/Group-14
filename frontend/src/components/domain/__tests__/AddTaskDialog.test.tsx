/**
 * 手動新增任務：成員只能加給自己、Leader 可以指派給任何人；送出的內容與 Sprint 狀態對應的說明
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/services';
import type { Member, Sprint, Task } from '@/types';
import { AddTaskDialog } from '../AddTaskDialog';

vi.mock('@/services', () => ({ USE_MOCK: true, api: { sprints: { addTask: vi.fn() } } }));
const addTask = vi.mocked(api.sprints.addTask);

const LEAD = { id: 'm1', name: '念慈', role: 'Leader', domain: 'BE' } as Member;
const BOT = { id: 'm2', name: '家寧', role: 'Member', domain: 'FE' } as Member;
const ACTIVE = { id: 2, name: 'Sprint 2', status: 'active' } as Sprint;
const PLANNING = { id: 3, name: 'Sprint 3', status: 'planning' } as Sprint;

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
  beforeEach(() => addTask.mockReset().mockResolvedValue({ id: 'S-201', title: '補錯誤訊息' } as Task));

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

    expect(addTask).toHaveBeenCalledWith(2, {
      title: '補錯誤訊息',
      domain: 'FE',
      storyPoints: 2,
      assigneeId: 'm2',
      acceptanceCriteria: ['顯示原因', '', '可以重試'],
      description: '',
    });
    await vi.waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it('Leader 可以指派給別人，並提示負責人會收到通知', async () => {
    const user = userEvent.setup();
    renderDialog(LEAD);
    expect(screen.getByText(/直接放進看板的 To Do/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText('負責人'), 'm2');
    expect(screen.getByText(/負責人會收到通知/)).toBeInTheDocument();
    await user.type(screen.getByLabelText('標題'), '補錯誤訊息');
    await user.selectOptions(screen.getByLabelText('點數'), '5');
    await user.click(screen.getByRole('button', { name: '新增' }));
    expect(addTask).toHaveBeenCalledWith(2, expect.objectContaining({ assigneeId: 'm2', storyPoints: 5, domain: 'BE' }));
  });

  it('規劃中的 Sprint：說明會直接算已接受', () => {
    renderDialog(LEAD, PLANNING);
    expect(screen.getByText(/直接算已接受，啟動 Sprint 時一起進 To Do/)).toBeInTheDocument();
  });
});
