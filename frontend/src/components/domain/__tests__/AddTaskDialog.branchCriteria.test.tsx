/**
 * 新增任務填了 branch：按「新增」時由 AI 讀取 branch 的 commit 草擬驗收條件。
 * 沒有需要決定的提醒時自動加進新任務（標示 AI 新增）；有提醒時列出來預設勾選、可以取消；
 * 讀不到內容或檢查失敗都不會擋住新增
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/services';
import { toast } from '@/stores/toast.store';
import type { Member, Sprint, Task, TaskOverlapCheck } from '@/types';
import { AddTaskDialog } from '../AddTaskDialog';

vi.mock('@/services', () => ({ USE_MOCK: true, api: { sprints: { addTask: vi.fn(), checkNewTask: vi.fn() } } }));
vi.mock('@/stores/toast.store', () => ({ toast: vi.fn() }));
const addTask = vi.mocked(api.sprints.addTask);
const checkNewTask = vi.mocked(api.sprints.checkNewTask);
const toastMock = vi.mocked(toast);

const ME = { id: 'm2', name: '家寧', role: 'Member', domain: 'FE' } as Member;
const SPRINT = { id: 2, name: 'Sprint 2', status: 'active' } as Sprint;

const DRAFT = ['登入失敗時顯示錯誤訊息', '錯誤訊息有對應的測試'];
const CLEAN: TaskOverlapCheck = { checked: true, summary: '沒有發現重複', findings: [], suggestedPrerequisites: [], suggestedCriteria: DRAFT, branchNote: '' };
const WITH_FINDING: TaskOverlapCheck = {
  ...CLEAN,
  findings: [{ taskId: 'S-221', title: '登入錯誤訊息', assigneeId: 'm1', relation: 'overlap', reason: '都在補登入失敗的訊息' }],
};

function renderDialog() {
  const onClose = vi.fn();
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <AddTaskDialog open onClose={onClose} sprint={SPRINT} members={[ME]} me={ME} />
    </QueryClientProvider>,
  );
  return { onClose };
}

async function fill(user: ReturnType<typeof userEvent.setup>, opts: { branch?: string; criteria?: string } = {}) {
  await user.type(screen.getByLabelText('標題'), '補登入錯誤訊息');
  if (opts.criteria) await user.type(screen.getByLabelText(/驗收條件（選填/), opts.criteria);
  if (opts.branch) await user.type(screen.getByLabelText(/branch 名稱/), opts.branch);
  await user.click(screen.getByRole('button', { name: '新增' }));
}

describe('AddTaskDialog：依 branch 自動新增驗收條件', () => {
  beforeEach(() => {
    addTask.mockReset().mockResolvedValue({ id: 'S-301', title: '補登入錯誤訊息' } as Task);
    checkNewTask.mockReset().mockResolvedValue(CLEAN);
    toastMock.mockReset();
  });

  it('欄位說明寫明：填 branch 會讀 commit、由 AI 草擬驗收條件、不會更改 GitHub 的 branch、可以取消勾選', () => {
    renderDialog();
    expect(screen.getByText(/由 AI 自動草擬驗收條件/)).toBeInTheDocument();
    expect(screen.getByText(/不會更改 GitHub 上的任何 branch/)).toBeInTheDocument();
    expect(screen.getByText(/取消勾選/)).toBeInTheDocument();
  });

  it('沒有重複提醒：自動新增，使用者的條件 + AI 的條件，只有 AI 的標成 aiAddedCriteria，並顯示提示', async () => {
    const user = userEvent.setup();
    const { onClose } = renderDialog();
    await fill(user, { branch: 'feat/login-error', criteria: '手動寫的條件' });

    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    expect(addTask.mock.calls[0]![1]).toMatchObject({
      branch: 'feat/login-error',
      acceptanceCriteria: ['手動寫的條件', ...DRAFT],
      aiAddedCriteria: DRAFT,
    });
    // 沒有出現提醒畫面
    expect(screen.queryByText('依 branch 草擬的驗收條件')).toBeNull();
    await vi.waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(toastMock).toHaveBeenCalledWith('已依 branch 自動新增 2 條驗收條件（AI 新增）');
  });

  it('使用者沒寫條件：只送 AI 的條件（不讓預設條件補進來）', async () => {
    const user = userEvent.setup();
    renderDialog();
    await fill(user, { branch: 'feat/login-error' });
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    const body = addTask.mock.calls[0]![1];
    expect(body.acceptanceCriteria).toEqual(DRAFT);
    expect(body.aiAddedCriteria).toEqual(DRAFT);
  });

  it('AI 草擬的條件和使用者寫的重複時，去掉重複的那條', async () => {
    const user = userEvent.setup();
    renderDialog();
    await fill(user, { branch: 'feat/login-error', criteria: DRAFT[0]! });
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    const body = addTask.mock.calls[0]![1];
    expect(body.acceptanceCriteria).toEqual([DRAFT[0], DRAFT[1]]);
    expect(body.aiAddedCriteria).toEqual([DRAFT[1]]);
  });

  it('有重複提醒：顯示提醒畫面與「依 branch 草擬的驗收條件」，預設全部勾選；取消一條後只送勾選的', async () => {
    checkNewTask.mockResolvedValue(WITH_FINDING);
    const user = userEvent.setup();
    renderDialog();
    await fill(user, { branch: 'feat/login-error' });

    expect(await screen.findByText('依 branch 草擬的驗收條件')).toBeInTheDocument();
    const first = screen.getByRole('checkbox', { name: `加入驗收條件：${DRAFT[0]}` });
    const second = screen.getByRole('checkbox', { name: `加入驗收條件：${DRAFT[1]}` });
    expect(first).toBeChecked();
    expect(second).toBeChecked();
    expect(addTask).not.toHaveBeenCalled(); // 還沒按「仍要新增」

    await user.click(second);
    await user.click(screen.getByRole('button', { name: '仍要新增' }));
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    const body = addTask.mock.calls[0]![1];
    expect(body.acceptanceCriteria).toEqual([DRAFT[0]]);
    expect(body.aiAddedCriteria).toEqual([DRAFT[0]]);
  });

  it('有提醒時全部取消勾選：不送 aiAddedCriteria', async () => {
    checkNewTask.mockResolvedValue(WITH_FINDING);
    const user = userEvent.setup();
    renderDialog();
    await fill(user, { branch: 'feat/login-error' });
    await user.click(await screen.findByRole('checkbox', { name: `加入驗收條件：${DRAFT[0]}` }));
    await user.click(screen.getByRole('checkbox', { name: `加入驗收條件：${DRAFT[1]}` }));
    await user.click(screen.getByRole('button', { name: '仍要新增' }));
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    expect(addTask.mock.calls[0]![1]).not.toHaveProperty('aiAddedCriteria');
  });

  it('讀不到 branch（沒有草擬的條件、有說明）：照常新增，不送 aiAddedCriteria，提示裡帶著說明', async () => {
    checkNewTask.mockResolvedValue({ ...CLEAN, suggestedCriteria: [], branchNote: 'GitHub 上找不到這個 branch 或還沒有 commit，沒有依 branch 產生驗收條件。' });
    const user = userEvent.setup();
    const { onClose } = renderDialog();
    await fill(user, { branch: 'feat/empty-branch' });
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    expect(addTask.mock.calls[0]![1]).not.toHaveProperty('aiAddedCriteria');
    await vi.waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(toastMock.mock.calls[0]![0]).toContain('GitHub 上找不到這個 branch');
  });

  it('檢查失敗：不會擋住新增，也不送 aiAddedCriteria', async () => {
    checkNewTask.mockRejectedValue(new Error('network'));
    const user = userEvent.setup();
    renderDialog();
    await fill(user, { branch: 'feat/login-error', criteria: '手動寫的條件' });
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    const body = addTask.mock.calls[0]![1];
    expect(body.acceptanceCriteria).toEqual(['手動寫的條件']);
    expect(body).not.toHaveProperty('aiAddedCriteria');
  });

  it('沒填 branch：就算後端回了草擬的條件也不採用（只有填 branch 才會依 branch 新增）', async () => {
    const user = userEvent.setup();
    renderDialog();
    await fill(user);
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    expect(addTask.mock.calls[0]![1]).not.toHaveProperty('aiAddedCriteria');
  });

  it('舊版後端沒有 suggestedCriteria 欄位：照常新增', async () => {
    checkNewTask.mockResolvedValue({ checked: true, summary: '', findings: [] });
    const user = userEvent.setup();
    renderDialog();
    await fill(user, { branch: 'feat/login-error' });
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    expect(addTask.mock.calls[0]![1]).not.toHaveProperty('aiAddedCriteria');
  });
});
