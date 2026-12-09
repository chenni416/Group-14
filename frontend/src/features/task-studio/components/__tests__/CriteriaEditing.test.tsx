/**
 * 驗收條件由每位成員直接修改（不需要 Leader 同意）：
 * 用「一般成員」（不是 Leader、也不是負責人）的身分走完修改流程，確認沒有「建議」字樣，
 * 送出的是直接修改，並且修改紀錄會顯示是誰改的
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/services';
import type { CriteriaChange, Member, Task } from '@/types';
import { SpecCriteria } from '../SpecCriteria';

vi.mock('@/services', () => ({
  USE_MOCK: true,
  api: { criteria: { list: vi.fn(), propose: vi.fn() } },
}));

const list = vi.mocked(api.criteria.list);
const propose = vi.mocked(api.criteria.propose);

const MEMBER = { id: 'm-2', name: '一般成員', role: 'Member' } as unknown as Member;
const TASK = {
  id: 'S-223',
  title: '驗收介面',
  description: '讓驗收條件可以自由修改',
  state: 'IN_PROGRESS',
  assigneeId: 'm-9', // 負責人是別人
  acceptanceCriteria: ['條件一', '條件二'],
  acceptanceItems: [],
} as unknown as Task;

const HISTORY: CriteriaChange[] = [
  {
    id: 'cc-1',
    taskId: 'S-223',
    kind: 'edit',
    op: 'replace',
    position: 0,
    oldText: '舊條件',
    newText: '條件一',
    reason: '實作時發現原本的做法行不通',
    status: 'applied',
    requestedBy: 'm-2',
    decidedBy: 'm-2',
    decidedNote: '',
    createdAt: new Date().toISOString(),
    decidedAt: new Date().toISOString(),
    revision: 1,
  },
];

function renderSpec(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe('驗收條件：每位成員都可以直接修改', () => {
  beforeEach(() => {
    list.mockReset().mockResolvedValue(HISTORY);
    propose.mockReset().mockResolvedValue({ ...(HISTORY[0] as CriteriaChange), id: 'cc-2', op: 'add', position: null, oldText: '', newText: '新的條件', status: 'applied' });
  });

  it('一般成員看得到修改與新增按鈕，沒有「建議」字樣，也沒有任務目標以外的規格區塊', async () => {
    renderSpec(<SpecCriteria task={TASK} memberMap={new Map([[MEMBER.id, MEMBER]])} />);
    expect(screen.getByText('任務目標與驗收條件')).toBeInTheDocument();
    expect(screen.getByText('讓驗收條件可以自由修改')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '修改第 1 條' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '新增條件' })).toBeInTheDocument();
    expect(screen.queryByText(/建議/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Scope|Responsibility|Deliverables|Acceptance Criteria/)).not.toBeInTheDocument();
  });

  it('送出的是直接修改（原因可以不填），並在修改紀錄顯示是誰改的', async () => {
    const user = userEvent.setup();
    renderSpec(<SpecCriteria task={TASK} memberMap={new Map([[MEMBER.id, MEMBER]])} />);
    await user.click(screen.getByRole('button', { name: '新增條件' }));
    await user.type(screen.getByLabelText('新的驗收條件'), '新的條件');
    await user.click(screen.getByRole('button', { name: '修改' }));
    await waitFor(() => expect(propose).toHaveBeenCalledTimes(1));
    expect(propose.mock.calls[0]).toEqual(['S-223', { op: 'add', position: null, text: '新的條件', reason: '' }]);
    // 修改紀錄：誰、改了什麼、為什麼
    expect(await screen.findByText(/驗收條件的修改紀錄/)).toBeInTheDocument();
    expect(screen.getByText(/一般成員/)).toBeInTheDocument();
    expect(screen.getByText('原因：實作時發現原本的做法行不通')).toBeInTheDocument();
  });

  it('已完成的任務不能修改', () => {
    renderSpec(<SpecCriteria task={{ ...TASK, state: 'DONE' } as Task} memberMap={new Map([[MEMBER.id, MEMBER]])} />);
    expect(screen.queryByRole('button', { name: '修改第 1 條' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '新增條件' })).not.toBeInTheDocument();
  });
});
