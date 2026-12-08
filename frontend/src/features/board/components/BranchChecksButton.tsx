import { GitBranch } from 'lucide-react';
import { Badge, Button, Modal } from '@/components/ui';
import { useProject } from '@/hooks/queries';
import { useDisclosure } from '@/hooks/useDisclosure';
import { useBranchChecks } from '@/hooks/useGithubSync';
import { useTaskDrawer } from '@/hooks/useTaskDrawer';
import { BRANCH_CHECK_ATTENTION } from '@/lib/branchCheck';
import { USE_MOCK } from '@/services';
import { BranchChecksPanel } from './BranchChecksPanel';

/**
 * 看板標題列的「新 branch 檢查」入口。專案沒有連結 GitHub repo、或沒有任何檢查紀錄時不顯示
 * （示範模式沒有連結 repo，仍顯示示範資料）
 */
export function BranchChecksButton() {
  const { data: project } = useProject();
  const linked = project?.githubLinkStatus === 'linked' || USE_MOCK;
  const { data: checks = [] } = useBranchChecks(linked);
  const dialog = useDisclosure();
  const drawer = useTaskDrawer();
  if (!linked || checks.length === 0) return null;
  const attention = checks.filter((c) => BRANCH_CHECK_ATTENTION.includes(c.status)).length;
  return (
    <>
      <Button size="sm" onClick={dialog.open}>
        <GitBranch className="h-3.5 w-3.5" strokeWidth={1.75} />
        新 branch 檢查
        <Badge tone={attention > 0 ? 'orange' : 'neutral'} aria-label={attention > 0 ? `${checks.length} 個，其中 ${attention} 個需要留意` : `${checks.length} 個`}>
          {checks.length}
        </Badge>
      </Button>
      <Modal open={dialog.isOpen} onClose={dialog.close} title="新 branch 檢查" className="max-w-2xl">
        <BranchChecksPanel
          onOpenTask={(id) => {
            dialog.close();
            drawer.open(id);
          }}
        />
      </Modal>
    </>
  );
}
