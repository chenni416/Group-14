// 前端自動化測試的共用設定（vitest + Testing Library，jsdom 環境）
import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

// jsdom 沒有實作捲動：元件裡的 scrollTo 在測試中什麼都不做
if (!Element.prototype.scrollTo) Element.prototype.scrollTo = () => {};

afterEach(() => {
  cleanup();
});
