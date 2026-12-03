"""同步 GitHub 的 branch、commit、PR，並依結果推進任務狀態（規格見 docs/github.md 第 1 節、3.6、3.7）。

目前由「同步 GitHub」按鈕手動觸發（POST /github/sync）；之後接 webhook 時，事件處理同樣呼叫這裡的函式。
所有寫入都以 GitHub 的資料為準、可以重複執行：同一份資料同步兩次，結果不變。

流程：
1. 列出 repo 的 branch，依命名規則（feat/S221-xxx → S-221）對應到任務
2. 每個任務 branch 用 compare 讀取相對於預設 branch 多出的 commit，寫入 github_commits
3. 列出 PR，寫入 github_pull_requests；對應到任務的 PR 另外讀取變更檔案、審查結果、CI
4. 推進任務狀態（每個任務只套用第一條符合的規則）：
   - PR 合併到預設 branch → DONE（completion_source = github_merge），只觸發一次
   - 有未關閉、不是草稿的 PR，任務在 TODO／IN_PROGRESS → 自動填入交付內容並送審（IN_REVIEW）
     例外：審查者要求修改之後還沒有新的 commit，不會再自動送審
   - branch 上有 commit，任務在 TODO → IN_PROGRESS
   規劃中（還沒進入 Sprint 看板）與已延後的任務不會被移動

狀態變更改在 MemoryStore 上，由 ProjectStore 在請求結束時寫回，和成員手動操作走同一套規則與通知。
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.integrations.github import client
from app.integrations.github.branch import parse_task_code
from app.models import GithubCommit as CommitRow
from app.models import GithubPullRequest as PullRequestRow
from app.models import Project as ProjectRow
from app.models import Task as TaskRow
from app.repo.memory import MemoryStore
from app.schemas.acceptance import DeliverableItem, Delivery
from app.schemas.github import BranchCommit, SyncResult, TaskCommits, TaskTransition
from app.schemas.task import Task
from app.services.task_lifecycle import send_to_review

BOARD_STATES = ("TODO", "IN_PROGRESS", "IN_REVIEW")
"""會被同步推進的狀態；DONE、DEFERRED 與規劃中的狀態不動"""

_CHECKS_TEXT = {"passed": "CI 通過", "failed": "CI 失敗", "pending": "CI 執行中"}


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class _Context:
    db: Session
    store: MemoryStore
    project: ProjectRow
    token: str
    repo: str
    default_branch: str
    task_ids: dict[str, uuid.UUID]
    """任務編號 → tasks.id"""
    result: SyncResult = field(default_factory=SyncResult)


def _linked_project(db: Session, project_id: uuid.UUID) -> ProjectRow:
    project = db.get(ProjectRow, project_id)
    if project is None:
        raise ApiError("找不到專案", status=404, code="NOT_FOUND")
    if not project.git_integration:
        raise ApiError("這個專案沒有開啟 Git 整合", status=422, code="GIT_INTEGRATION_OFF")
    if (
        project.github_link_status != "linked"
        or project.github_installation_id is None
        or project.github_repo_id is None
        or not project.github_repo_full_name
    ):
        raise ApiError("專案還沒有連結 GitHub repo，請 Leader 先到團隊設定連結", status=422, code="GITHUB_NOT_LINKED")
    return project


def sync_project(db: Session, store: MemoryStore, project_id: uuid.UUID) -> SyncResult:
    project = _linked_project(db, project_id)
    ctx = _Context(
        db=db,
        store=store,
        project=project,
        token=client.installation_token(project.github_installation_id),  # type: ignore[arg-type]
        repo=project.github_repo_full_name,  # type: ignore[arg-type]
        default_branch=project.github_default_branch or "main",
        task_ids=dict(db.execute(select(TaskRow.code, TaskRow.id).where(TaskRow.project_id == project_id)).all()),  # type: ignore[arg-type]
    )
    _sync_commits(ctx)
    prs = _sync_pull_requests(ctx)
    db.flush()
    _advance_tasks(ctx, prs)
    project.github_last_synced_at = _now()
    project.github_sync_error = None
    ctx.result.synced_at = project.github_last_synced_at.isoformat(timespec="seconds")
    return ctx.result


# ---------- commit ----------


def _sync_commits(ctx: _Context) -> None:
    for branch in client.list_branches(ctx.token, ctx.repo):
        code = parse_task_code(branch.name)
        if branch.name == ctx.default_branch or code not in ctx.task_ids:
            continue
        ctx.result.branches += 1
        # branch 最新的 commit 已經記錄過：這個 branch 沒有變動，不用再呼叫 compare
        known = ctx.db.scalar(
            select(func.count())
            .select_from(CommitRow)
            .where(CommitRow.repo_id == ctx.project.github_repo_id, CommitRow.branch == branch.name)
            .where(CommitRow.sha == branch.sha)
        )
        if known:
            continue
        commits = client.branch_commits(ctx.token, ctx.repo, ctx.default_branch, branch.name)
        _save_commits(ctx, branch.name, code, commits)  # type: ignore[arg-type]


def _save_commits(ctx: _Context, branch: str, code: str, commits: list[client.Commit]) -> None:
    repo_id = ctx.project.github_repo_id
    existing = {
        r.sha: r
        for r in ctx.db.scalars(select(CommitRow).where(CommitRow.repo_id == repo_id, CommitRow.branch == branch))
    }
    shas = {c.sha for c in commits}
    # force push 或 rebase 後不在 branch 上的 commit 移除
    gone = [sha for sha in existing if sha not in shas]
    if gone:
        ctx.db.execute(
            delete(CommitRow).where(CommitRow.repo_id == repo_id, CommitRow.branch == branch, CommitRow.sha.in_(gone))
        )
    for c in commits:
        row = existing.get(c.sha)
        if row is None:
            row = CommitRow(project_id=ctx.project.id, repo_id=repo_id, sha=c.sha, branch=branch)
            ctx.db.add(row)
            ctx.result.commits += 1
        row.message = c.message
        row.author_name = c.author_name
        row.author_login = c.author_login
        row.author_github_id = c.author_github_id
        row.url = c.url
        row.task_code = code
        row.task_id = ctx.task_ids[code]
        row.committed_at = c.committed_at
        row.synced_at = _now()


# ---------- PR ----------


def _sync_pull_requests(ctx: _Context) -> list[PullRequestRow]:
    """寫入所有 PR，回傳對應到任務的 PR"""
    existing = {
        r.github_id: r
        for r in ctx.db.scalars(select(PullRequestRow).where(PullRequestRow.repo_id == ctx.project.github_repo_id))
    }
    mapped: list[PullRequestRow] = []
    for pr in client.list_pull_requests(ctx.token, ctx.repo):
        code = parse_task_code(pr.head_branch)
        task_id = ctx.task_ids.get(code) if code else None
        row = existing.get(pr.github_id)
        new_head = row is not None and row.head_sha != pr.head_sha
        changed = row is None or row.github_updated_at != pr.updated_at or new_head
        if row is None:
            row = PullRequestRow(project_id=ctx.project.id, github_id=pr.github_id, repo_id=ctx.project.github_repo_id)
            ctx.db.add(row)
        _fill_pull_request(row, pr, code, task_id)
        # 對應到任務、且 GitHub 上有更新時，才讀取變更檔案、審查與 CI（每個 PR 要多 4 次呼叫）
        if task_id is not None and (changed or row.checks_state == "pending"):
            _fill_detail(row, client.pull_request_detail(ctx.token, ctx.repo, pr))
        if changed:
            row.synced_at = _now()
        if task_id is not None:
            ctx.result.pull_requests += 1
            mapped.append(row)
            if new_head and code and code not in ctx.result.new_commit_tasks:
                ctx.result.new_commit_tasks.append(code)
    return mapped


def _fill_pull_request(
    row: PullRequestRow, pr: client.PullRequest, code: str | None, task_id: uuid.UUID | None
) -> None:
    row.number = pr.number
    row.title = pr.title
    row.body = pr.body
    row.url = pr.url
    row.author_login = pr.author_login
    row.author_github_id = pr.author_github_id
    row.head_branch = pr.head_branch
    row.base_branch = pr.base_branch
    row.head_sha = pr.head_sha
    row.state = pr.state
    row.draft = pr.draft
    row.requested_reviewers = pr.requested_reviewers
    row.task_code = code
    row.task_id = task_id
    row.opened_at = pr.opened_at
    row.merged_at = pr.merged_at
    row.closed_at = pr.closed_at
    row.merge_commit_sha = pr.merge_commit_sha
    row.github_updated_at = pr.updated_at


def _fill_detail(row: PullRequestRow, detail: client.PullRequestDetail) -> None:
    row.additions = detail.additions
    row.deletions = detail.deletions
    row.changed_files = len(detail.changed_files)
    row.changed_file_paths = detail.changed_files
    row.review_state = detail.review_state
    row.checks_state = detail.checks_state
    row.merged_by_login = detail.merged_by_login
    row.merged_by_github_id = detail.merged_by_github_id


# ---------- 任務狀態 ----------


def _advance_tasks(ctx: _Context, prs: list[PullRequestRow]) -> None:
    code_of = {v: k for k, v in ctx.task_ids.items()}
    prs_of: dict[str, list[PullRequestRow]] = {}
    for pr in sorted(prs, key=lambda r: r.opened_at):
        prs_of.setdefault(code_of[pr.task_id], []).append(pr)  # type: ignore[index]
    latest_commit = dict(
        ctx.db.execute(
            select(CommitRow.task_id, func.max(CommitRow.committed_at))
            .where(CommitRow.project_id == ctx.project.id, CommitRow.task_id.is_not(None))
            .group_by(CommitRow.task_id)
        ).all()
    )
    for code, task in ctx.store.tasks.items():
        if task.state not in BOARD_STATES or code not in ctx.task_ids:
            continue
        task_prs = prs_of.get(code, [])
        last_commit = latest_commit.get(ctx.task_ids[code])
        merged = next(
            (
                p
                for p in task_prs
                if p.state == "merged" and p.base_branch == ctx.default_branch and not p.completed_task
            ),
            None,
        )
        open_pr = next((p for p in reversed(task_prs) if p.state == "open" and not p.draft), None)
        if merged is not None:
            _complete(ctx, task, merged)
        elif open_pr is not None and task.state in ("TODO", "IN_PROGRESS"):
            _submit(ctx, task, open_pr, last_commit)
        elif open_pr is not None and task.state == "IN_REVIEW" and task.delivery and task.delivery.auto:
            task.delivery = _delivery(task, open_pr, auto=True)  # 自動送審的交付內容跟著 PR 更新
        elif last_commit is not None and task.state == "TODO":
            _move(ctx, task, "IN_PROGRESS", "branch 上有新的 commit")


def _record(ctx: _Context, task: Task, from_state: str, reason: str) -> None:
    ctx.result.transitions.append(
        TaskTransition(task_id=task.id, from_state=from_state, to_state=task.state, reason=reason)  # type: ignore[arg-type]
    )


def _move(ctx: _Context, task: Task, to: str, reason: str) -> None:
    from_state = task.state
    task.state = to  # type: ignore[assignment]
    _record(ctx, task, from_state, reason)


def _delivery(task: Task, pr: PullRequestRow, *, auto: bool) -> Delivery:
    """以 PR 內容填入交付欄位；成員之前填過的內容保留"""
    prev = task.delivery
    provided = {d.text: d.provided for d in prev.deliverables} if prev else {}
    checks = _CHECKS_TEXT.get(pr.checks_state, "")
    return Delivery(
        pr_url=pr.url,
        deliverables=[DeliverableItem(text=t, provided=provided.get(t, False)) for t in task.deliverables],
        test_note=(prev.test_note if prev and prev.test_note and not prev.auto else checks),
        unfinished=prev.unfinished if prev else "",
        questions=prev.questions if prev else "",
        submitted_at=_now().isoformat(timespec="seconds"),
        auto=auto,
    )


def _changes_requested_since(ctx: _Context, task: Task, last_commit: datetime | None) -> bool:
    """審查者要求修改之後，branch 還沒有新的 commit"""
    asked = [r.at for r in ctx.store.records if r.task_id == task.id and r.decision == "changes"]
    if not asked:
        return False
    latest = max(datetime.fromisoformat(a) for a in asked)
    return last_commit is None or last_commit <= latest


def _submit(ctx: _Context, task: Task, pr: PullRequestRow, last_commit: datetime | None) -> None:
    if _changes_requested_since(ctx, task, last_commit):
        return
    if task.state == "TODO":
        _move(ctx, task, "IN_PROGRESS", f"偵測到 PR #{pr.number}")
    previous = task.delivery
    task.delivery = _delivery(task, pr, auto=True)
    try:
        # 和成員手動送審相同：依 Review 策略通知審查者；CI 沒過時仍然送審，但通知裡要讓審查者先知道
        send_to_review(ctx.store, task, extra="，CI 未通過" if pr.checks_state == "failed" else "")
    except ApiError as exc:
        # 找不到審查者等情況：停在 IN_PROGRESS，讓負責人處理
        task.delivery = previous
        ctx.result.warnings.append(f"{task.id}：偵測到 PR #{pr.number}，但無法自動送審（{exc.message}）")
        return
    _record(ctx, task, "IN_PROGRESS", f"偵測到 PR #{pr.number}，已自動送審")
    if task.assignee_id:
        ctx.store.notify(task.assignee_id, "info", task.id, "", f"偵測到 PR #{pr.number}，已自動送審")


def _complete(ctx: _Context, task: Task, pr: PullRequestRow) -> None:
    if task.delivery is None:
        task.delivery = _delivery(task, pr, auto=True)
    _move(ctx, task, "DONE", f"PR #{pr.number} 已合併到 {ctx.default_branch}")
    task.completion_source = "github_merge"
    pr.completed_task = True
    row = ctx.db.get(TaskRow, ctx.task_ids[task.id])
    if row is not None:
        # 資料列一起改成 DONE：db_store.save 只在「變成完成的這一刻」寫入 completion_source = review，避免覆蓋
        row.state = "DONE"
        row.completed_at = pr.merged_at or _now()
        row.completion_source = "github_merge"
        row.completed_by_pull_request_id = pr.id
    ctx.store.resolve_notifications(task.id, ["review", "pool"])
    # 合併就完成，沒有經過審查：負責人收到一般通知，Leader 另外被提醒可以補審查（任務頁的「補審查」按鈕）
    if task.assignee_id:
        ctx.store.notify(task.assignee_id, "info", task.id, "", f"PR #{pr.number} 已合併，任務自動完成")
    for m in ctx.store.members:
        if m.role == "Leader" and m.id != task.assignee_id:  # 負責人自己是 Leader 時只收一則（也不能審查自己的任務）
            ctx.store.notify(
                m.id, "info", task.id, "", f"PR #{pr.number} 已合併，任務自動完成，但還沒有經過審查。可以到任務頁補審查"
            )


# ---------- 查詢 ----------


def task_commits(db: Session, project_id: uuid.UUID, code: str) -> TaskCommits:
    """任務 branch 上的 commit（新的在前），給「交付與驗收」顯示"""
    task = db.scalar(select(TaskRow).where(TaskRow.project_id == project_id, TaskRow.code == code))
    if task is None:
        raise ApiError("找不到這個任務", status=404, code="NOT_FOUND")
    project = db.get(ProjectRow, project_id)
    rows = db.scalars(
        select(CommitRow).where(CommitRow.task_id == task.id).order_by(CommitRow.committed_at.desc(), CommitRow.sha)
    ).all()
    return TaskCommits(
        branch=task.branch,
        commits=[
            BranchCommit(
                sha=r.sha,
                message=r.message,
                author_name=r.author_name,
                author_login=r.author_login,
                url=r.url,
                branch=r.branch,
                committed_at=r.committed_at.isoformat(timespec="seconds"),
            )
            for r in rows
        ],
        synced_at=_iso(project.github_last_synced_at) if project else None,
    )


def _iso(value: datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") if value else None
