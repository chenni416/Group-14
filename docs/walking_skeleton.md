> **CP2 繳交版本**：本檔為 CP2 繳交到 E3 的 walking skeleton 工作單，2026-12-16 依 CP2 回饋放進 repo，內容未修改（只移除 HackMD 的標題設定）。

# Walking Skeleton: Team Worksheet
## One session, all four of you together | about 75 minutes | one worksheet per team

**What this is.** A single working session where your team gets the thinnest possible version of your tool running from input to output, together. It does not need to be good. It needs to **run**, and all four of you need to have had your hands on it.

**What this is not.** It is not a list of things to finish. If you only complete Parts 1 to 4, that is a good session. Your teamwork during these 75 minutes matters more than how much code you end up with.

**When.** First of the two team sessions, before merge day and before you submit CP2: by **[DATE]**. Pick a time when all four of you can be together, in the same room or on one call where you can share a screen.

**Already have something running?** Good. Part 2 has a route for you: you trace the path together, then build the next thin slice.

**What you hand in (for CP2).**
1. This worksheet, filled in and saved in your repo as `docs/walking_skeleton.md`
2. A link to the **merged pull request** from this session

*Companion pages: `team_sessions_guide.md` (what both team sessions are for) and `merge_day_worksheet.md` (the next session).*

**Before you start (5 minutes, everyone).** Each of you will build a piece, so make sure **everyone can clone the repo and run the project on their own machine**. You will also need **one shared screen** for connecting the pieces (Part 3b) and for the review (Part 4). API keys stay in environment variables. Never paste a key into the worksheet, the PR or a chat.

---

## How to use this worksheet

- **One person types** into this file while everyone talks. Swap the typist at each Part.
- Answers can be short. A sentence is fine.
- ★ marks the parts to protect if time runs short. Parts without a ★ can be shortened or skipped. Write "skipped, no time" and move on; that is a fine answer.
- If something blocks you, **do not hide it**. Write it in Part 5. A blocker found now is the point of this session.

---

## Part 1 ★ | Say what the tool does in one sentence (10 min)

Take turns: each person writes their own sentence **alone for 2 minutes**, then read all four aloud and agree on one.

> Our tool helps **[who]** to **[do what]** by **[how, in plain words]**.

| | Sentence |
|---|---|
| Person A | 我們的系統幫助學生在期末專案合作上能夠在週間會議上持續追蹤進度，透過AI任務拆解、分派任務、任務拆分成可具體執行的子任務幫助學生能夠順利完成每個sprint，並且透過任務相依性的分析確保組員在各自執行自己的任務時不會發生A組員要等B組員的無效等待問題。 |
| Person B | 透過 AI 輔助敏捷開發團隊進行目標對齊、任務規劃、依賴分析、執行追蹤、即時協作與成果驗收，建立跨 Sprint 的資訊延續與持續改善機制，提升團隊的協作效率與交付品質。|
| Person C | Taskline 是一個由 AI 驅動的敏捷開發協作平台：從每個 sprint 的會議紀錄自動拆解 Story 與任務、建議指派，並為每個任務產生可直接交給 AI 執行的 prompt，讓團隊能快速追蹤成員當前的完整進度。 |
| Person D | 我們的工具幫助專案團隊的 Leader 和成員，把會議討論變成分工清楚、可以追蹤的任務，方法是讓 AI 讀會議紀錄、切出 Story 和 Task 並依技能與負載建議負責人，再由 Leader 確認、成員接受或協商。
| **Agreed sentence** | Taskline 是一個由 AI 驅動的敏捷開發協作平台：從每個 sprint 的會議紀錄自動拆解 Story 與任務、建議指派，並為每個任務產生可直接交給 AI 執行的 prompt，讓團隊能快速追蹤成員當前的完整進度。 |

 **Did all four sentences match?**  
- [X] Yes
- [ ] Mostly
- [ ] No

If they did not match, that is a useful finding. Write down the difference you had to settle:

> 四句話的核心一致（會議紀錄 → AI 拆解 Story／Task → 指派 → 追蹤進度），差別在強調的重點：A 強調學生期末專案情境與任務相依性（避免成員互相等待），B 強調跨 Sprint 的資訊延續與持續改善，D 強調 Leader 確認、成員接受或協商的人工把關。最後採用 C 的句子，因為它同時涵蓋「拆任務」「指派」「產生可交給 AI 執行的 prompt」「追蹤進度」四個主要功能；相依性分析與 Leader／成員確認流程保留為系統的一部分，不另外寫進一句話裡。

---

## Part 2 ★ | Draw the path and split the work (10 min)

**1. Draw the path (3 min).** On a whiteboard, paper or shared screen, draw the shortest path from **what the user gives the tool** to **what the tool gives back**. Three to five boxes is plenty.

[學生成立專案，選擇Leader] -> [貼入專案目標等相關資訊] -> [Leader 貼會議紀錄] -> [後端組 prompt] -> [AI 產生 Story／Task] -> [存進資料庫] -> [Leader 核准、成員接受]

**2. Check where you are.** *Can we do our main task from start to finish today, on one machine, without faking anything?*

- [ ] **No (Route 1).** Decide the smallest piece of this path that would count as "it runs" (one example going through). Cut everything else. Today you build that.

- [x] **Yes (Route 2).** Your skeleton already walks. First **trace it (about 5 min):** for each box, someone **who did not write it** opens the code and explains it in a minute. Mark any box only its author could explain, and anything still hard-coded or faked. Then choose **the next thin slice** to build today, the first of these that applies:
1. something on the path that is still **faked or hard-coded** 
2. **the second person:** CP2 needs a prototype "two people can use together"; if only one user can use it, connect the second
3. **one failure state** for the AI call (a time-out or a broken reply), with a test that uses a fake model (Week 11)

**Our goal for today** (one example, going in as ____, coming out as ____; or, Route 2: the slice we chose): Route 2: something on the path that is still faked or hard-coded.

> Route 2：路徑上「存進資料庫」這一格仍是假的。專案、成員、邀請、知識庫文件已存進 Supabase，但 Sprint、延續事項、任務、規劃、執行計畫、Prompt 對話、任務通知仍存在後端記憶體（`MemoryStore`，全域一份）：重啟後端就消失、所有專案共用同一份、多人同時使用會互相蓋掉。今天的切片：讓一份會議紀錄從 Leader 貼上 → AI 產生 Story／Task → **真正寫進資料庫（依專案隔離）** → Leader 核准、成員接受，並在瀏覽器走完 Sprint 1 → Sprint 2。

**3. Split the building (with the hand-offs agreed).** Give each person, or each pair, **one building task**: usually one box, or one connection between boxes. Before anyone starts, agree **what each piece receives and returns** (for example "the model step receives the ticket text and returns `{category, summary}`"). This is what lets the pieces connect in Part 3.

| Person or pair | Building task       | Receives   | Returns  | Branch name |
| -------------- | ------------------- | ---------- | -------- |:----------- |
| 沛鑫           | 前端貼會議紀錄      |   會議記錄         | 分析結果 |  ui/integration           | 
| 家寧 & 甄倪    | 後端組 prompt       | 專案知識庫 | 將指令與對應資料傳送給模型並回傳規定格式的資料         |  feat/ai-prompts-v0.2           |
| 家寧 & 甄倪    | AI 產生 Story／Task | 會議記錄   | 切分平均的story切片,以及更小片段的task| feat/ai-prompts-v0.2            |
| 沛鑫           | 綁定 repo           | GitHub repo 連結 |    完成綁定      |   feat/github-repo-connect          | 
| 念慈           | 存進資料庫          |      專案建立資料、使用者能力標籤、角色、capacity      |  專案、成員資訊        |  feat/project-onboarding           |
| 沛鑫 & 念慈    | 邀請成員            | GitHub account     |  該帳號是否存在，顯示其大頭貼        |      feat/github-invitations, feat/join-codes       |

![截圖 2026-11-26 晚上11.06.33](https://hackmd.io/_uploads/HylBWiTHyQl.png)


**Route 2 only: boxes only their author could explain** (these become a pairing or review task after today):

> - 「存進資料庫」：資料表與 migration 都在，但 Sprint 與任務從來沒寫進去過；`app/services` 中資料庫版與記憶體版並存，這段目前主要只有實作的人能完整說明。
> - 「後端組 prompt」：`app/ai/prompts/*.md` 的提示詞內容與 `_safety.md` 的安全規則，目前主要由家寧 & 甄倪維護，其他人只能說明大概。
> - 「綁定 repo」：GitHub App 安裝與 installation 流程（`services/github_link.py`）主要只有沛鑫能說明。

**Things we are leaving out on purpose today:**

> - 仍回 `501` 的 30 個端點：回顧（retros）、議題（issues）、留言（comments）、提案（proposals）、執行計畫的儲存／確認／勾選、`acceptance.records`、`sprints.burndown`、`auth.switchUser`
> - Dashboard 的動態（仍是假資料）、送審時建立 PR 資料（`Task.pr` 目前只讀）
> - 部署成公開網址（issue #21），今天只在本機與共用 Supabase 上跑

---

## Part 3 ★ | Build your piece, then connect them together (30 min)

**3a. Build (20 min, separately).** Each person or pair builds their task on their own branch, using the hand-offs from Part 2. AI tools are fine, but **you must be able to explain what you keep**. Stuck for about five minutes? **Fake it at your edge:** return a hard-coded answer in the agreed format so the others are not blocked, and write down what you faked.

**3b. Connect (10 min, together, one shared screen).** Bring the pieces into one branch (`skeleton`), **one piece at a time, in path order**. For each piece:
1. **Someone who did not write it** reads it and says in one or two sentences what it does. The author corrects them if needed
2. Merge it into `skeleton` and **run the example through**
3. If the connection fails, fix it together: usually the hand-off format did not match

| Piece | Built by | Explained by | Connected? (yes / with a fix / not yet) | What we had to fix at the connection |
|---|---|---|---|---|
| 前端貼會議紀錄（`ui/integration`） | 沛鑫 | 念慈 | yes | 前端預設專案 id 是示範用的 `'taskline'`，後端遇到無效的 `X-Project-Id` 會悄悄改用別的專案；改成明確回 400／403，前端收到後自動切回有效專案（#36） |
| 後端組 prompt＋AI 產生 Story／Task（`feat/ai-prompts-v0.2`） | 家寧 & 甄倪 | 沛鑫 | yes | AI 回傳格式不一定符合規定，後端統一驗證與修正回傳結果，並把每次呼叫記錄到 `logs/ai-calls.jsonl` 方便除錯；另加上惡意會議紀錄的提示詞測試（#33） |
| 存進資料庫（`feat/project-onboarding` → `feat/phase1-sprint-db`、`feat/phase2-lifecycle`） | 念慈、甄倪 | 家寧 | with a fix | Sprint、任務、規劃、通知原本存在記憶體，改存資料庫並依專案隔離（#38、#39）；兩個 PR 疊在其他分支上，只合進了父分支，另開 #41 整併進 `main`；連線改用 Supabase Transaction pooler（6543），避免共用的 15 條連線被佔滿（#31） |
| 綁定 repo＋邀請成員（`feat/github-repo-connect`、`feat/github-invitations`、`feat/join-codes`） | 沛鑫 & 念慈 | 甄倪 | yes | 建立新專案後會跳回舊專案、邀請對話框版面問題（#30）；加入碼與邀請通知接上資料表（#29） |

**Where did it first run end to end?** (a time, or "not yet")

> 2026-11-26 約 12:00，在本機瀏覽器從 Leader 貼會議紀錄走完 Sprint 1 → Sprint 2（commit `53f49d6`，順手修正看板載入、專案的目前 Sprint、列表端點的問題）；16:01 整併 PR #41 合進 `main`。

**What did we fake or stub?** (it is fine to fake things; write them down so you do not forget)

> - 30 個端點仍回 `501`（回顧、議題、留言、提案、執行計畫儲存等），前端在這些地方仍用 mock 資料
> - 審查通過會顯示「驗收紀錄已保存」，但 `acceptance.records` 仍是 501，實際上沒有存
> - Dashboard 顯示假動態（例如「未知成員發了 PR #34」）；送審連結旁有「mock」標籤，送審時不會建立 PR 資料
> - 示範成員（`X-Demo-User`）仍走記憶體；`SEED_PLANNING_SPRINT` 預設會建好假的 Sprint 3
> - 尚未在共用 Supabase＋真正的 GitHub 登入上走完整流程，只在本機隔離環境走過

---

## Part 4 ★ | Open the pull request together (15 min)

1. Open **one pull request** from your `skeleton` branch to `main` (it keeps everyone's commits, so all four of you show in the history), using your PR template. Fill in **"What this PR does"** in your own words, with the **author reading it aloud**.
2. The **current code steward** reviews it **on screen with everyone watching**. The steward leaves at least one real comment: a question, a concern, or a specific suggestion. "Looks good" on its own does not count.
3. The author responds to the comment (answers it or changes the code).
4. The steward approves and merges.

If your team is changing stewards, the incoming steward approves this one as their first action. If you are unsure whose turn it is, check `DECISIONS.md`.

| | |
|---|---|
| Link to the merged PR | https://github.com/chenni416/Group-14/pull/41 （整併 #36～#39） |
| Steward who reviewed | 許家寧 @Ning415415（approve 並 comment） |
|Steward's comment (copy it here) |我依描述的四塊分段看了 deps.py、db_store.py、planning.py。描述寫得很清楚，「問題 → 做了什麼 → 證據」的表格讓審查容易很多；請求失敗就整個 rollback、409 INVALID_STATE 檢查亂序呼叫，這兩個設計我也覺得很好。想請你處理或確認：鎖定期間包含 AI 呼叫（見 deps.py 第 37 行）：可能讓同專案的其他人等上數秒，並佔用共用連線。至少開一個 issue 追蹤。描述和 GitHub 紀錄不一致：描述寫「四塊內容之前都已各自審查過」，但 #36–#39 在 GitHub 上沒有任何 review，這個 PR 的 approval 也沒有留言。可以把這句改掉，並在 DECISIONS.md 補一句說明嗎？老師會比對 PR 紀錄。AI assistance 還沒填完：「What I changed afterwards」是空白的，「I read every line…」也沒有勾。依 AI 使用規範 v1.1 規則 2，請補上。瀏覽器手動測試：描述寫「實際走過哪些操作請作者在這裡補充」，目前還是空的；前端 npm run build 也沒有在本機跑過。請確認合併後 main 的 CI 是否有跑 build。 |
| How the author answered | 作者在 PR 留言列出整併後仍未處理的問題（30 個 501 端點、驗收紀錄未保存、回顧頁面是死路、Capacity 預設 0 等），說明不在此 PR 範圍內，之後拆成後續 PR 處理 |

**Add one line to `DECISIONS.md`** about the biggest choice you made today (for example, what you cut, what you faked, or a hand-off format you agreed):

> 2026-11-26 — 先讓 Sprint、任務、規劃、延續事項、通知改存資料庫（依專案隔離），刻意不做回顧、議題、留言、提案等 30 個仍回 501 的端點；共用 Supabase 一律走 Transaction pooler（6543）。

---

## Part 5 | Team check (5 min)

Answer these together, honestly. Nobody is graded on how good the answers sound.

1. **What worked well in how we worked together today?**

   > 每個人各自負責一格路徑，先講好每一格收什麼、回傳什麼，所以各自開發時不會互相卡住；PR 都用 `.github/pull_request_template.md`，每個 PR 都寫清楚 AI 協助的部分與驗證方式，別人審查時容易看懂。

2. **What was hard or awkward?** (for example: one person doing most of the typing, long silences, disagreeing about direction, tool problems)

   > 1. #38、#39 疊在其他分支上，merge 後只合進了父分支，沒有真的進 `main`，要另開 #41 整併
   > 2. 大家用不同的作業系統（Windows／macOS），換一台電腦就壞：CRLF 換行、`alembic.ini` 中文編碼、`localhost` 解析慢（#35、#37）
   > 3. 共用 Supabase 免費版只有 15 條連線，不到四個人同時開後端就被佔滿（#31）
   > 4. 整併 PR 一次 50 個檔案、+3708 行，審查負擔很大

3. **Who had the least chance to contribute, and what would help next time?** (Route 2: was there a box only one person could explain? What will we do about it?)

   > 「存進資料庫」與 prompt 相關的程式主要由少數人寫，其他人只能說明大概。下次由沒寫的人擔任該部分 PR 的審查者，並在審查時用一兩句話說明這段程式在做什麼；另外 `docs/where-to-look.md`、`docs/api-status.md` 要保持更新，讓其他人也找得到程式在哪。

4. **What is the one thing we will do differently in the next team session** (merge day)?

   > 不再把 PR 疊在其他 PR 的分支上，一律從最新的 `main` 開分支、直接合回 `main`；每個 PR 維持小範圍，避免再出現一次 50 個檔案的整併 PR。

5. **Blockers we found** (technical or otherwise) and who will follow up:

   > - 30 個仍回 501 的端點，優先處理會誤導使用者的「驗收紀錄」與「回顧頁面」死路 —— 待分配
   > - 在共用 Supabase（6543）＋真正的 GitHub 登入上走一遍完整流程 —— 待分配
   > - Dashboard 假動態、Capacity 預設 0、引導精靈中途離開會少掉「邀請成員」—— 待分配
   > - issue #20（新電腦照 README 設定會出錯）、#21（公開部署的版本）—— 待分配
   > - 所有人把 `backend/.env` 的 `DATABASE_URL` 改成 port 6543 —— 各自處理

---

## Quick checklist (for you, not for grading)

- [x] All four of us were present for the session
- [x] All four of us built a piece, and each piece was explained by someone who did not write it
- [x] We have one agreed sentence about what the tool does
- [x] The pieces connected and something ran from input to output (Route 2: the new slice works), even if some parts were faked
- [x] The PR was reviewed by the steward with at least one real comment, and merged
- [x] We saved this worksheet as `docs/walking_skeleton.md` and added a line to `DECISIONS.md`
- [x] If you could not tick all of these, that is okay. Write what happened in Part 5 and submit what you have.
