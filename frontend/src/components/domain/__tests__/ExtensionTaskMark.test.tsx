import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ExtensionTaskMark } from '../ExtensionTaskMark';

describe('ExtensionTaskMark（延伸任務標示）', () => {
  it('epic 是「延伸任務」時顯示文字標示（不只靠顏色）', () => {
    render(<ExtensionTaskMark epic="延伸任務" />);
    expect(screen.getByText('延伸任務')).toBeInTheDocument();
  });

  it('其他任務不顯示', () => {
    const { container, rerender } = render(<ExtensionTaskMark epic="手動任務" />);
    expect(container).toBeEmptyDOMElement();
    rerender(<ExtensionTaskMark epic={undefined} />);
    expect(container).toBeEmptyDOMElement();
  });
});
