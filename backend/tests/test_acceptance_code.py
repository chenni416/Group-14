"""AI 驗收檢查讀程式碼：引用要驗證、沒有證據的「符合」要降級、讀不到程式碼時行為和以前相同"""

import pytest

from app.ai import schemas as s
from app.repo.seed import build_seed
from app.schemas.task import PullRequest
from app.services import acceptance_ai
from app.services.code_context import ChangedFile, build_code_context

PATCH = """@@ -10,3 +10,5 @@
 import hmac
+sig = request.headers["X-Hub-Signature-256"]
+if not hmac.compare_digest(sig, expected):
+    raise ApiError(status=401)
 tail"""


class FakeLlm:
    def __init__(self, items: list[s.LlmAcItem]) -> None:
        self.items = items
        self.user = ""

    def generate_json(self, *, system: str, user: str, schema):
        self.user = user
        return s.LlmAcceptance(items=self.items, goal_match=[], summary="摘要")

    def generate_text(self, *, system: str, user: str) -> str:
        return ""


@pytest.fixture
def task():
    task = next(t for t in build_seed().tasks.values() if len(t.acceptance_criteria) >= 2)
    task.acceptance_criteria = task.acceptance_criteria[:2]
    task.pr = PullRequest(number=1, status="open", url="https://github.com/o/r/pull/1", tests="passed")
    return task


def _code():
    return build_code_context(
        [ChangedFile("backend/app/webhook.py", "modified", PATCH)], ["簽章失敗回傳 401", "有說明"]
    )


def item(i: int, verdict: str, ref: str | None, evidence: str = "理由") -> s.LlmAcItem:
    return s.LlmAcItem(ac_index=i, verdict=verdict, evidence=evidence, ref=ref)  # type: ignore[arg-type]


def test_valid_ref_is_kept_and_code_is_sent(task) -> None:
    llm = FakeLlm([item(0, "met", "backend/app/webhook.py:13"), item(1, "unclear", None)])
    result = acceptance_ai.check_delivery(task, llm, _code())
    assert result.items[0].ai == "met" and result.items[0].ref == "backend/app/webhook.py:13"
    assert result.code_files == ["backend/app/webhook.py"]
    assert "<code_changes>" in llm.user and "L13 +     raise ApiError(status=401)" in llm.user


def test_invented_ref_is_dropped_and_met_downgraded(task) -> None:
    llm = FakeLlm([item(0, "met", "backend/app/webhook.py:999"), item(1, "met", "other.py:1")])
    result = acceptance_ai.check_delivery(task, llm, _code())
    assert [i.ai for i in result.items] == ["unclear", "unclear"]
    assert all(i.ref is None for i in result.items)
    assert "找不到對應的程式碼位置" in result.items[0].evidence


def test_met_without_ref_is_downgraded_when_code_was_read(task) -> None:
    result = acceptance_ai.check_delivery(task, FakeLlm([item(0, "met", None), item(1, "mismatch", None)]), _code())
    assert result.items[0].ai == "unclear" and result.items[1].ai == "mismatch"


def test_without_code_behaves_as_before(task) -> None:
    llm = FakeLlm([item(0, "met", None), item(1, "unclear", None)])
    result = acceptance_ai.check_delivery(task, llm, None, "暫時讀不到 GitHub 上的程式碼")
    assert result.items[0].ai == "met"  # 沒有程式碼可驗證時，維持原本只看 PR 摘要的判斷
    assert "<code_changes>" not in llm.user
    assert result.code_files == [] and result.code_note == "暫時讀不到 GitHub 上的程式碼"


def test_nothing_readable_counts_as_no_code(task) -> None:
    unreadable = build_code_context([ChangedFile(".env", "modified", "@@ -1 +1 @@\n+A=1")], ["x"])
    result = acceptance_ai.check_delivery(task, FakeLlm([item(0, "met", None), item(1, "met", None)]), unreadable)
    assert [i.ai for i in result.items] == ["met", "met"]  # 沒有任何可讀的程式碼，不能要求證據
    assert result.code_skipped == [".env（敏感檔案，不送出）"]


def test_secret_in_diff_is_not_sent(task) -> None:
    patch = '@@ -0,0 +1,1 @@\n+TOKEN = "ghp_abcdefghijklmnop1234"'
    code = build_code_context([ChangedFile("app/config.py", "added", patch)], ["設定"])
    llm = FakeLlm([item(0, "unclear", None), item(1, "unclear", None)])
    acceptance_ai.check_delivery(task, llm, code)
    assert "ghp_abcdefghijklmnop1234" not in llm.user
