import { cn } from '@/lib/cn';

/**
 * Taskline 標誌：三條錯開的橫條像一張小甘特圖，依序是規劃（橘，AI 提案）、
 * 開發（紫，團隊執行）、審查（藍，完成）。與 public/favicon.svg 是同一個圖形。
 */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true" className={cn('h-10 w-10 shrink-0', className)}>
      <rect x="4" y="7" width="14" height="5.2" rx="2.6" fill="#F97316" />
      <rect x="10" y="13.4" width="14" height="5.2" rx="2.6" fill="#8B5CF6" />
      <rect x="16" y="19.8" width="12" height="5.2" rx="2.6" fill="#0EA5E9" />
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
