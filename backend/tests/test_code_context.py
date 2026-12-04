"""AI 驗收檢查讀程式碼：行號標註、略過規則、敏感檔案、預算、金鑰遮蔽、引用驗證（不連 GitHub、不呼叫模型）"""

from app.services.code_context import ChangedFile, annotate, build_code_context, skip_reason, valid_ref

PATCH = r"""@@ -10,3 +10,5 @@ def verify():
 import hmac
-old = 1
+sig = request.headers["X-Hub-Signature-256"]
+if not hmac.compare_digest(sig, expected):
+    raise ApiError(status=401)
 tail
\ No newline at end of file"""


def test_annotate_numbers_new_file_lines() -> None:
    text, visible = annotate(PATCH)
    assert "L10   import hmac" in text
    assert "     - old = 1" in text  # 刪除的行沒有行號
    assert 'L11 + sig = request.headers["X-Hub-Signature-256"]' in text
    assert "L13 +     raise ApiError(status=401)" in text
    assert "L14   tail" in text
    assert visible == {10, 11, 12, 13, 14}
    assert "No newline" not in text


def test_skip_rules() -> None:
    assert skip_reason(".env", "x") == "敏感檔案，不送出"
    assert skip_reason("backend/.env.example", "x") == "敏感檔案，不送出"
    assert skip_reason("keys/github-app.pem", "x") == "敏感檔案，不送出"
    assert skip_reason("app/webhook_secret.py", "x") == "敏感檔案，不送出"
    assert skip_reason("frontend/package-lock.json", "x") == "鎖定檔"
    assert skip_reason("static/app.min.js", "x") == "產生或壓縮的檔案"
    assert skip_reason("docs/logo.png", "x") == "圖片或二進位檔"
    assert skip_reason("data/big.bin", None) == "沒有可讀的變更內容（太大或二進位）"
    assert skip_reason("backend/app/webhook.py", PATCH) is None


def test_build_orders_by_relevance_and_reports_skipped() -> None:
    files = [
        ChangedFile("README.md", "modified", "@@ -1 +1 @@\n+文件"),
        ChangedFile("backend/app/webhook.py", "modified", PATCH),
        ChangedFile(".env", "modified", "@@ -1 +1 @@\n+X=1"),
        ChangedFile("frontend/package-lock.json", "modified", "@@ -1 +1 @@\n+x"),
    ]
    ctx = build_code_context(files, ["簽章驗證失敗回傳 401", "webhook 有處理"])
    assert ctx.read == ["backend/app/webhook.py", "README.md"]  # 與條件相關的排前面
    assert ".env（敏感檔案，不送出）" in ctx.skipped and "frontend/package-lock.json（鎖定檔）" in ctx.skipped
    assert "X=1" not in ctx.text  # 敏感檔案的內容完全不在送出的文字裡


def test_secrets_are_masked() -> None:
    patch = '@@ -0,0 +1,2 @@\n+GITHUB_WEBHOOK_SECRET=whsec_abcdef123456\n+key = "sk-ant-api03-ABCDEFGHIJKLMNOP"'
    ctx = build_code_context([ChangedFile("app/config.py", "added", patch)], ["設定"])
    assert "whsec_abcdef123456" not in ctx.text and "sk-ant-api03" not in ctx.text
    assert "<你的值>" in ctx.text


def test_budget_truncates_and_skips() -> None:
    big = "@@ -0,0 +1,300 @@\n" + "\n".join(f"+line {i} " + "x" * 40 for i in range(300))
    files = [ChangedFile(f"src/f{i}.py", "added", big) for i in range(4)]
    ctx = build_code_context(files, ["功能"], max_total=5000, max_file=3000)
    assert ctx.truncated and "後面省略" in ctx.text
    assert len(ctx.text) < 6500
    assert any("超過總量上限" in s for s in ctx.skipped)


def test_no_readable_files() -> None:
    ctx = build_code_context([ChangedFile("logo.png", "added", None)], ["x"])
    assert ctx.text == "（沒有可讀的程式碼變更）" and ctx.read == [] and ctx.lines == {}


def test_valid_ref_only_accepts_lines_that_were_sent() -> None:
    ctx = build_code_context([ChangedFile("backend/app/webhook.py", "modified", PATCH)], ["401"])
    assert valid_ref(ctx, "backend/app/webhook.py:13") == "backend/app/webhook.py:13"
    assert valid_ref(ctx, "backend/app/webhook.py:99") is None  # 行號不在送出的內容裡
    assert valid_ref(ctx, "backend/app/other.py:13") is None  # 檔案不存在
    assert valid_ref(ctx, "webhook.py 第 13 行") is None  # 格式不對
    assert valid_ref(ctx, None) is None


def test_model_is_told_when_files_were_left_out() -> None:
    """變更太大有檔案沒提供時，AI 要知道它看到的只是一部分（找不到證據是「無法確認」，不是「不符」）"""
    big = "@@ -0,0 +1,300 @@\n" + "\n".join(f"+line {i} " + "x" * 40 for i in range(300))
    files = [ChangedFile(f"src/f{i}.py", "added", big) for i in range(4)]
    ctx = build_code_context(files, ["功能"], max_total=5000, max_file=3000)
    omitted = [s for s in ctx.skipped if "超過總量上限" in s]
    assert omitted and f"另有 {len(omitted)} 個檔案" in ctx.text and "不要因為沒看到就判 mismatch" in ctx.text
    # 沒有被省略的檔案時，不會出現這段提示；敏感檔案與鎖定檔不算「被省略」
    small = build_code_context([ChangedFile(".env", "modified", "@@ -1 +1 @@\n+A=1")], ["x"])
    assert "提示：這個 PR 的變更很大" not in small.text


def test_source_code_is_read_before_docs_and_tests_and_artifacts_are_skipped() -> None:
    """大的 PR 額度不夠時，先讀原始碼；文件排最後；測試結果與紀錄檔不送"""
    body = "@@ -0,0 +1,2 @@\n+x = 1\n+y = 2"
    files = [
        ChangedFile("docs/architecture.md", "modified", body),
        ChangedFile("backend/tests/prompt_eval/results/run-1/summary.md", "added", body),
        ChangedFile("backend/logs/ai-calls.jsonl", "added", body),
        ChangedFile("backend/tests/test_login.py", "added", body),
        ChangedFile("backend/app/services/login.py", "added", body),
    ]
    ctx = build_code_context(files, ["可以登入"])
    assert ctx.read == ["backend/app/services/login.py", "backend/tests/test_login.py", "docs/architecture.md"]
    assert "backend/tests/prompt_eval/results/run-1/summary.md（輸出結果或紀錄檔）" in ctx.skipped
    assert "backend/logs/ai-calls.jsonl（輸出結果或紀錄檔）" in ctx.skipped
    # 條件提到測試時，測試和原始碼一樣優先，不會被排到文件後面
    with_tests = build_code_context(files, ["有單元測試涵蓋登入"])
    assert with_tests.read.index("backend/tests/test_login.py") < with_tests.read.index("docs/architecture.md")


def test_files_of_the_tasks_own_domain_are_read_first() -> None:
    """驗收條件是中文、抽不出關鍵字時，用任務的領域決定先讀哪一邊：前端任務先讀前端，後端任務先讀後端"""
    body = "@@ -0,0 +1,1 @@\n+x = 1"
    files = [
        ChangedFile("backend/app/api/routes/studio.py", "added", body),
        ChangedFile("frontend/src/features/task-studio/Panel.tsx", "added", body),
        ChangedFile("backend/app/services/chat.py", "added", body),
        ChangedFile("frontend/src/hooks/useStudio.ts", "added", body),
    ]
    criteria = ["AI 請求進行中顯示載入狀態，失敗時顯示錯誤訊息並可重試"]  # 沒有英文關鍵字可以比對
    fe = build_code_context(files, criteria, domain="FE")
    assert [p.split("/")[0] for p in fe.read] == ["frontend", "frontend", "backend", "backend"]
    be = build_code_context(files, criteria, domain="BE")
    assert [p.split("/")[0] for p in be.read] == ["backend", "backend", "frontend", "frontend"]
    assert build_code_context(files, criteria, domain=None).read == [  # 沒有領域資訊時維持原本的順序
        "backend/app/api/routes/studio.py",
        "frontend/src/features/task-studio/Panel.tsx",
        "backend/app/services/chat.py",
        "frontend/src/hooks/useStudio.ts",
    ]
