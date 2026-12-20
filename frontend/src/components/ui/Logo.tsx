import { cn } from '@/lib/cn';

/**
 * Taskline 標誌：三根上緣對齊的直條像看板欄位從標題列垂下來，長度由長到短，
 * 依序是規劃（橘，AI 提案）、開發（紫，團隊執行）、審查（藍，完成）。與 public/favicon.svg 是同一個圖形。
 */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true" className={cn('h-10 w-10 shrink-0', className)}>
      <rect x="7" y="5" width="5.2" height="22" rx="2.6" fill="#F97316" />
      <rect x="13.4" y="5" width="5.2" height="15" rx="2.6" fill="#8B5CF6" />
      <rect x="19.8" y="5" width="5.2" height="9" rx="2.6" fill="#0EA5E9" />
    </svg>
  );
}

/** 標誌加上文字：頂部列與登入頁共用 */
export function LogoLockup() {
  return (
    <>
      <LogoMark />
      <span className="leading-tight">
        <span className="block text-base font-semibold tracking-tight text-gray-900">taskline</span>
        <span className="block text-[11px] text-gray-600">NYCU ATLAB</span>
      </span>
    </>
  );
}
