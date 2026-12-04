"""向 GitHub 取得任務 PR 的程式碼變更，整理成給 AI 驗收檢查看的內容（見 code_context.py）。

讀不到（沒連結 GitHub、沒有 PR、GitHub 暫時連不上）時不會讓檢查失敗：回傳 None 與一句說明，
AI 會退回只依 PR 摘要與檔名判斷（和以前相同），畫面上也會告訴使用者這次沒有讀到程式碼。
"""

import logging
import uuid

from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.integrations.github import client
from app.schemas.task import Task
from app.services import github_sync
from app.services.code_context import ChangedFile, CodeContext, build_code_context

log = logging.getLogger(__name__)


def load_code_context(db: Session, project_id: uuid.UUID, task: Task) -> tuple[CodeContext | None, str]:
    """回傳（程式碼內容或 None，沒有讀到時的說明）"""
    if task.pr is None:
        return None, "這個任務還沒有 PR，只能依交付內容判斷。"
    try:
        project = github_sync._linked_project(db, project_id)
    except ApiError:
        return None, "專案沒有連結 GitHub，只能依 PR 摘要與檔名判斷。"
    try:
        token = client.installation_token(project.github_installation_id)  # type: ignore[arg-type]
        files = client.pull_request_files(token, project.github_repo_full_name, task.pr.number)  # type: ignore[arg-type]
    except ApiError as exc:
        log.warning("讀取 PR #%s 的程式碼失敗：%s", task.pr.number, exc.message)
        return None, f"暫時讀不到 GitHub 上的程式碼（{exc.message}），這次只依 PR 摘要與檔名判斷。"
    changed = [ChangedFile(path=f.path, status=f.status, patch=f.patch) for f in files]
    return build_code_context(changed, task.acceptance_criteria, domain=task.domain), ""
