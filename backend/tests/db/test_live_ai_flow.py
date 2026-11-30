"""真實 Anthropic API 的完整流程測試：每一個會呼叫模型的地方都真的呼叫一次，並保存輸入輸出供評估品質。

預設略過（會花費 API 費用）。執行方式（需要 backend/.env 的 ANTHROPIC_API_KEY 與本機測試資料庫）：

    cd backend && RUN_LIVE_AI=1 uv run pytest tests/db/test_live_ai_flow.py -s

涵蓋的 11 個 AI 呼叫：sprints.analyze、planning.decompose、planning.rebalance、planning.deferSuggested、
planning.generateDraft、planning.generateTasks、planning.askStoryAssistant、tasks.suggestAssignee、
execution.suggest、studio.ask、acceptance.check；以及這些結果之後的流程（核准派工、接受、啟動、送審、審查）。

不評斷內容好壞（品質由人看 report.md／quality.md 判斷），只驗證：沒有 5xx、沒有 AI_* 錯誤、流程走得通。
輸出放在 backend/logs/live-ai-flow/<時間>/（已被 .gitignore 排除）：
- flow.json   每一步的狀態碼、耗時與回應
- ai-calls.jsonl  每次模型呼叫的完整提示詞、原始回覆、token（稽核紀錄）
- quality.md  給人閱讀的主要輸出
- report.md   摘要（每步狀態、耗時、token 與估計費用）
"""

# ruff: noqa: E501  輸出的格式字串很長，換行會讓報表更難讀

import json
import os
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai.llm import get_llm
from app.core.config import get_settings
from app.main import app
from app.repo.seed import SAMPLE_MINUTES
from tests.auth_helpers import use_fake_supabase
from tests.db.test_journey import DELIVERY, Team

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_AI") != "1", reason="會呼叫真實的 Anthropic API（需要費用）；設定 RUN_LIVE_AI=1 才執行"
)

client = TestClient(app, raise_server_exceptions=False)
GOAL = "完成 AI 拆解與指派推薦的基礎，並讓成員能在任務內與專案脈絡助理對話"
PRICE_PER_MILLION = {"claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0), "claude-haiku-5-5": (0.1, 0.5)}


class Run:
    """記錄每一步的呼叫"""

    def __init__(self, out: Path) -> None:
        self.out = out
        self.steps: list[dict[str, Any]] = []
        self.quality: list[str] = []

    def call(self, name: str, method: str, url: str, headers: dict, body: Any = None, *, ai: bool = False) -> Any:
        t0 = time.perf_counter()
        res = (
            client.request(method, url, headers=headers, json=body)
            if body is not None
            else client.request(method, url, headers=headers)
        )
        seconds = round(time.perf_counter() - t0, 1)
        try:
            data = res.json()
        except ValueError:
            data = res.text
        step = {"name": name, "ai": ai, "method": method, "url": url, "status": res.status_code, "seconds": seconds}
        if res.status_code >= 400:
            step["error"] = data
        else:
            step["response"] = data
        self.steps.append(step)
        mark = "OK " if res.status_code < 400 else "ERR"
        print(f"[{mark}] {name}: HTTP {res.status_code}（{seconds}s）", flush=True)
        self.save()
        return data if res.status_code < 400 else None

    def note(self, title: str, text: str) -> None:
        self.quality.append(f"## {title}\n\n{text}\n")

    def save(self) -> None:
        (self.out / "flow.json").write_text(json.dumps(self.steps, ensure_ascii=False, indent=2), encoding="utf-8")
        (self.out / "quality.md").write_text("# 主要輸出（供評估品質）\n\n" + "\n".join(self.quality), encoding="utf-8")


@pytest.fixture
def out_dir(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    path = Path(__file__).resolve().parents[2] / "logs" / "live-ai-flow" / datetime.now().strftime("%Y%m%d-%H%M%S")
    path.mkdir(parents=True, exist_ok=True)
    use_fake_supabase(monkeypatch)  # 登入用測試金鑰；模型呼叫仍然是真的
    monkeypatch.setenv("AI_LOG_PATH", str(path / "ai-calls.jsonl"))
    get_settings.cache_clear()
    get_llm.cache_clear()
    assert get_settings().anthropic_api_key, "backend/.env 沒有 ANTHROPIC_API_KEY"
    yield path
    get_settings.cache_clear()
    get_llm.cache_clear()


def bullets(items: list[str]) -> str:
    return "\n".join(f"- {i}" for i in items) or "（無）"


def short(text: str, n: int = 300) -> str:
    return text if len(text) <= n else text[:n] + "…"


def summarize(run: Run, out: Path) -> None:
    calls: list[dict] = []
    log = out / "ai-calls.jsonl"
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            for c in rec.get("llm_calls", []):
                calls.append({**c, "path": rec["request"]["path"]})
    inp = sum(c.get("prompt_tokens") or 0 for c in calls)
    outp = sum(c.get("completion_tokens") or 0 for c in calls)
    model = calls[0]["model"] if calls else get_settings().anthropic_model
    price = PRICE_PER_MILLION.get(model)
    cost = f"約 ${(inp * price[0] + outp * price[1]) / 1_000_000:.2f} 美元" if price else "（沒有這個模型的單價）"
    lines = [
        "# 真實 API 完整流程測試",
        "",
        f"- 模型：{model}；effort：{get_settings().anthropic_effort}",
        f"- 模型呼叫 {len(calls)} 次；token 輸入 {inp:,} / 輸出 {outp:,}；估計費用 {cost}",
        "",
        "| 步驟 | AI | HTTP | 耗時 |",
        "|---|---|---|---|",
    ]
    for s in run.steps:
        lines.append(f"| {s['name']} | {'✓' if s['ai'] else ''} | {s['status']} | {s['seconds']}s |")
    lines += ["", "## 每次模型呼叫", "", "| 端點 | 輸出格式 | 結束原因 | token 進/出 | 耗時 |", "|---|---|---|---|---|"]
    for c in calls:
        lines.append(
            f"| {c['path']} | {c.get('schema') or '純文字'} | {c.get('finish_reason')} | "
            f"{c.get('prompt_tokens')}/{c.get('completion_tokens')} | {c.get('duration_ms')}ms |"
        )
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[:6]), flush=True)


def names(team: Team) -> dict[str, str]:
    return {m["id"]: m["name"] for m in client.get("/api/members", headers=team.lead).json()}


def test_every_ai_call_with_the_real_api(db: Session, out_dir: Path) -> None:
    run = Run(out_dir)
    try:
        flow_decompose(run)
        flow_story_review(run)
    finally:
        run.save()
        summarize(run, out_dir)
    errors = [
        s
        for s in run.steps
        if s["status"] >= 500
        or (isinstance(s.get("error"), dict) and str(s["error"].get("code", "")).startswith("AI_"))
    ]
    assert not errors, [(s["name"], s["status"], s.get("error")) for s in errors]


def flow_decompose(run: Run) -> None:
    """流程 A：分析 → 拆解 → 重新平衡 → 延後 → 核准派工 → 協商 → 接受 → 啟動 → 執行計畫 → 對話 → 送審 → 驗收"""
    team = Team()
    who = {team.lead_id: team.lead, team.hubot_id: team.bot}
    run.call(
        "設定成員的專長與容量",
        "PATCH",
        f"/api/members/{team.lead_id}",
        team.lead,
        {
            "domain": "FE",
            "tags": ["React", "TypeScript", "Tailwind", "Figma"],
            "capacity": 12,
            "title": "Frontend Lead",
        },
    )
    run.call(
        "設定成員的專長與容量（2）",
        "PATCH",
        f"/api/members/{team.hubot_id}",
        team.lead,
        {
            "domain": "BE",
            "tags": ["Python", "FastAPI", "PostgreSQL", "Docker"],
            "capacity": 12,
            "title": "Backend Engineer",
        },
    )
    sprint = team.sprint("Sprint 1", "2026-12-01", "2026-12-14", minutes=SAMPLE_MINUTES)
    client.patch("/api/sprints/1", headers=team.lead, json={"goal": GOAL})

    # 1. 分析會議紀錄
    run.call(
        "sprints.analyze 分析會議紀錄",
        "POST",
        "/api/sprints/1/analyze",
        team.lead,
        {"minutes": SAMPLE_MINUTES},
        ai=True,
    )
    questions = (
        next(s for s in client.get("/api/sprints", headers=team.lead).json() if s["id"] == sprint["id"])["questions"]
        or []
    )
    run.note(
        "待釐清問題（sprints.analyze）",
        "\n\n".join(f"{q['id']}：{q['question']}\n選項：{q['options']}" for q in questions),
    )
    for q in questions:
        run.call(
            f"回答 {q['id']}",
            "PUT",
            f"/api/sprints/1/questions/{q['id']}",
            team.lead,
            {"answer": (q["options"] or ["依團隊討論決定"])[0]},
        )

    # 2. 拆解、重新平衡、延後建議
    run.call("planning.decompose 拆解成任務", "POST", "/api/sprints/1/decompose", team.lead, ai=True)
    label = names(team)
    tasks = client.get("/api/tasks", headers=team.lead).json()
    run.note(
        "AI 拆解出的任務（planning.decompose）",
        "\n\n".join(
            f"**{t['id']} {t['title']}**（{t['domain']}，{t['storyPoints']} 點，負責人 {label.get(t['assigneeId'], t['assigneeId'])}）\n"
            f"- Story：{t['epic']}\n- 指派理由：{t['suggestReason']}\n- 說明：{short(t['description'])}\n"
            f"- 驗收條件：\n{bullets(t['acceptanceCriteria'])}\n- 審查：{t['policy']['mode']}；相依：{[d['id'] for d in t['dependsOn']]}"
            for t in tasks
        ),
    )
    run.call("planning.rebalance 重新平衡", "POST", "/api/sprints/1/rebalance", team.lead, ai=True)
    # 容量不夠時才會呼叫模型建議延後哪些任務：先把容量縮小
    run.call(
        "縮小 Sprint 容量（逼出延後建議）",
        "PATCH",
        "/api/sprints/1",
        team.lead,
        {"capacity": {team.lead_id: 10, team.hubot_id: 10}},
    )
    deferred = run.call(
        "planning.deferSuggested 延後建議", "POST", "/api/sprints/1/defer-suggested", team.lead, ai=True
    )
    if deferred:
        postponed = [t for t in client.get("/api/tasks", headers=team.lead).json() if t["state"] == "DEFERRED"]
        listing = "\n".join(f"- {t['id']} {t['title']}（{t['storyPoints']} 點）" for t in postponed)
        run.note("建議延後的任務（planning.deferSuggested）", listing or "（沒有）")

    # 3. 核准派工（失敗時放寬容量再試一次）
    approved = run.call("核准派工", "POST", "/api/tasks/drafts/approve", team.lead)
    if approved is None:
        run.call(
            "放寬 Sprint 容量",
            "PATCH",
            "/api/sprints/1",
            team.lead,
            {"capacity": {team.lead_id: 60, team.hubot_id: 60}},
        )
        approved = run.call("核准派工（放寬容量後）", "POST", "/api/tasks/drafts/approve", team.lead)
    if approved is None:
        return
    tasks = [t for t in client.get("/api/tasks", headers=team.lead).json() if t["state"] == "PENDING_MEMBER"]

    # 4. 協商退回 → AI 重新建議負責人 → 重新發送
    mine = next((t for t in tasks if t["assigneeId"] == team.hubot_id), None)
    if mine:
        run.call(
            "成員協商退回",
            "POST",
            f"/api/tasks/{mine['id']}/negotiate",
            team.bot,
            {"reason": "這個任務比預估的大，我這個 Sprint 排不下", "suggestId": None},
        )
        suggestion = run.call(
            "tasks.suggestAssignee 重新建議負責人",
            "POST",
            f"/api/tasks/{mine['id']}/suggest-assignee",
            team.lead,
            ai=True,
        )
        if suggestion:
            run.note(
                "重新建議負責人（tasks.suggestAssignee）",
                f"{mine['id']}：{label.get(suggestion['task']['assigneeId'])}；理由：{suggestion['task']['suggestReason']}；剩餘容量足夠：{suggestion['fits']}",
            )
        resent = run.call("重新發送", "POST", f"/api/tasks/{mine['id']}/resend", team.lead)
        if resent is None:  # 例如 AI 建議的新負責人超過容量：Leader 的做法是把這張任務延後
            run.call("重新發送被擋下，改為延後這張任務", "POST", f"/api/tasks/{mine['id']}/defer", team.lead)

    # 5. 成員接受、啟動 Sprint
    for t in client.get("/api/tasks", headers=team.lead).json():
        if t["state"] == "PENDING_MEMBER":
            run.call(f"接受 {t['id']}", "POST", f"/api/tasks/{t['id']}/accept", who[t["assigneeId"]])
    started = run.call("啟動 Sprint", "POST", "/api/sprints/1/start", team.lead)
    if started is None:
        return

    # 6. 執行階段：執行計畫、Prompt Studio、送審、驗收
    todo = next(
        (
            t
            for t in client.get("/api/tasks", headers=team.lead).json()
            if t["state"] == "TODO" and t["assigneeId"] == team.hubot_id
        ),
        None,
    )
    if todo is None:
        return
    tid = todo["id"]
    plan = run.call(
        "execution.suggest 執行計畫建議", "POST", f"/api/tasks/{tid}/execution-plan/suggest", team.bot, ai=True
    )
    if plan:
        run.note(
            f"執行計畫建議（execution.suggest，任務 {tid}）",
            "Checklist：\n"
            + bullets([f"{c['text']}（驗收條件 #{c['acIndex']}，{c['dueAt']}）" for c in plan["checklist"]])
            + "\n\nCheckpoint：\n"
            + bullets([f"{c['title']}（{c['dueAt']}）" for c in plan["checkpoints"]])
            + "\n\n前置條件：\n"
            + bullets([c["text"] for c in plan["depChecks"]]),
        )
        run.call("確認執行計畫", "POST", f"/api/tasks/{tid}/execution-plan/confirm", team.bot)
    run.call("開始開發", "POST", f"/api/tasks/{tid}/start", team.bot)
    for question in ("這個任務的驗收條件我應該怎麼測？", "這個任務有哪些我該注意的限制？"):
        answer = run.call(
            f"studio.ask 專案脈絡助理：{question}",
            "POST",
            f"/api/tasks/{tid}/chat",
            team.bot,
            {"question": question},
            ai=True,
        )
        if answer:
            run.note(
                f"Prompt Studio 對話：{question}",
                f"{answer['text']}\n\n引用來源：{answer.get('sources')}\n加入 Prompt 的釐清：{answer.get('promptAddition')}",
            )
    run.call("送審", "POST", f"/api/tasks/{tid}/review", team.bot, DELIVERY)
    reviewing = next(t for t in client.get("/api/tasks", headers=team.lead).json() if t["id"] == tid)
    if reviewing["policy"]["mode"] == "pool":
        run.call("認領審查", "POST", f"/api/tasks/{tid}/review/claim", team.lead)
    check = run.call("acceptance.check AI 驗收檢查", "POST", f"/api/tasks/{tid}/acceptance/check", team.lead, ai=True)
    if check:
        run.note(
            f"AI 驗收檢查（acceptance.check，任務 {tid}）",
            f"摘要：{check['summary']}\n\n"
            + "\n".join(f"- [{i['ai']}] {i['ac']}\n  證據：{short(i['evidence'], 200)}" for i in check["items"])
            + f"\n\n交付物齊全：{check['deliverablesComplete']}；測試：{check['tests']}",
        )
        items = [{"reviewer": None, "note": "", "ai": i["ai"], "evidence": i["evidence"]} for i in check["items"]]
        run.call("審查通過（帶入 AI 判斷）", "POST", f"/api/tasks/{tid}/review/approve", team.lead, {"items": items})
        run.call("驗收紀錄", "GET", f"/api/tasks/{tid}/acceptance/records", team.lead)


def flow_story_review(run: Run) -> None:
    """流程 B：畫面上的 Story 審核流程：切 Story → 與助理對話 → 拆 Task → 送出規劃"""
    team = Team()
    run.call("設定成員（B）", "PATCH", f"/api/members/{team.hubot_id}", team.lead, {"domain": "BE", "capacity": 12})
    team.sprint("Sprint 1", "2026-12-01", "2026-12-14", minutes=SAMPLE_MINUTES)
    draft = run.call(
        "planning.generateDraft 切 Story",
        "POST",
        "/api/planning/drafts",
        team.lead,
        {"goal": GOAL, "minutes": SAMPLE_MINUTES},
        ai=True,
    )
    if not draft:
        return
    run.note(
        "Story 草稿（planning.generateDraft）",
        "\n\n".join(
            f"**{s['code']} {s['title']}**（{s['storyPoints']} 點）\n- {s['userStory']}\n- 範疇：{s['scope']}\n- 來源行：{[x['line'] for x in s['sources']]}\n"
            f"- 待釐清：{[c['text'] for c in s.get('clarify') or []]}"
            for s in draft["stories"]
        ),
    )
    reply = run.call(
        "planning.askStoryAssistant 與 Story 助理對話",
        "POST",
        "/api/planning/drafts/chat",
        team.lead,
        {
            "question": "第一個 Story 的範疇會不會太大？要不要拆小？",
            "storyTitle": draft["stories"][0]["title"],
            "stories": draft["stories"],
        },
        ai=True,
    )
    if reply:
        run.note("Story 助理的回覆（planning.askStoryAssistant）", str(reply))
    tasks = run.call(
        "planning.generateTasks 拆 Task",
        "POST",
        "/api/planning/drafts/tasks",
        team.lead,
        {"sprintId": 1, "stories": draft["stories"], "existingTaskCount": 0},
        ai=True,
    )
    if tasks:
        label = names(team)
        run.note(
            "Task 草稿（planning.generateTasks）",
            "\n\n".join(
                f"**{t['code']} {t['title']}**（{t['domain']}，{t['storyPoints']} 點，建議 {label.get(t['suggestedAssigneeId'], t['suggestedAssigneeId'])}：{t['assignReason']}）\n"
                f"- 驗收條件：\n{bullets(t['acceptanceCriteria'])}\n- 分支：{t['branchPrefix']}/{t['branchSlug']}；審查：{t['reviewer']}"
                for t in tasks
            ),
        )
        # 畫面上由 Leader 逐張確認負責人；這裡等同全部採用 AI 的建議
        confirmed = [{**t, "assigneeId": t["assigneeId"] or t["suggestedAssigneeId"]} for t in tasks]
        run.call(
            "planning.submitPlan 送出規劃",
            "POST",
            "/api/planning/drafts/submit",
            team.lead,
            {**draft, "tasks": confirmed},
        )
