/**
 * 新增任務的保護：AI 建議的前置任務（選填）、防止重複送出、自訂 branch 的錯誤顯示在欄位旁、
 * 舊版後端沒有 suggestedPrerequisites 時照常運作
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/services';
import { deferred } from '@/test/deferred';
import { ApiError, type Member, type Sprint, type Task, type TaskOverlapCheck } from '@/types';
import { AddTaskDialog } from '../AddTaskDialog';

vi.mock('@/services', () => ({ USE_MOCK: true, api: { sprints: { addTask: vi.fn(), checkNewTask: vi.fn() } } }));
const addTask = vi.mocked(api.sprints.addTask);
const checkNewTask = vi.mocked(api.sprints.checkNewTask);

const ME = { id: 'm2', name: '家寧', role: 'Member', domain: 'FE' } as Member;
const OTHER = { id: 'm1', name: '念慈', role: 'Leader', domain: 'BE' } as Member;
const SPRINT = { id: 2, name: 'Sprint 2', status: 'active' } as Sprint;

const PREREQ = {
  taskId: 'S-215',
  title: '登入 API',
  assigneeId: 'm1',
  state: 'IN_PROGRESS',
  reason: '新任務要呼叫登入 API，可能要等它先完成',
};
const ONLY_SUGGESTIONS: TaskOverlapCheck = { checked: true, summary: '', findings: [], suggestedPrerequisites: [PREREQ] };
const BOTH: TaskOverlapCheck = {
  checked: true,
  summary: '和 S-221 可能重複',
  findings: [{ taskId: 'S-221', title: '登入錯誤訊息', assigneeId: 'm1', relation: 'duplicate', reason: '都在補登入失敗的訊息' }],
  suggestedPrerequisites: [PREREQ],
};

function renderDialog() {
  const onClose = vi.fn();
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  const view = render(
    <QueryClientProvider client={qc}>
      <AddTaskDialog open onClose={onClose} sprint={SPRINT} members={[OTHER, ME]} me={ME} />
    </QueryClientProvider>,
  );
  return { onClose, view };
}

async function fillAndSubmit(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText('標題'), '補登入頁面');
  await user.click(screen.getByRole('button', { name: '新增' }));
}

describe('AddTaskDialog：AI 建議的前置任務', () => {
  beforeEach(() => {
    addTask.mockReset().mockResolvedValue({ id: 'S-301', title: '補登入頁面' } as Task);
    checkNewTask.mockReset().mockResolvedValue(ONLY_SUGGESTIONS);
  });

  it('只有建議、沒有重複：列出建議（預設不勾、可在新分頁開啟），勾選後「新增（含所選前置任務）」會送出 dependsOn', async () => {
    const user = userEvent.setup();
    const { onClose } = renderDialog();
    await fillAndSubmit(user);

    const box = await screen.findByRole('checkbox', { name: '列 S-215 為前置任務' });
    expect(box).not.toBeChecked();
    expect(screen.getByText('AI 建議先完成的任務')).toBeInTheDocument();
    expect(screen.queryByText('AI 發現可能重複或重疊的任務')).toBeNull();
    expect(screen.getByRole('link', { name: '在新分頁開啟 S-215' })).toHaveAttribute('target', '_blank');
    expect(screen.getByText(/AI 只會建議，不會修改任何人的任務/)).toBeInTheDocument();
    expect(addTask).not.toHaveBeenCalled(); // 還沒按新增

    await user.click(box);
    await user.click(screen.getByRole('button', { name: '新增（含所選前置任務）' }));
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    expect(addTask.mock.calls[0]![1]).toMatchObject({ title: '補登入頁面', dependsOn: ['S-215'] });
    await vi.waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it('不勾任何建議也可以直接新增：不會送出 dependsOn', async () => {
    const user = userEvent.setup();
    renderDialog();
    await fillAndSubmit(user);
    await user.click(await screen.findByRole('button', { name: '新增（含所選前置任務）' }));
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    expect(addTask.mock.calls[0]![1]).not.toHaveProperty('dependsOn');
  });

  it('同時有重複提醒與前置建議：兩個區塊都顯示，「仍要新增」帶著勾選的前置任務；「回去修改」回到表單', async () => {
    checkNewTask.mockResolvedValue(BOTH);
    const user = userEvent.setup();
    renderDialog();
    await fillAndSubmit(user);

    expect(await screen.findByText('AI 發現可能重複或重疊的任務')).toBeInTheDocument();
    expect(screen.getByText('AI 建議先完成的任務')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '回去修改' }));
    expect(screen.getByLabelText('標題')).toBeEnabled();
    expect(addTask).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: '新增' }));
    await user.click(await screen.findByRole('checkbox', { name: '列 S-215 為前置任務' }));
    await user.click(screen.getByRole('button', { name: '仍要新增' }));
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    expect(addTask.mock.calls[0]![1]).toMatchObject({ dependsOn: ['S-215'] });
  });

  it('舊版後端沒有 suggestedPrerequisites 欄位：沒有建議時直接新增', async () => {
    checkNewTask.mockResolvedValue({ checked: true, summary: '沒問題', findings: [] });
    const user = userEvent.setup();
    renderDialog();
    await fillAndSubmit(user);
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    expect(screen.queryByText('AI 建議先完成的任務')).toBeNull();
  });

  it('舊版後端有重複提醒但沒有建議欄位：照舊顯示「仍要新增」', async () => {
    checkNewTask.mockResolvedValue({ checked: true, summary: '', findings: BOTH.findings });
    const user = userEvent.setup();
    renderDialog();
    await fillAndSubmit(user);
    expect(await screen.findByRole('button', { name: '仍要新增' })).toBeInTheDocument();
    expect(screen.queryByText('AI 建議先完成的任務')).toBeNull();
  });

  it('沒有檢查（checked=false）時，即使有建議資料也不顯示、直接新增', async () => {
    checkNewTask.mockResolvedValue({ checked: false, summary: 'AI 檢查次數已達上限', findings: [], suggestedPrerequisites: [PREREQ] });
    const user = userEvent.setup();
    renderDialog();
    await fillAndSubmit(user);
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
    expect(screen.queryByText('AI 建議先完成的任務')).toBeNull();
  });
});

describe('AddTaskDialog：防止重複送出與錯誤顯示', () => {
  beforeEach(() => {
    addTask.mockReset().mockResolvedValue({ id: 'S-301', title: '補登入頁面' } as Task);
    checkNewTask.mockReset().mockResolvedValue({ checked: false, summary: '', findings: [] });
  });

  it('AI 檢查進行中：新增按鈕停用，再按或按 Enter 都不會再檢查或新增第二次', async () => {
    const pending = deferred<TaskOverlapCheck>();
    checkNewTask.mockReturnValue(pending.promise);
    const user = userEvent.setup();
    renderDialog();
    await user.type(screen.getByLabelText('標題'), '補登入頁面');
    await user.click(screen.getByRole('button', { name: '新增' }));

    expect(await screen.findByText('AI 正在檢查是否和其他任務重複…')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /新增/ })).toBeDisabled();
    await user.type(screen.getByLabelText('標題'), '{enter}');
    expect(checkNewTask).toHaveBeenCalledTimes(1);

    pending.resolve({ checked: false, summary: '', findings: [] });
    await vi.waitFor(() => expect(addTask).toHaveBeenCalledTimes(1));
  });

  it('看 AI 提醒時按 Enter 不會重新檢查；新增進行中「仍要新增」停用', async () => {
    checkNewTask.mockResolvedValue(BOTH);
    const pendingAdd = deferred<Task>();
    addTask.mockReturnValue(pendingAdd.promise);
    const user = userEvent.setup();
    renderDialog();
    await fillAndSubmit(user);
    const confirm = await screen.findByRole('button', { name: '仍要新增' });
    await user.keyboard('{enter}');
    expect(checkNewTask).toHaveBeenCalledTimes(1);

    await user.click(confirm);
    await vi.waitFor(() => expect(screen.getByRole('button', { name: /仍要新增/ })).toBeDisabled());
    await user.click(screen.getByRole('button', { name: /仍要新增/ }));
    expect(addTask).toHaveBeenCalledTimes(1);
    pendingAdd.resolve({ id: 'S-301', title: '補登入頁面' } as Task);
  });

  it('DUPLICATE_TASK：顯示「剛剛已經新增過同名的任務」，不是一般的「新增沒有成功」', async () => {
    addTask.mockRejectedValue(new ApiError('這個任務剛剛已經新增過了', 409, 'DUPLICATE_TASK'));
    const user = userEvent.setup();
    renderDialog();
    await fillAndSubmit(user);
    expect(await screen.findByText('已經新增過了')).toBeInTheDocument();
    expect(screen.getByText(/剛剛已經新增過同名的任務/)).toBeInTheDocument();
    expect(screen.queryByText('新增沒有成功')).toBeNull();
  });

  it('自訂 branch 被拒絕（長得像別的任務編號）：訊息顯示在 branch 欄位下面，不是大紅框', async () => {
    addTask.mockRejectedValue(new ApiError('branch 名稱開頭的編號 S215 是 S-215 的編號，請換一個名稱避免混淆', 422, 'VALIDATION_ERROR'));
    const user = userEvent.setup();
    renderDialog();
    await user.type(screen.getByLabelText('標題'), '補登入頁面');
    await user.type(screen.getByLabelText('branch 名稱（選填）'), 'feat/S215-login');
    await user.click(screen.getByRole('button', { name: '新增' }));
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText(/S215 是 S-215 的編號/)).toBeInTheDocument();
    expect(screen.getByLabelText('branch 名稱（選填）')).toHaveAttribute('aria-invalid', 'true');
    expect(screen.queryByText('新增沒有成功')).toBeNull();
  });

  it('其他錯誤（和 branch 無關）仍然顯示「新增沒有成功」', async () => {
    addTask.mockRejectedValue(new ApiError('這個 Sprint 已結束，不能再新增任務', 409, 'INVALID_STATE'));
    const user = userEvent.setup();
    renderDialog();
    await fillAndSubmit(user);
    expect(await screen.findByText('新增沒有成功')).toBeInTheDocument();
  });
});
