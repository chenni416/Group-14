import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/services';
import type { BranchCheck, Project } from '@/types';
import { BranchChecksButton } from '../BranchChecksButton';

vi.mock('@/services', () => ({
  USE_MOCK: false,
  api: { workspace: { getProject: vi.fn() }, github: { branchChecks: vi.fn(), recheckBranchCheck: vi.fn() } },
}));

const getProject = vi.mocked(api.workspace.getProject);
const list = vi.mocked(api.github.branchChecks);

const check = (id: string, status: BranchCheck['status']): BranchCheck => ({
  id,
  branch: `feat/${id}`,
  branchUrl: `https://github.com/o/r/tree/feat/${id}`,
  authorLogin: 'alice',
  authorMemberId: 'm1',
  prNumber: null,
  prTitle: null,
  status,
  matchedTaskId: null,
  addedCriteria: [],
  conflictTaskIds: [],
  reason: '',
  checkedAt: null,
  createdAt: '2026-12-08T06:00:00Z',
});

function renderButton() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <BranchChecksButton />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('BranchChecksButton（看板上的入口）', () => {
  beforeEach(() => {
    getProject.mockReset();
    list.mockReset();
  });

  it('專案沒有連結 GitHub repo：不顯示，也不讀取檢查結果', async () => {
    getProject.mockResolvedValue({ githubLinkStatus: 'unlinked' } as unknown as Project);
    const { container } = renderButton();
    await waitFor(() => expect(getProject).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
    expect(list).not.toHaveBeenCalled();
  });

  it('已連結但沒有任何檢查紀錄：不顯示', async () => {
    getProject.mockResolvedValue({ githubLinkStatus: 'linked' } as Project);
    list.mockResolvedValue([]);
    const { container } = renderButton();
    await waitFor(() => expect(list).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it('已連結且有檢查紀錄：顯示數量（需要留意的會標示），點開出現面板', async () => {
    getProject.mockResolvedValue({ githubLinkStatus: 'linked' } as Project);
    list.mockResolvedValue([check('a', 'linked'), check('b', 'conflict')]);
    const user = userEvent.setup();
    renderButton();

    const button = await screen.findByRole('button', { name: /新 branch 檢查/ });
    expect(screen.getByLabelText('2 個，其中 1 個需要留意')).toBeInTheDocument();
    await user.click(button);
    expect(await screen.findByRole('dialog', { name: '新 branch 檢查' })).toBeInTheDocument();
    expect(await screen.findByText('與其他任務衝突')).toBeInTheDocument();
  });
});
