"""G5：AI 驗收檢查。

AI 只整理證據與疑點；事實性欄位（測試結果、變更檔案、缺少的交付項目）直接取自 PR 與交付資料，不採信模型。
有讀到程式碼時，AI 要為每條「符合」引用程式碼的「檔案:行號」；程式會驗證那個位置真的出現在送給 AI 的內容裡，
沒有證據的「符合」降為「無法確認」，避免 AI 編造證據。
"""

from app.ai import audit
from app.ai.llm import LlmClient
from app.ai.prompts import load_prompt
from app.ai.schemas import LlmAcceptance
from app.core.errors import ApiError
from app.schemas.acceptance import AcceptanceCheck, AcceptanceItem, GoalMatch
from app.schemas.task import Task
from app.services._render import block, task_text
from app.services.code_context import CodeContext, valid_ref

_TEST_TEXT = {"passed": "測試通過", "failed": "測試失敗", "none": "沒有測試結果"}


def _lines(text: str) -> list[str]:
    cleaned = (line.strip().lstrip("-•").strip() for line in text.splitlines())
    return [line for line in cleaned if line]


def check_delivery(task: Task, llm: LlmClient, code: CodeContext | None = None, code_note: str = "") -> AcceptanceCheck:
    delivery = task.delivery
    if delivery is None and task.pr is None:
        raise ApiError("還沒有 PR 或交付內容，無法檢查", status=409, code="NO_DELIVERY")
    if not task.acceptance_criteria:
        raise ApiError("這個任務沒有驗收條件，無法檢查", status=409, code="NO_ACCEPTANCE_CRITERIA")

    pr = task.pr
    tests = (pr.tests if pr else None) or "none"
    changed = (pr.changed_files if pr else None) or []
    if delivery is None:  # 開發中、還沒送審：只有 PR 可以看
        delivery_text = "（成員還沒有送審，這是開發中的檢查，只能依 PR 判斷）"
    else:
        provided = "\n".join(f"- [{'已提供' if d.provided else '未提供'}] {d.text}" for d in delivery.deliverables)
        delivery_text = (
            f"PR：{delivery.pr_url}\n交付項目：\n{provided}\n測試說明：{delivery.test_note or '（未填）'}\n"
            f"未完成事項：{delivery.unfinished or '（無）'}\n想確認的問題：{delivery.questions or '（無）'}"
        )
    pr_text = (
        f"測試結果：{_TEST_TEXT[tests]}\n變更檔案：{', '.join(changed) or '（無資料）'}\n"
        f"PR 摘要：{(pr.summary if pr else None) or '（無）'}"
    )
    has_code = code is not None and bool(code.read)
    user = block("task_spec", task_text(task)) + "\n\n" + block("delivery", delivery_text)
    user += "\n\n" + block("pull_request", pr_text)
    if code is not None:
        user += "\n\n" + block("code_changes", code.text)
    result = llm.generate_json(system=load_prompt("acceptance_check"), user=user, schema=LlmAcceptance)

    # 每條驗收條件都要有結果；模型漏掉的標為 unclear，不能預設為通過
    by_index = {i.ac_index: i for i in result.items if 0 <= i.ac_index < len(task.acceptance_criteria)}
    bad_index = [i.ac_index for i in result.items if not 0 <= i.ac_index < len(task.acceptance_criteria)]
    if bad_index:
        audit.note("drop_unknown_ac_index", f"捨棄驗收條件編號不存在的判斷：{bad_index}", dropped=bad_index)
    no_verdict = [i for i in range(len(task.acceptance_criteria)) if i not in by_index]
    if no_verdict:
        audit.note(
            "default_unclear", f"模型漏掉第 {no_verdict} 條驗收條件，標為 unclear（不預設為通過）", indexes=no_verdict
        )
    items = []
    for i, ac in enumerate(task.acceptance_criteria):
        given = by_index.get(i)
        verdict = given.verdict if given else "unclear"
        evidence = given.evidence if given else "AI 沒有針對這條提供判斷，請 Reviewer 自行確認。"
        ref = valid_ref(code, given.ref) if code is not None and has_code and given else None
        if has_code and given and given.ref and ref is None:
            audit.note(
                "drop_invalid_ref", f"第 {i + 1} 條引用的位置不在送出的程式碼裡，不採信：{given.ref}", ref=given.ref
            )
        if has_code and verdict == "met" and ref is None:
            audit.note(
                "downgrade_met_no_ref",
                f"「{ac}」：有讀到程式碼但沒有可驗證的程式碼證據，met 降為 unclear",
                criterion=ac,
            )
            verdict = "unclear"
            evidence = f"{evidence}（找不到對應的程式碼位置，請自行確認）"
        items.append(AcceptanceItem(ac=ac, ai=verdict, evidence=evidence, ref=ref, reviewer=None, note=""))
    # 沒有通過的測試結果時，與測試有關的條件不能判為 met
    if tests != "passed":
        for item in items:
            if item.ai == "met" and "測試" in item.ac:
                audit.note(
                    "downgrade_met",
                    f"「{item.ac}」：PR 沒有通過的測試結果（{tests}），met 降為 unclear",
                    criterion=item.ac,
                )
                item.ai = "unclear"
    missing = [d.text for d in delivery.deliverables if not d.provided] if delivery else []
    return AcceptanceCheck(
        task_id=task.id,
        items=items,
        deliverables_complete=not missing,
        missing_deliverables=missing,
        goal_match=[GoalMatch(label=g.label, verdict=g.verdict, detail=g.detail) for g in result.goal_match],
        tests=tests,
        test_summary=_TEST_TEXT[tests] + (f"：{delivery.test_note}" if delivery and delivery.test_note else ""),
        unfinished=_lines(delivery.unfinished) if delivery else [],
        questions=_lines(delivery.questions) if delivery else [],
        changed_files=changed,
        code_files=list(code.read) if code else [],
        code_skipped=list(code.skipped) if code else [],
        code_note=code_note,
        summary=result.summary,
    )
