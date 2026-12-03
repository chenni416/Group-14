"""AI 驗收檢查要看的程式碼：把 PR 的檔案變更整理成「帶行號、有預算、已遮蔽金鑰」的文字。

- 每一行新增（或前後文）的程式碼前面標上它在新檔案裡的行號（`L42 + code`），
  AI 才能引用真實的行號；程式事後也用同一份行號驗證 AI 引用的 `檔案:行號` 真的存在
- 敏感檔案（.env、私鑰、含 secret 的檔名）整個不送；其他內容送出前先遮蔽金鑰格式
- 總量與單檔都有上限，與驗收條件比較有關的檔案排前面；超過的省略並標示
- 純函式，不連 GitHub、不呼叫模型，方便測試
"""

import re
from dataclasses import dataclass, field

from app.services._secrets import find_secrets, mask

MAX_TOTAL_CHARS = 60_000
MAX_FILE_CHARS = 8_000
MIN_REMAINING = 600
"""剩下的預算少於這個字數就不再放新的檔案"""


@dataclass(frozen=True)
class ChangedFile:
    path: str
    status: str
    """added、modified、removed、renamed…（GitHub 的 status）"""
    patch: str | None
    """unified diff；二進位或太大的檔案 GitHub 不提供，為 None"""


@dataclass
class CodeContext:
    text: str
    """送給模型的內容（已帶行號、已遮蔽金鑰）"""
    lines: dict[str, set[int]] = field(default_factory=dict)
    """檔案路徑 → 內容裡看得到的行號，用來驗證 AI 引用的 檔案:行號"""
    read: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    """略過的檔案，附原因，例如「package-lock.json（鎖定檔）」"""
    truncated: bool = False


_SENSITIVE = re.compile(
    r"(^|/)(\.env(\..*)?|id_rsa.*|.*\.pem|.*\.key|.*\.p12|.*secret.*|.*credential.*)$", re.IGNORECASE
)
_LOCKFILE = re.compile(
    r"(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|uv\.lock|poetry\.lock|Pipfile\.lock|Cargo\.lock|go\.sum)$"
)
_GENERATED = re.compile(r"(\.min\.(js|css)|\.map)$|(^|/)(dist|build|node_modules|\.venv|__pycache__)/")
_BINARY = re.compile(r"\.(png|jpe?g|gif|svg|ico|webp|pdf|zip|gz|woff2?|ttf|eot|mp4|mov)$", re.IGNORECASE)
_ARTIFACT = re.compile(r"(^|/)(results|logs?)/|\.(jsonl|log)$", re.IGNORECASE)
"""測試或程式執行產生的結果與紀錄檔：不是被驗收的程式碼，也很大，不送"""
_DOC = re.compile(r"(^|/)(docs?|documentation)/|\.(md|mdx|rst|txt)$", re.IGNORECASE)
_TEST_FILE = re.compile(r"(^|/)(tests?|__tests__|spec)/|[._-](test|spec)\.", re.IGNORECASE)
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_TEST_HINT = re.compile(r"測試|test", re.IGNORECASE)


def skip_reason(path: str, patch: str | None) -> str | None:
    if _SENSITIVE.search(path):
        return "敏感檔案，不送出"
    if _LOCKFILE.search(path):
        return "鎖定檔"
    if _GENERATED.search(path):
        return "產生或壓縮的檔案"
    if _BINARY.search(path):
        return "圖片或二進位檔"
    if _ARTIFACT.search(path):
        return "輸出結果或紀錄檔"
    if not patch:
        return "沒有可讀的變更內容（太大或二進位）"
    return None


def annotate(patch: str) -> tuple[str, set[int]]:
    """把 unified diff 的每一行標上新檔案的行號；回傳（文字，看得到的行號）"""
    out: list[str] = []
    visible: set[int] = set()
    line = 0
    for raw in patch.splitlines():
        hunk = _HUNK.match(raw)
        if hunk:
            line = int(hunk.group(1))
            out.append("…")
        elif raw.startswith("\\"):  # \ No newline at end of file
            continue
        elif raw.startswith("+"):
            out.append(f"L{line} + {raw[1:]}")
            visible.add(line)
            line += 1
        elif raw.startswith("-"):
            out.append(f"     - {raw[1:]}")
        else:  # 前後文（以空白開頭，空白行有時整行是空字串）
            out.append(f"L{line}   {raw[1:]}")
            visible.add(line)
            line += 1
    return "\n".join(out), visible


def _keywords(criteria: list[str]) -> list[str]:
    words = {w.lower() for ac in criteria for w in re.findall(r"[A-Za-z][A-Za-z0-9_]{2,}|\d{3,}", ac)}
    return sorted(words)


def _tier(path: str, wants_tests: bool) -> int:
    """讀取的先後順序：0 原始碼（驗收條件通常在檢查這個）→ 1 測試 → 2 文件與資料。
    變更很大、額度不夠時，先讀原始碼，文件與測試排後面；條件提到測試時，測試和原始碼一樣優先"""
    if _DOC.search(path):
        return 2
    if _TEST_FILE.search(path):
        return 0 if wants_tests else 1
    return 0


def _relevance(file: ChangedFile, words: list[str], wants_tests: bool) -> int:
    path = file.path.lower()
    body = (file.patch or "").lower()
    score = sum(3 for w in words if w in path) + sum(1 for w in words if w in body)
    if wants_tests and re.search(r"(^|/)(tests?|__tests__|spec)/|[._-](test|spec)\.", path):
        score += 5
    return score


_FRONTEND = re.compile(r"(^|/)(frontend|web|client|ui)/|\.(tsx|jsx|vue|svelte|css|scss|html)$", re.IGNORECASE)
_BACKEND = re.compile(r"(^|/)(backend|server|api)/|\.(py|go|java|rb|rs|sql)$", re.IGNORECASE)


def _domain_match(path: str, domain: str | None) -> int:
    """0＝是這個任務領域的檔案（排前面）、1＝不是。
    驗收條件通常是中文，抽不出多少關鍵字可以比對；任務的領域（前端、後端…）才是更可靠的線索：
    前端任務先讀前端檔案，後端任務先讀後端檔案，額度不夠時才不會被另一邊用完"""
    pattern = _FRONTEND if domain in ("FE", "DS") else _BACKEND if domain in ("BE", "AI", "QA") else None
    return 0 if pattern is None or pattern.search(path) else 1


def build_code_context(
    files: list[ChangedFile],
    criteria: list[str],
    *,
    domain: str | None = None,
    max_total: int = MAX_TOTAL_CHARS,
    max_file: int = MAX_FILE_CHARS,
) -> CodeContext:
    ctx = CodeContext(text="")
    words = _keywords(criteria)
    wants_tests = any(_TEST_HINT.search(ac) for ac in criteria)
    blocks: list[str] = []
    budget = max_total

    order = sorted(
        files,
        key=lambda f: (_tier(f.path, wants_tests), _domain_match(f.path, domain), -_relevance(f, words, wants_tests)),
    )
    for file in order:
        reason = skip_reason(file.path, file.patch)
        if reason:
            ctx.skipped.append(f"{file.path}（{reason}）")
            continue
        if budget < MIN_REMAINING:
            ctx.skipped.append(f"{file.path}（超過總量上限）")
            ctx.truncated = True
            continue
        text, visible = annotate(file.patch or "")
        secrets = find_secrets([file.patch or ""])
        text = mask(text, secrets)
        limit = min(max_file, budget)
        if len(text) > limit:
            text = text[:limit].rsplit("\n", 1)[0] + "\n…（這個檔案的變更太長，後面省略）"
            ctx.truncated = True
        label = "（已刪除）" if file.status == "removed" else ""
        blocks.append(f"### {file.path}{label}\n{text}")
        ctx.lines[file.path] = visible
        ctx.read.append(file.path)
        budget -= len(text)

    ctx.text = "\n\n".join(blocks) if blocks else "（沒有可讀的程式碼變更）"
    # 有檔案因為超過上限沒有提供時要讓 AI 知道：它看到的只是一部分，找不到證據是「無法確認」，不是「不符」
    omitted = [s.split("（", 1)[0] for s in ctx.skipped if s.endswith("（超過總量上限）")]
    if omitted:
        names = "、".join(omitted[:10]) + ("…" if len(omitted) > 10 else "")
        ctx.text += (
            "\n\n（提示：這個 PR 的變更很大，以上只是其中一部分。"
            f"另有 {len(omitted)} 個檔案因為超過上限沒有提供：{names}。"
            "找不到證據時請給 unclear，不要因為沒看到就判 mismatch。）"
        )
    return ctx


_REF = re.compile(r"^(?P<path>.+?):(?P<line>\d+)$")


def valid_ref(ctx: CodeContext, ref: str | None) -> str | None:
    """AI 引用的「檔案:行號」要真的出現在送給它的內容裡；不是就回 None（不採信）"""
    if not ref:
        return None
    m = _REF.match(ref.strip())
    if not m:
        return None
    path, line = m.group("path"), int(m.group("line"))
    return f"{path}:{line}" if line in ctx.lines.get(path, set()) else None
