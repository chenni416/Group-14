import { renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { DRAWER_TABS, defaultTab, useTaskDrawer } from '../useTaskDrawer';

const at = (url: string) => renderHook(() => useTaskDrawer(), { wrapper: ({ children }: { children: ReactNode }) => <MemoryRouter initialEntries={[url]}>{children}</MemoryRouter> });

describe('任務詳情的分頁', () => {
  it('沒有執行計畫分頁；舊連結的 ?tab=plan 退回預設分頁', () => {
    expect(DRAWER_TABS).not.toContain('plan');
    expect(at('/board?task=S-1&tab=plan').result.current.tab).toBeNull();
    expect(at('/board?task=S-1&tab=delivery').result.current.tab).toBe('delivery');
  });

  it('預設：開 PR 之後看驗收，其他狀態看規格', () => {
    expect(defaultTab('TODO')).toBe('spec');
    expect(defaultTab('IN_PROGRESS')).toBe('spec');
    expect(defaultTab('IN_REVIEW')).toBe('delivery');
    expect(defaultTab('DONE')).toBe('delivery');
  });
});
