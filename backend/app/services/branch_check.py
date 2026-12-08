"""新 branch 的 AI 檢查：成員自己開的 branch（名稱不符合 `feat/S221-xxx`）也追蹤得到，不必先開任務。

流程（規格見 docs/github.md「新 branch 的 AI 檢查」）：
1. 同步（手動按鈕與 webhook 共用 github_sync.sync_project）發現沒有對應任務的 branch，每個記一筆 pending
   （github_branch_checks）。對應只看任務記錄的 branch（tasks.branch）與名稱格式，
   不會、也不需要改 GitHub 上的 branch 名稱
2. 同步之後在背景執行 `run`：每個 branch 只自動檢查一次（失敗最多重試 MAX_ATTEMPTS 次），每次最多 MAX_PER_RUN 個。
   成員也可以在畫面上按「重新檢查」（`recheck`）
3. AI 判斷這個 branch 是：same_as_task（就是某個既有任務）、new_scope（任務以外的新範圍）、conflict（和別人的任務
   重複或衝突）、unclear。**AI 的輸出不被信任**：任務編號必須真的存在、條件有長度與數量限制，
   實際會做什麼由下面的規則（`apply_verdict`）決定，不由 AI 決定

規則（只改作者自己的任務，絕不修改別人的任務）：
| AI 判斷 | 條件 | 結果 |
|---|---|---|
| same_as_task | 是作者自己的任務，而且還沒有任何 branch／PR | 把任務的 branch 設成這個 branch（linked），之後照常追蹤 |
| same_as_task | 別人的任務，或任務已經有別的 branch | 不修改，通知任務負責人與作者（needs_attention） |
| same_as_task | 找不到作者對應的成員 | 不修改（unassigned） |
| new_scope | 作者在目前 Sprint 有自己的任務 | 新的驗收條件加到最相關的那個任務，標示「AI 新增」（criteria_added） |
| new_scope | 作者沒有任務、或找不到作者 | 不修改（unassigned） |
| conflict | 指到的任務存在 | 不修改，通知那些任務的負責人與作者（conflict） |

費用控制：AI 呼叫期間不持有專案的鎖、也不佔用資料庫連線（和 auto_check 相同：先讀取並整理、關掉連線、呼叫 AI，
最後再重新載入、上鎖，把結果寫回）。沒有 commit 的新 branch、超過 STALE_AFTER 沒有更新的舊 branch 不呼叫 AI。
單一 branch 失敗只記錄，不影響其他 branch，也不影響同步本身。
"""

import logging
import uuid
from collections import Counter
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.ai import audit
from app.ai.llm import LlmClient, get_llm
from app.ai.prompts import load_prompt
from app.ai.schemas import LlmBranchMatch
from app.core.errors import ApiError
from app.db.session import get_sessionmaker
from app.integrations.github import client
from app.models import GithubBranchCheck as CheckRow
from app.models import GithubCommit as CommitRow
from app.models import GithubPullRequest as PullRequestRow
from app.models import Project as ProjectRow
from app.models import Task as TaskRow
from app.repo import db_store
from app.repo.memory import MemoryStore
from app.schemas.github import BranchCheck
from app.schemas.member import Member
from app.schemas.task import Task
from app.services import criteria_change, github_sync, task_overlap
from app.services._render import block, task_text

log = logging.getLogger(__name__)

MAX_PER_RUN = 3
MAX_ATTEMPTS = 3
STALE_AFTER = timedelta(days=30)
MAX_NEW_CRITERIA = 3
"""一個 branch 最多新增幾條驗收條件"""
MAX_REASON = 500
MAX_COMMITS = 30
MAX_FILES = 60
MAX_OTHER_TASKS = 40
MAX_BODY = 2000

SessionFactory = Callable[[], AbstractContextManager[Session]]


def _now() -> datetime:
    return datetime.now(UTC)


# ---------- 規則（不呼叫 AI、不碰資料庫，可以單獨測試） ----------


@dataclass
class Outcome:
    status: str
    matched: str | None = None
    """same_as_task 對應的任務、new_scope 加了條件的任務（任務編號）"""
    added: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    reason: str = ""
    verdict: str = ""
    """AI 原本的判斷"""


def active_tasks(store: MemoryStore) -> dict[str, Task]:
    """目前進行中的 Sprint、還能修改的任務（已完成與已延後的不比對）"""
    return {
        t.id: t
        for t in store.tasks.values()
        if t.sprint_id == store.active_sprint_id and t.state in criteria_change.EDITABLE_STATES
    }


def find_author(store: MemoryStore, login: str | None) -> Member | None:
    """GitHub 帳號 → 專案成員（不分大小寫）"""
    if not login:
        return None
    return next((m for m in store.members if m.github_login and m.github_login.lower() == login.lower()), None)


def _name(store: MemoryStore, member_id: str) -> str:
    return next((m.name for m in store.members if m.id == member_id), "成員")


def clean_criteria(task: Task, texts: list[str]) -> list[str]:
    """AI 建議的新條件：長度、數量限制，去掉任務已有的和彼此重複的"""
    seen = {"".join(c.split()).lower() for c in task.acceptance_criteria}
    room = criteria_change.MAX_CRITERIA - len(task.acceptance_criteria)
    limit = min(MAX_NEW_CRITERIA, room)
    out: list[str] = []
    for raw in texts[:10]:
        if len(out) >= limit:
            break
        text = " ".join(raw.split())
        key = "".join(text.split()).lower()
        if not criteria_change.MIN_TEXT <= len(text) <= criteria_change.MAX_TEXT or key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _notify(store: MemoryStore, to_id: str, task_id: str, from_id: str, text: str) -> None:
    if to_id and to_id != from_id:
        store.notify(to_id, "info", task_id, from_id, text)


def apply_verdict(
    store: MemoryStore, branch: str, author: Member | None, verdict: LlmBranchMatch, busy_tasks: set[str]
) -> Outcome:
    """把 AI 的判斷依規則套用到任務。busy_tasks：GitHub 上已經有 commit 或 PR 的任務編號"""
    candidates = active_tasks(store)
    own = {i: t for i, t in candidates.items() if author is not None and t.assignee_id == author.id}
    reason = " ".join(verdict.reason.split())[:MAX_REASON]
    by = author.id if author else ""
    task = candidates.get(verdict.task_id or "")

    if verdict.verdict == "same_as_task":
        if task is None:
            audit.note("branch_unknown_task", f"AI 指到不存在的任務：{verdict.task_id}", task_id=verdict.task_id)
            return Outcome("unclear", reason="AI 指到的任務不在目前的 Sprint，沒有採用。", verdict=verdict.verdict)
        if author is None:
            return Outcome(
                "unassigned",
                task.id,
                reason=f"{reason}（找不到這位作者對應的專案成員，沒有修改任何任務）",
                verdict=verdict.verdict,
            )
        if task.id not in own:
            owner = _name(store, task.assignee_id)
            note = f"新 branch「{branch}」看起來是 {task.id} 的工作，但那是 {owner} 負責的任務，所以沒有修改。{reason}"
            _notify(
                store,
                task.assignee_id,
                task.id,
                by,
                f"{author.name} 的新 branch「{branch}」看起來是這個任務的工作：{reason}",
            )
            _notify(store, author.id, task.id, "", note)
            return Outcome(
                "needs_attention",
                task.id,
                reason=f"{reason}（{task.id} 是 {owner} 負責的任務，沒有修改，已通知對方）",
                verdict=verdict.verdict,
            )
        if task.id in busy_tasks:
            return Outcome(
                "needs_attention",
                task.id,
                reason=f"{reason}（{task.id} 已經有 branch 或 PR 在追蹤，沒有修改）",
                verdict=verdict.verdict,
            )
        task.branch = branch
        _notify(
            store, author.id, task.id, "", f"已把 {task.id} 的 branch 設為「{branch}」，之後的 commit 與 PR 會照常追蹤"
        )
        return Outcome("linked", task.id, reason=reason, verdict=verdict.verdict)

    if verdict.verdict == "new_scope":
        if author is None or not own:
            why = "找不到這位作者對應的專案成員" if author is None else "作者在目前的 Sprint 沒有自己的任務"
            return Outcome("unassigned", reason=f"{reason}（{why}，沒有新增驗收條件）", verdict=verdict.verdict)
        target = own.get(verdict.task_id or "")
        if target is None:
            audit.note("branch_not_own_task", f"AI 指到不是作者自己的任務：{verdict.task_id}", task_id=verdict.task_id)
            return Outcome("unclear", reason="AI 指到的任務不是作者自己的任務，沒有採用。", verdict=verdict.verdict)
        texts = clean_criteria(target, verdict.new_criteria)
        added: list[str] = []
        try:
            for text in texts:
                criteria_change.add_by_branch_ai(store, target, author, branch, text, f"新增範圍：{reason}")
                added.append(text)
        except ApiError as exc:
            return Outcome("needs_attention", target.id, added=added, reason=exc.message, verdict=verdict.verdict)
        if not added:
            return Outcome(
                "unclear",
                target.id,
                reason=f"{reason}（沒有可以新增的新條件：已經有，或條件數量已達上限）",
                verdict=verdict.verdict,
            )
        return Outcome("criteria_added", target.id, added=added, reason=reason, verdict=verdict.verdict)

    if verdict.verdict == "conflict":
        ids = [i for i in dict.fromkeys(verdict.conflict_task_ids) if i in candidates][:5]
        if not ids:
            audit.note("branch_unknown_conflict", "AI 指到的衝突任務都不存在", task_ids=verdict.conflict_task_ids)
            return Outcome("unclear", reason="AI 指到的衝突任務不在目前的 Sprint，沒有採用。", verdict=verdict.verdict)
        who = author.name if author else "有人"
        for i in ids:
            t = candidates[i]
            _notify(store, t.assignee_id, i, by, f"{who} 的新 branch「{branch}」可能和 {i} 重複或衝突：{reason}")
        if author is not None:
            _notify(
                store, author.id, ids[0], "", f"你的新 branch「{branch}」可能和 {'、'.join(ids)} 重複或衝突：{reason}"
            )
        return Outcome("conflict", conflicts=ids, reason=reason, verdict=verdict.verdict)

    return Outcome("unclear", reason=reason or "AI 無法判斷這個 branch 的用途。", verdict="unclear")


# ---------- 整理給 AI 的資料 ----------


@dataclass
class Facts:
    branch: str
    author_login: str | None
    pr_number: int | None
    pr_title: str | None
    pr_body: str
    commits: list[str]
    files: list[str]
    head_sha: str
    latest_commit_at: datetime | None


def _task_line(store: MemoryStore, t: Task) -> str:
    criteria = "；".join(t.acceptance_criteria[:3])
    return (
        f"{t.id} | {_name(store, t.assignee_id)} | {t.title} | 條件：{criteria or '（無）'}"
        f" | 前置：{task_overlap.prerequisites_text(store, t)}"
    )


def branch_text(facts: Facts) -> str:
    """`<branch>` 區塊的內容：branch、作者、PR、commit 訊息與變更的檔案（依 branch 建立任務時也用同一份）"""
    return (
        f"branch：{facts.branch}\n作者：{facts.author_login or '（不明）'}\n"
        f"PR：{('#' + str(facts.pr_number) + ' ' + (facts.pr_title or '')) if facts.pr_number else '（沒有 PR）'}\n"
        f"PR 說明：{facts.pr_body[:MAX_BODY] or '（無）'}\n"
        f"commit 訊息（新的在前）：\n"
        + "\n".join(f"- {m}" for m in facts.commits[:MAX_COMMITS])
        + "\n變更的檔案：\n"
        + "\n".join(f"- {f}" for f in facts.files[:MAX_FILES])
    )


def render_user(store: MemoryStore, facts: Facts, author: Member | None) -> str:
    branch = branch_text(facts)
    tasks = active_tasks(store)
    own = [t for t in tasks.values() if author is not None and t.assignee_id == author.id]
    others = [t for t in tasks.values() if t not in own][:MAX_OTHER_TASKS]
    own_text = (
        "\n".join(f"{task_text(t)}\n  目前的 branch：{t.branch or '（無）'}" for t in own)
        if own
        else "（找不到作者對應的成員，或作者在目前的 Sprint 沒有任務）"
    )
    return (
        block("branch", branch)
        + "\n\n"
        + block("author_tasks", own_text)
        + "\n\n"
        + block("other_tasks", "\n".join(_task_line(store, t) for t in others))
    )


def _busy_tasks(db: Session, project_id: uuid.UUID) -> set[str]:
    """GitHub 上已經有 commit 或 PR 的任務編號"""
    commits = db.scalars(
        select(CommitRow.task_code)
        .where(CommitRow.project_id == project_id, CommitRow.task_code.is_not(None))
        .distinct()
    )
    prs = db.scalars(
        select(PullRequestRow.task_code)
        .where(PullRequestRow.project_id == project_id, PullRequestRow.task_code.is_not(None))
        .distinct()
    )
    return {c for c in [*commits, *prs] if c}


# ---------- 執行 ----------


def _gather(db: Session, project: ProjectRow, row: CheckRow) -> Facts | None:
    """向 GitHub 讀 branch 的 commit 與變更檔案（一次 compare）；沒有 commit 回傳 None"""
    return gather_facts(db, project, row.branch, row.repo_id)


def gather_facts(db: Session, project: ProjectRow, branch: str, repo_id: int | None = None) -> Facts | None:
    """向 GitHub 讀這個 branch 的 commit 與變更檔案（一次 compare），再從資料庫找它的 PR；沒有 commit 回傳 None。
    GitHub 上找不到這個 branch 時會丟 ApiError（GITHUB_NOT_FOUND）。
    新 branch 的 AI 檢查與「新增任務時填了 branch」的檢查（services/new_task_branch.py）共用"""
    token = client.installation_token(project.github_installation_id)  # type: ignore[arg-type]
    default = project.github_default_branch or "main"
    commits, files = client.branch_compare(token, project.github_repo_full_name, default, branch)  # type: ignore[arg-type]
    if not commits:
        return None
    pr = db.scalars(
        select(PullRequestRow)
        .where(
            PullRequestRow.repo_id == (repo_id if repo_id is not None else project.github_repo_id),
            PullRequestRow.head_branch == branch,
        )
        .order_by(PullRequestRow.opened_at.desc())
    ).first()
    logins = Counter(c.author_login for c in commits if c.author_login)
    author = pr.author_login if pr else (logins.most_common(1)[0][0] if logins else None)
    return Facts(
        branch=branch,
        author_login=author,
        pr_number=pr.number if pr else None,
        pr_title=pr.title if pr else None,
        pr_body=pr.body if pr else "",
        commits=[c.message for c in commits],
        files=files,
        head_sha=commits[0].sha,
        latest_commit_at=commits[0].committed_at,
    )


def _finish(
    row: CheckRow, outcome: Outcome, facts: Facts | None, author: Member | None, matched_id: uuid.UUID | None
) -> None:
    row.status = outcome.status
    row.ai_verdict = outcome.verdict or None
    row.reason = outcome.reason
    row.added_criteria = outcome.added
    row.conflict_task_ids = outcome.conflicts
    row.matched_task_id = matched_id
    row.checked_at = _now()
    if facts is not None:
        row.head_sha = facts.head_sha
        row.author_login = facts.author_login
        row.pr_number = facts.pr_number
        row.pr_title = facts.pr_title
    row.author_member_id = uuid.UUID(author.id) if author and _is_uuid(author.id) else None


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def check_branch(
    project_id: uuid.UUID, check_id: uuid.UUID, llm: LlmClient, session: SessionFactory | None = None
) -> uuid.UUID | None:
    """檢查一個 branch 並寫回結果。失敗時記錄 failed 並累計次數（不往外拋）；回傳 check_id（不存在時 None）"""
    session = session or get_sessionmaker()
    try:
        # 1. 讀取：整理要給 AI 的資料，然後把連線還回去
        with session() as db:
            row = db.get(CheckRow, check_id)
            if row is None:
                return None
            if row.status == "task_created":  # 已經依這個 branch 建立任務了（services/branch_task.py）：不再檢查
                return check_id
            project = github_sync._linked_project(db, project_id)  # noqa: SLF001
            linked = db.scalar(
                select(TaskRow.code).where(TaskRow.project_id == project_id, TaskRow.branch == row.branch)
            )
            if linked is not None:  # 已經有任務記錄了這個 branch（例如先前已連結）：不必再問 AI
                _settle_linked(db, row, linked)
                db.commit()
                return check_id
            facts = _gather(db, project, row)
            if facts is None:
                row.status, row.checked_at, row.reason = (
                    "pending",
                    _now(),
                    "這個 branch 還沒有自己的 commit，有 commit 之後再檢查。",
                )
                db.commit()
                return check_id
            if _now() - facts.latest_commit_at > STALE_AFTER:
                row.status, row.checked_at = "unclear", _now()
                row.reason = (
                    f"這個 branch 超過 {STALE_AFTER.days} 天沒有更新，沒有請 AI 檢查。需要的話可以手動重新檢查。"
                )
                row.head_sha = facts.head_sha
                db.commit()
                return check_id
            store, _ = db_store.load(db, project_id)
            author = find_author(store, facts.author_login)
            user = render_user(store, facts, author)
        # 2. 呼叫 AI（沒有鎖、沒有連線）
        verdict = llm.generate_json(system=load_prompt("branch_match"), user=user, schema=LlmBranchMatch)
        # 3. 寫回：重新載入（這時才上鎖），任務可能已經改變
        with session() as db:
            store, snap = db_store.load(db, project_id, lock=True)
            row = db.get(CheckRow, check_id)
            if row is None:
                return None
            author = find_author(store, facts.author_login)
            outcome = apply_verdict(store, facts.branch, author, verdict, _busy_tasks(db, project_id))
            matched_id = None
            if outcome.matched:
                matched_id = db.scalar(
                    select(TaskRow.id).where(TaskRow.project_id == project_id, TaskRow.code == outcome.matched)
                )
            db_store.save(db, store, snap)
            _finish(row, outcome, facts, author, matched_id)
            db.commit()
    except Exception as exc:  # noqa: BLE001 - 背景工作：任何錯誤都只記錄，不影響同步
        log.exception("檢查新 branch 失敗：%s", check_id)
        _mark_failed(session, check_id, exc)
    return check_id


def _settle_linked(db: Session, row: CheckRow, code: str) -> None:
    row.status, row.checked_at = "linked", _now()
    row.matched_task_id = db.scalar(
        select(TaskRow.id).where(TaskRow.project_id == row.project_id, TaskRow.code == code)
    )
    if not row.reason:
        row.reason = f"{code} 已經記錄了這個 branch。"


def _mark_failed(session: SessionFactory, check_id: uuid.UUID, exc: Exception) -> None:
    message = exc.message if isinstance(exc, ApiError) else f"{type(exc).__name__}: {exc}"
    try:
        with session() as db:
            row = db.get(CheckRow, check_id)
            if row is not None:
                row.status, row.checked_at = "failed", _now()
                row.attempts = (row.attempts or 0) + 1
                row.reason = f"AI 檢查失敗：{message}"[:MAX_REASON]
                db.commit()
    except Exception:  # noqa: BLE001
        log.exception("記錄 branch 檢查失敗時又發生錯誤：%s", check_id)


def pending_ids(db: Session, project_id: uuid.UUID) -> list[uuid.UUID]:
    """等待檢查的 branch：沒檢查過的，以及失敗但還沒超過重試次數的；最久沒處理的先"""
    return list(
        db.scalars(
            select(CheckRow.id)
            .where(CheckRow.project_id == project_id)
            .where(
                or_(CheckRow.status == "pending", (CheckRow.status == "failed") & (CheckRow.attempts < MAX_ATTEMPTS))
            )
            .order_by(CheckRow.checked_at.asc().nulls_first(), CheckRow.created_at)
            .limit(MAX_PER_RUN)
        )
    )


def run(project_id: uuid.UUID, llm: LlmClient | None = None) -> list[str]:
    """同步之後在背景執行：檢查等待中的 branch，回傳這次處理的 branch 名稱"""
    session = get_sessionmaker()
    with session() as db:
        ids = pending_ids(db, project_id)
    if not ids:
        return []
    try:
        client_llm = llm or get_llm()
    except ApiError as exc:
        log.warning("新 branch 的 AI 檢查：AI 無法使用（%s）", exc.message)
        return []
    done: list[str] = []
    for check_id in ids:
        if check_branch(project_id, check_id, client_llm, session) is not None:
            with session() as db:
                row = db.get(CheckRow, check_id)
                if row is not None:
                    done.append(row.branch)
    return done


def recheck(project_id: uuid.UUID, check_id: uuid.UUID, llm: LlmClient | None = None) -> None:
    """成員按「重新檢查」：同樣的規則再跑一次（AI 不能用時回傳錯誤，讓畫面顯示原因）"""
    check_branch(project_id, check_id, llm or get_llm())


# ---------- 查詢 ----------


def _branch_url(repo: str | None, branch: str) -> str:
    return f"https://github.com/{repo}/tree/{quote(branch, safe='/')}" if repo else ""


def to_schema(row: CheckRow, repo: str | None, task_code: str | None) -> BranchCheck:
    return BranchCheck(
        id=str(row.id),
        branch=row.branch,
        branch_url=_branch_url(repo, row.branch),
        author_login=row.author_login,
        author_member_id=str(row.author_member_id) if row.author_member_id else None,
        pr_number=row.pr_number,
        pr_title=row.pr_title,
        status=row.status,  # type: ignore[arg-type]
        matched_task_id=task_code,
        added_criteria=[str(c) for c in row.added_criteria or []],
        conflict_task_ids=[str(c) for c in row.conflict_task_ids or []],
        reason=row.reason,
        checked_at=row.checked_at.isoformat(timespec="seconds") if row.checked_at else None,
        created_at=row.created_at.isoformat(timespec="seconds"),
    )


def list_checks(db: Session, project_id: uuid.UUID) -> list[BranchCheck]:
    """專案的 branch 檢查，新的在前"""
    project = db.get(ProjectRow, project_id)
    repo = project.github_repo_full_name if project else None
    rows = db.execute(
        select(CheckRow, TaskRow.code)
        .outerjoin(TaskRow, TaskRow.id == CheckRow.matched_task_id)
        .where(CheckRow.project_id == project_id)
        .order_by(CheckRow.created_at.desc(), CheckRow.branch)
    ).all()
    return [to_schema(r, repo, code) for r, code in rows]


def get_check(db: Session, project_id: uuid.UUID, check_id: uuid.UUID) -> BranchCheck:
    return next((c for c in list_checks(db, project_id) if c.id == str(check_id)), None) or _not_found()


def _not_found() -> BranchCheck:
    raise ApiError("找不到這個 branch 的檢查紀錄", status=404, code="NOT_FOUND")
