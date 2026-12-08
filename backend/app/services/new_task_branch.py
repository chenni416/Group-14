"""新增任務時填了 branch：讀 GitHub 上這個 branch 實際做的事，給「新增前檢查」整理成驗收條件的依據。

- 只在 `POST /sprints/{id}/tasks/check` 用：使用者填了 branch、專案連結了 GitHub 時，讀這個 branch 的 commit 與
  變更的檔案（一次 compare，和新 branch 的 AI 檢查是同一份資料，見 branch_check.gather_facts）
- 這一步在關閉資料庫連線之前做、不持有專案的鎖；讀不到不是錯誤：回傳說明（`branch_note`），新增仍然照常進行，
  只是沒有依 branch 整理的驗收條件
- 沒有填 branch 時不讀 GitHub，說明是空字串
"""

import logging
import uuid

from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.models import Project as ProjectRow
from app.services import branch_check, github_sync

log = logging.getLogger(__name__)

NOT_LINKED_NOTE = "專案還沒有連結 GitHub，沒有依 branch 整理驗收條件。"
NOT_FOUND_NOTE = (
    "GitHub 上找不到這個 branch（或還沒有推上去），沒有依 branch 整理驗收條件；有 commit 之後可以再建立或修改。"
)
NO_COMMITS_NOTE = "這個 branch 還沒有自己的 commit，沒有可以參考的內容，沒有依 branch 整理驗收條件。"
READ_FAILED_NOTE = "讀取 GitHub 上這個 branch 失敗，沒有依 branch 整理驗收條件，仍然可以新增。"
LIMIT_NOTE = "AI 檢查太頻繁，這次沒有依 branch 整理驗收條件。"


def branch_facts(db: Session, project_id: uuid.UUID, branch: str) -> tuple[str | None, str]:
    """回傳（給 AI 的 `<branch>` 內容，說明）：讀得到時說明是空字串；讀不到時內容是 None、說明寫原因。不會丟錯誤"""
    name = branch.strip()
    if not name:
        return None, ""
    try:
        project: ProjectRow = github_sync._linked_project(db, project_id)  # noqa: SLF001
    except ApiError:
        return None, NOT_LINKED_NOTE
    try:
        facts = branch_check.gather_facts(db, project, name)
    except ApiError as exc:
        if exc.code == "GITHUB_NOT_FOUND":
            return None, NOT_FOUND_NOTE
        log.warning("新增任務時讀取 branch %s 失敗：%s", name, exc.message)
        return None, READ_FAILED_NOTE
    except Exception:  # noqa: BLE001 - 只是參考資料：任何錯誤都不能擋住新增
        log.exception("新增任務時讀取 branch %s 失敗", name)
        return None, READ_FAILED_NOTE
    if facts is None:
        return None, NO_COMMITS_NOTE
    return branch_check.branch_text(facts), ""
