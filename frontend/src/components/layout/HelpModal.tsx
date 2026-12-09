import { Modal } from '@/components/ui';
import { StateFlow } from '@/components/domain/StateFlow';

export function HelpModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Modal open={open} onClose={onClose} title="系統狀態機" description="任務從會議紀錄到完成的流程；進入 Sprint 之後，狀態完全由 GitHub 決定">
      <StateFlow />
      <h3 className="mb-3 mt-6 text-sm font-semibold text-gray-900">狀態如何隨 GitHub 更新</h3>
      <ul className="list-disc space-y-1.5 pl-5 text-sm text-gray-700">
        <li>看板上沒有手動切換狀態的按鈕：任務 branch 有 commit 就是 In Progress，開出可審查的 PR 就是 In Review，PR 合併到預設 branch 就是 Done。</li>
        <li>審查在 GitHub 的 PR 上進行；審查者要求修改時，任務會退回 In Progress。</li>
        <li>已完成的任務如果之後又開了新的 PR，會退回 In Review。</li>
        <li>新增的任務可以填 branch 名稱；沒填的話使用系統建議的名稱。</li>
      </ul>
    </Modal>
  );
}
