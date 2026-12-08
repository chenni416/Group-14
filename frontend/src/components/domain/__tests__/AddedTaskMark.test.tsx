import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AddedTaskMark } from '../AddedTaskMark';
import { ExtensionTaskMark } from '../ExtensionTaskMark';

describe('AddedTaskMark（新增的任務標示）', () => {
  it('手動新增的任務顯示文字標示（不只靠顏色）', () => {
    render(<AddedTaskMark epic="手動任務" />);
    expect(screen.getByText('新增的任務')).toBeInTheDocument();
  });

  it('Leader 在規劃頁新增的草稿不顯示', () => {
    const { container } = render(<AddedTaskMark epic="手動任務" story="Leader 新增" />);
    expect(container).toBeEmptyDOMElement();
  });

  it('後端算好的 added=false（例如規劃草稿）不顯示', () => {
    const { container } = render(<AddedTaskMark epic="手動任務" story="家寧 新增" added={false} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('其他任務不顯示', () => {
    const { container, rerender } = render(<AddedTaskMark epic="Sprint 2" />);
    expect(container).toBeEmptyDOMElement();
    rerender(<AddedTaskMark epic={undefined} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('延伸任務只顯示「延伸任務」，不會同時出現「新增的任務」', () => {
    render(
      <>
        <ExtensionTaskMark epic="延伸任務" />
        <AddedTaskMark epic="延伸任務" />
      </>,
    );
    expect(screen.getByText('延伸任務')).toBeInTheDocument();
    expect(screen.queryByText('新增的任務')).toBeNull();
  });

  it('手動任務不會出現「延伸任務」', () => {
    render(
      <>
        <ExtensionTaskMark epic="手動任務" />
        <AddedTaskMark epic="手動任務" />
      </>,
    );
    expect(screen.queryByText('延伸任務')).toBeNull();
    expect(screen.getByText('新增的任務')).toBeInTheDocument();
  });
});
