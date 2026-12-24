"""同步 GitHub 的 branch、commit、PR，並依結果推進任務狀態（規格見 docs/github.md 第 1 節、3.6、3.7）。

平常由 webhook 觸發（services/github_webhook.py 呼叫 `sync_project`）；畫面上沒有同步按鈕，
POST /github/sync 保留在 API，作為漏掉事件時的補救，兩者執行同一套同步。
所有寫入都以 GitHub 的資料為準、可以重複執行：同一份資料同步兩次，結果不變。

流程：
1. 列出 repo 的 branch，對應到任務：先看任務明確記錄的 branch（tasks.branch），再看命名規則（feat/S221-xxx → S-221）；
   都對不上的記錄在 github_branch_checks，同步之後由 services/branch_check.py 在背景請 AI 檢查
2. 每個任務 branch 用 compare 讀取相對於預設 branch 多出的 commit，寫入 github_commits
3. 列出 PR，寫入 github_pull_requests；對應到任務的 PR 另外讀取變更檔案、審查結果、CI
4. 任務狀態完全由 GitHub 決定（derive_state，每次同步重新計算，可以往前也可以往回）：
   - PR 合併到預設 branch → DONE（completion_source = github_merge），只觸發一次；
     完成之後若又開出新的 PR（開啟、非草稿、開啟時間晚於完成時間）→ 退回 In Review，清掉完成紀錄
   - 有未關閉、不是草稿的 PR → IN_REVIEW；但審查者在 GitHub 上要求修改（changes_requested）→ IN_PROGRESS，
     推新的 commit 後 GitHub 的審查狀態會重新計算，有人再核准或新審查沒有要求修改時回到 IN_REVIEW
   - branch 上有 commit，或有草稿 PR、被關閉沒合併的 PR → IN_PROGRESS
   - 什麼都沒有 → TODO
   規劃中（還沒進入 Sprint 看板）與已延後的任務不會被移動；已完成的任務只有開出新的 PR 才會退回。
   看板上沒有手動改狀態的按鈕，Active Board 只顯示結果

狀態變更改在 MemoryStore 上，由 ProjectStore 在請求結束時寫回，和成員手動操作走同一套規則與通知。
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.integrations.github import client
from app.integrations.github.branch import parse_task_code
from app.models import GithubBranchCheck as BranchCheckRow
from app.models import GithubCommit as CommitRow
from app.models import GithubPullRequest as PullRequestRow
from app.models import Project as ProjectRow
from app.models import Task as TaskRow
from app.repo.memory import MemoryStore
from app.schemas.acceptance import DeliverableItem, Delivery
from app.schemas.github import BranchCommit, SyncResult, TaskCommits, TaskTransition
from app.schemas.task import Task

BOARD_STATES = ("TODO", "IN_PROGRESS", "IN_REVIEW")
"""會依 GitHub 同步調整的狀態；DEFERRED 與規劃中的狀態不動。
DONE 只有「完成之後又開出新的 PR」時才會退回（見 reopening_pr）"""

IGNORED_BRANCH_PREFIXES = ("dependabot/", "renovate/")
"""機器人的 branch 不做 AI 檢查（沒有對應任務是正常的）"""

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
    branch_links: dict[str, str] = field(default_factory=dict)
    """任務明確記錄的 branch 名稱 → 任務編號（tasks.branch）"""
    unmapped: list[str] = field(default_factory=list)
    """這次同步看到、沒有對應任務的 branch"""
    branch_heads: dict[str, str] = field(default_factory=dict)
    """沒有對應任務的 branch → 最新的 commit"""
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
    ctx.branch_links = dict(
        db.execute(
            select(TaskRow.branch, TaskRow.code).where(TaskRow.project_id == project_id, TaskRow.branch != "")
        ).all()
    )  # type: ignore[arg-type]
    _sync_commits(ctx)
    prs = _sync_pull_requests(ctx)
    db.flush()
    _register_unmapped_branches(ctx)
    _advance_tasks(ctx, prs)
    project.github_last_synced_at = _now()
    project.github_sync_error = None
    ctx.result.synced_at = project.github_last_synced_at.isoformat(timespec="seconds")
    return ctx.result


# ---------- branch 與任務的對應 ----------


def task_code_of_branch(name: str, links: dict[str, str], task_ids: dict[str, uuid.UUID]) -> str | None:
    """branch 名稱 → 任務編號。先看任務明確記錄的 branch（tasks.branch：新 branch 的 AI 檢查會把任務的 branch
    設成成員自己開的 branch，不必改 GitHub 上的名稱），再看名稱格式（feat/S221-xxx → S-221）"""
    code = links.get(name)
    if code in task_ids:
        return code
    code = parse_task_code(name)
    return code if code in task_ids else None


# ---------- commit ----------


def _sync_commits(ctx: _Context) -> None:
    for branch in client.list_branches(ctx.token, ctx.repo):
        if branch.name == ctx.default_branch:
            continue
        code = task_code_of_branch(branch.name, ctx.branch_links, ctx.task_ids)
        if code is None:
            ctx.unmapped.append(branch.name)
            ctx.branch_heads[branch.name] = branch.sha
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
        before = ctx.result.commits
        _save_commits(ctx, branch.name, code, commits)  # type: ignore[arg-type]
        if ctx.result.commits > before and code not in ctx.result.scope_check_tasks:
            # 已經對應到任務的 branch 有新的 commit（還沒有 PR 也算）：
            # 背景會檢查有沒有做了現有條件沒涵蓋的事（scope_check）
            ctx.result.scope_check_tasks.append(code)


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
        code = task_code_of_branch(pr.head_branch, ctx.branch_links, ctx.task_ids)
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
            if new_head and code and code not in ctx.result.scope_check_tasks:
                ctx.result.scope_check_tasks.append(code)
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


# ---------- 沒有對應任務的 branch ----------


def _register_unmapped_branches(ctx: _Context) -> None:
    """第一次看到的 branch 記一筆待檢查（services/branch_check.py 在背景請 AI 檢查，每個 branch 只自動檢查一次）

    不記錄的 branch：預設 branch、dependabot／renovate，以及最近一個 PR 已經合併的舊 branch
    （第一次同步時 repo 裡已完成的 branch，不需要檢查）

    例外：原本對應到任務（已連結、已依它建立任務），但那個任務後來被刪除（`matched_task_id` 因為 ON DELETE SET NULL
    變成空）的 branch，現在又沒有任何任務對得上了：把那筆紀錄重設為待檢查，
    不然它會永遠停在「已建立任務」，這個 branch 的工作又看不到"""
    names = [n for n in ctx.unmapped if not n.startswith(IGNORED_BRANCH_PREFIXES)]
    if not names:
        return
    existing = {
        r.branch: r
        for r in ctx.db.scalars(
            select(BranchCheckRow).where(
                BranchCheckRow.repo_id == ctx.project.github_repo_id, BranchCheckRow.branch.in_(names)
            )
        )
    }
    known = set(existing)
    for name, row in existing.items():
        if row.status in ("task_created", "linked") and row.matched_task_id is None:
            row.status = "pending"
            row.attempts = 0
            row.ai_verdict = None
            row.added_criteria = []
            row.conflict_task_ids = []
            row.head_sha = ctx.branch_heads.get(name, row.head_sha)
            row.reason = "原本對應的任務已經被刪除，這個 branch 重新檢查。"
            ctx.result.new_branches.append(name)
    prs = {
        r.head_branch: r
        for r in ctx.db.scalars(
            select(PullRequestRow)
            .where(PullRequestRow.repo_id == ctx.project.github_repo_id, PullRequestRow.head_branch.in_(names))
            .order_by(PullRequestRow.opened_at)
        )
    }
    for name in names:
        if name in known:
            continue
        pr = prs.get(name)
        if pr is not None and pr.state == "merged":
            # 最近一個 PR 已經合併的舊 branch（第一次同步時 repo 裡一堆已完成的 branch）：工作已經完成，
            # 不需要檢查它屬於哪個任務，也避免對舊 branch 花 AI 費用、對任務加條件或發出無意義的通知
            continue
        inserted = ctx.db.execute(
            insert(BranchCheckRow)
            .values(
                project_id=ctx.project.id,
                repo_id=ctx.project.github_repo_id,
                branch=name,
                head_sha=ctx.branch_heads.get(name, ""),
                author_login=pr.author_login if pr else None,
                pr_number=pr.number if pr else None,
                pr_title=pr.title if pr else None,
            )
            .on_conflict_do_nothing(index_elements=["repo_id", "branch"])
            .returning(BranchCheckRow.id)
        ).scalar()
        if inserted:
            ctx.result.new_branches.append(name)


# ---------- 任務狀態 ----------


def _merged_pr(prs: Sequence[PullRequestRow], default_branch: str) -> PullRequestRow | None:
    return next(
        (p for p in prs if p.state == "merged" and p.base_branch == default_branch and not p.completed_task), None
    )


def derive_state(prs: Sequence[PullRequestRow], default_branch: str, *, has_commits: bool) -> tuple[str, str]:
    """由 GitHub 上的事實決定任務該在哪個狀態，回傳（狀態，原因）。不讀寫資料庫，可以單獨測試

    prs 是這個任務 branch 的 PR；has_commits 是 branch 相對預設 branch 有沒有多出 commit。
    合併進預設 branch 的 PR 如果已經處理過（completed_task），不會再觸發一次完成。
    """
    merged = _merged_pr(prs, default_branch)
    if merged is not None:
        return "DONE", f"PR #{merged.number} 已合併到 {default_branch}"
    open_pr = next((p for p in reversed(prs) if p.state == "open" and not p.draft), None)
    if open_pr is not None:
        if open_pr.review_state == "changes_requested":
            return "IN_PROGRESS", f"PR #{open_pr.number} 在 GitHub 上被要求修改"
        return "IN_REVIEW", f"偵測到 PR #{open_pr.number}"
    if prs:
        return "IN_PROGRESS", "branch 有草稿 PR 或沒有合併的 PR"
    if has_commits:
        return "IN_PROGRESS", "branch 上有 commit"
    return "TODO", "branch 上還沒有 commit"


def reopening_pr(prs: Sequence[PullRequestRow], completed_at: datetime | None) -> PullRequestRow | None:
    """已完成的任務之後又開出新的 PR：回傳那個 PR，沒有則回傳 None。不讀寫資料庫，可以單獨測試

    新的 PR＝開啟中、不是草稿、而且開啟時間晚於任務的完成時間（完成前就已經開著的 PR 不算）。
    沒有完成時間的舊資料，以最後一次合併的時間為準；兩者都沒有就不退回。
    """
    if completed_at is None:
        completed_at = max((p.merged_at for p in prs if p.state == "merged" and p.merged_at), default=None)
    if completed_at is None:
        return None
    return next((p for p in reversed(prs) if p.state == "open" and not p.draft and p.opened_at > completed_at), None)


def _reopen(ctx: _Context, task: Task, pr: PullRequestRow) -> None:
    """完成之後開出新的 PR：退回 In Review（GitHub 上被要求修改則是 In Progress），清掉完成紀錄，下次合併再完成一次"""
    target = "IN_PROGRESS" if pr.review_state == "changes_requested" else "IN_REVIEW"
    from_state = task.state
    task.state = target  # type: ignore[assignment]
    task.completion_source = None
    task.delivery = _delivery(task, pr, auto=True)
    _record(ctx, task, from_state, f"完成之後又開了新的 PR #{pr.number}")
    row = ctx.db.get(TaskRow, ctx.task_ids[task.id])
    if row is not None:
        row.state = target
        row.completed_at = None
        row.completion_source = None
        row.completed_by_pull_request_id = None
    if task.assignee_id:
        ctx.store.notify(
            task.assignee_id,
            "info",
            task.id,
            "",
            f"任務原本已完成，但開了新的 PR #{pr.number}，已退回 {_STATE_TEXT[target]}",
        )


def _advance_tasks(ctx: _Context, prs: list[PullRequestRow]) -> None:
    code_of = {v: k for k, v in ctx.task_ids.items()}
    prs_of: dict[str, list[PullRequestRow]] = {}
    for pr in sorted(prs, key=lambda r: r.opened_at):
        prs_of.setdefault(code_of[pr.task_id], []).append(pr)  # type: ignore[index]
    has_commits = set(
        ctx.db.scalars(
            select(CommitRow.task_id)
            .where(CommitRow.project_id == ctx.project.id, CommitRow.task_id.is_not(None))
            .distinct()
        )
    )
    for code, task in ctx.store.tasks.items():
        if code not in ctx.task_ids:
            continue
        if task.state == "DONE":  # 完成後又開了新的 PR 才退回；其他情況完成就不再變動
            done_row = ctx.db.get(TaskRow, ctx.task_ids[code])
            again = reopening_pr(prs_of.get(code, []), done_row.completed_at if done_row else None)
            if again is not None:
                _reopen(ctx, task, again)
            continue
        if task.state not in BOARD_STATES:
            continue
        task_prs = prs_of.get(code, [])
        target, reason = derive_state(task_prs, ctx.default_branch, has_commits=ctx.task_ids[code] in has_commits)
        open_pr = next((p for p in reversed(task_prs) if p.state == "open" and not p.draft), None)
        merged = _merged_pr(task_prs, ctx.default_branch)
        if target == "DONE" and merged is not None:
            _complete(ctx, task, merged)
            continue
        if open_pr is not None and (task.delivery is None or task.delivery.auto):
            task.delivery = _delivery(task, open_pr, auto=True)  # 交付內容跟著 PR 更新（AI 檢查與畫面用）
        if target != task.state:
            _transition(ctx, task, target, reason, open_pr)


def _record(ctx: _Context, task: Task, from_state: str, reason: str) -> None:
    ctx.result.transitions.append(
        TaskTransition(task_id=task.id, from_state=from_state, to_state=task.state, reason=reason)  # type: ignore[arg-type]
    )


def _transition(ctx: _Context, task: Task, to: str, reason: str, pr: PullRequestRow | None) -> None:
    from_state = task.state
    task.state = to  # type: ignore[assignment]
    _record(ctx, task, from_state, reason)
    if from_state == "IN_REVIEW":
        ctx.store.resolve_notifications(task.id, ["review", "pool"])  # 舊版留下的審查通知
    if task.assignee_id and (to == "IN_REVIEW" or (from_state == "IN_REVIEW" and to == "IN_PROGRESS")):
        ctx.store.notify(task.assignee_id, "info", task.id, "", f"{reason}，任務移到 {_STATE_TEXT[to]}")
        if to == "IN_REVIEW" and pr is not None and pr.checks_state == "failed":
            ctx.store.notify(task.assignee_id, "info", task.id, "", f"PR #{pr.number} 的 CI 未通過")


_STATE_TEXT = {"TODO": "To Do", "IN_PROGRESS": "In Progress", "IN_REVIEW": "In Review", "DONE": "Done"}


def _delivery(task: Task, pr: PullRequestRow, *, auto: bool) -> Delivery:
    """以 PR 內容填入交付欄位；之前記錄的內容保留"""
    prev = task.delivery
    provided = {d.text: d.provided for d in prev.deliverables} if prev else {}
    checks = _CHECKS_TEXT.get(pr.checks_state, "")
    same_pr = prev is not None and prev.auto and prev.pr_url == pr.url
    return Delivery(
        pr_url=pr.url,
        deliverables=[DeliverableItem(text=t, provided=provided.get(t, False)) for t in task.deliverables],
        test_note=(prev.test_note if prev and prev.test_note and not prev.auto else checks),
        unfinished=prev.unfinished if prev else "",
        questions=prev.questions if prev else "",
        # 同一個 PR 只是重新同步時保留第一次偵測到的時間，不讓每次同步都改動這筆資料
        submitted_at=prev.submitted_at if same_pr and prev else _now().isoformat(timespec="seconds"),
        auto=auto,
    )


def _complete(ctx: _Context, task: Task, pr: PullRequestRow) -> None:
    if task.delivery is None:
        task.delivery = _delivery(task, pr, auto=True)
    from_state = task.state
    task.state = "DONE"
    _record(ctx, task, from_state, f"PR #{pr.number} 已合併到 {ctx.default_branch}")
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
    if task.assignee_id:
        ctx.store.notify(task.assignee_id, "info", task.id, "", f"PR #{pr.number} 已合併，任務自動完成")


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
