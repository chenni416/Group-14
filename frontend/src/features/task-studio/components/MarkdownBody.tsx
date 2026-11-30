import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';

/**
 * 以 GitHub 的方式顯示 Markdown（標題、清單、勾選框、表格、程式碼、連結）。
 * react-markdown 預設不渲染原始 HTML，PR 說明裡的 HTML 只會顯示成文字，不會執行。
 * 專案沒有 @tailwindcss/typography，各元素的樣式寫在這裡，維持和其他卡片一致的字級與灰階。
 */
const components: Components = {
  h1: ({ children }) => <h3 className="mb-2 mt-4 border-b border-gray-100 pb-1 text-base font-semibold text-gray-900 first:mt-0">{children}</h3>,
  h2: ({ children }) => <h4 className="mb-2 mt-4 border-b border-gray-100 pb-1 text-[15px] font-semibold text-gray-900 first:mt-0">{children}</h4>,
  h3: ({ children }) => <h5 className="mb-1.5 mt-3 text-sm font-semibold text-gray-900 first:mt-0">{children}</h5>,
  h4: ({ children }) => <h6 className="mb-1 mt-3 text-sm font-semibold text-gray-800 first:mt-0">{children}</h6>,
  h5: ({ children }) => <h6 className="mb-1 mt-3 text-sm font-medium text-gray-800 first:mt-0">{children}</h6>,
  h6: ({ children }) => <h6 className="mb-1 mt-3 text-sm font-medium text-gray-600 first:mt-0">{children}</h6>,
  p: ({ children }) => <p className="my-2 first:mt-0 last:mb-0">{children}</p>,
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer" className="text-sky-700 underline-offset-2 hover:underline">
      {children}
    </a>
  ),
  ul: ({ className, children }) => (
    // 勾選清單（- [ ]）不顯示項目符號
    <ul className={className?.includes('contains-task-list') ? 'my-2 space-y-1 pl-1' : 'my-2 list-disc space-y-1 pl-5'}>{children}</ul>
  ),
  ol: ({ children }) => <ol className="my-2 list-decimal space-y-1 pl-5">{children}</ol>,
  li: ({ className, children }) => <li className={className?.includes('task-list-item') ? 'flex items-start gap-2' : undefined}>{children}</li>,
  input: ({ type, checked }) =>
    type === 'checkbox' ? (
      <input type="checkbox" checked={!!checked} readOnly disabled className="mt-1 h-3.5 w-3.5 shrink-0 accent-neutral-900" />
    ) : null,
  blockquote: ({ children }) => <blockquote className="my-2 border-l-2 border-gray-200 pl-3 text-gray-600">{children}</blockquote>,
  hr: () => <hr className="my-3 border-gray-100" />,
  code: ({ className, children }) =>
    // 有 language-* 的是程式碼區塊（外層 pre 負責樣式），其他是行內程式碼
    className?.startsWith('language-') ? (
      <code className={className}>{children}</code>
    ) : (
      <code className="rounded bg-gray-100 px-1 py-0.5 font-mono text-[0.85em] text-gray-800">{children}</code>
    ),
  pre: ({ children }) => (
    <pre className="my-2 overflow-x-auto rounded-xl bg-gray-900 p-3 font-mono text-xs leading-5 text-gray-100 [&_code]:bg-transparent [&_code]:p-0 [&_code]:text-gray-100">
      {children}
    </pre>
  ),
  table: ({ children }) => (
    <div className="my-2 overflow-x-auto">
      <table className="w-full border-collapse text-left text-xs">{children}</table>
    </div>
  ),
  th: ({ children }) => <th className="border border-gray-200 bg-gray-50 px-2 py-1 font-medium text-gray-700">{children}</th>,
  td: ({ children }) => <td className="border border-gray-200 px-2 py-1 align-top text-gray-700">{children}</td>,
  img: ({ src, alt }) => <img src={src} alt={alt ?? ''} className="my-2 max-w-full rounded-lg border border-gray-100" loading="lazy" />,
};

export function MarkdownBody({ source }: { source: string }) {
  return (
    <div className="break-words text-sm leading-6 text-gray-800">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {source}
      </ReactMarkdown>
    </div>
  );
}
