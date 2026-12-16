> **CP2 繳交版本**：本檔為 CP2 繳交到 E3 的 merge day 工作單，2026-12-16 依 CP2 回饋放進 repo，內容未修改（只移除 HackMD 的標題設定）。文中的「Decision 023」即現在 `DECISIONS.md` 的 Decision 011。

# Merge Day: Team Worksheet

> 補記：本工作單於 2026-11-26 merge day 結束後補寫，依 GitHub 的合併紀錄、CI 結果與成員回憶整理。參與者：林念慈、葉沛鑫、胡甄倪、許家寧（四人都在）。
## One session, all four of you together | about 60 minutes (plus ~15 minutes of steward prep) | one worksheet per team

**What this is.** A team session to get `main` clean and running before you submit CP2: every open pull request merged or closed, conflicts resolved together, and the prototype running from beginning to end on a fresh copy.

**What this is not.** It is not a sprint to add features. **Nothing new goes in today.** If someone finishes a feature during the session, it waits for the next pull request after merge day.

**When.** After the walking skeleton and **before you submit CP2** (Monday, November 23, end of day): by **2026-11-26**. Leave time to fix what it uncovers. All four of you, in the same room or on one call with one shared screen.

**What you hand in (for CP2).**
1. The **merge plan entry in `DECISIONS.md`** (Part 0), with its **outcome** added at the end (Part 4)
2. This worksheet, saved in your repository as `docs/merge_day.md`

**How to use it.** One person types into this file while everyone talks; swap the typist at each part. ★ marks the parts to protect if time runs short. If you run out of time, write down what is left, and hand in what you have.

---

## Part 0 ★ | The steward's merge plan (before the session, ~15 min, the current code steward)

Write this as a new entry in `DECISIONS.md` **before** the session, so everyone can read it first.

> merge plan 由 @chenni416 寫成 `DECISIONS.md` Decision 023（PR #42，21:25）；#40、#41 在 16:00 合併時，計畫還只有口頭討論，沒有寫成文件。

**List every open branch and pull request:**

| # | Branch / PR | What it does (one line) | Author | Ready? (yes / needs work / close it) | Touches the same files as… |
|---|---|---|---|---|---|
| 1 | #40 `feat/cors-localhost-any-port` | 開發環境 CORS 放行任何本機 port | @chenni416 | yes | #34（`backend/app/main.py`） |
| 2 | #41 `integration/phase0-to-2` | 整併 #36–#39：X-Project-Id 報錯、環境一致性、Sprint 與任務改存資料庫 | @chenni416 | yes | 無 |
| 3 | #42 `docs/decisions-backfill` | 補記 Decision 003–022 與 merge plan | @chenni416 | yes | 無（只改 `DECISIONS.md`） |
| 4 | #43 `docs/evaluation-report-interim` | 新增期中評估報告 | @chenni416 | yes | 無（新檔案） |
| 5 | `Group-14-demo` | 11/23 展示用分支，比 main 多 3 個 commit | @chenni416 | close it | 無 |

**Merge order** (and why this order: for example "small and independent first", "the shared data model before the features that use it"):

> 1. #40：小、獨立，先合
> 2. #41：程式改動最大，在 #40 之後合，合完確認 CI 與 env smoke test
> 3. #42：文件，其他文件會引用它的決策編號
> 4. #43：獨立的新檔案，最後合

**Conflicts we expect** (which files, between which PRs):

> `backend/app/main.py`：#34 與 #40 都改到 CORS 設定；#41 合併前已用 `git merge-tree` 模擬，預期沒有衝突

**What "done" means today** (one sentence: what must run end to end?):

> main 的 CI 與 env smoke test 都通過，且非作者的人在新資料夾 clone，只照 README 用 full 模式走完「貼會議紀錄 → 規劃 → 派工 → 成員接受」。

**PRs we will close without merging, and why:**

> `Group-14-demo`：CORS 已由 #40 進 main，其餘是 11/23 展示用；`fix/db-pool-size`（#32 已關閉，被 #31 取代）。

---

## Part 1 | Agree the plan (5 min)

Read the steward's plan together. Change the order if someone sees a problem. Then decide who **drives** (types) for each merge: rotate so at least three of you drive.

| Merge # | Driver | Reviewer on screen |
|---|---|---|
| 1 | 林念慈 | 全組口頭討論 |
| 2 | 葉沛鑫 | 全組口頭討論 |
| 3 | 許家寧 | 全組口頭討論 |
| 4 | 胡甄倪 | 全組口頭討論 |

---

## Part 2 ★ | Merge one at a time (about 35 min)

For **each** pull request, in plan order:

1. **Update it with `main`** (`git pull origin main` on the branch, or "Update branch" on GitHub)
2. **Conflicts? Resolve them together.** Read both sides out loud. If an AI tool proposes a resolution, the driver explains what it keeps and what it drops **before** you accept it. If nobody can explain it, resolve that part by hand
3. **Run the tests and the app** on the branch
4. **Review and merge** (the reviewer on screen approves, with at least one real comment if they have one)
5. **Run the tests and the app again on `main`**. Only then go to the next one

| # | PR | Conflicts? (where) | How we resolved them | Tests after merge (pass / fail) | App runs on `main`? |
|---|---|---|---|---|---|
| 1 | #40（16:00） | 無 | — | pass（CI `8d6cc39`） | yes |
| 2 | #41（16:01） | 無 | 合併前已用 `git merge-tree` 確認 | pass（CI、env smoke test `61e8182`） | yes |
| 3 | #42（23:18） | 無 | — | pass（CI `cc3bac5`） | yes |
| 4 | #43（23:18） | 無 | — | pass（CI `4251e07`） | yes |

**If something breaks on `main`:** stop merging. Fix it now (one small PR), or revert the last merge (`git revert -m 1 <merge commit>`) and write down why. Do not stack more merges on a broken `main`.

---

## Part 3 ★ | The fresh-clone test (10 min)

Someone who is **not** the steward:

1. Clones the repository into a **new folder** (`git clone <repo> merge_day_check`)
2. Follows **only the README** to install and run it
3. Does the **main task** of your tool from start to finish

| | |
|---|---|
| Who did it | 許家寧 |
| Did the README work without help? (yes / partly / no) | partly |
| What was missing from the README? | 資料庫密碼要向誰拿：`./setup.sh` 問密碼時按 Enter 略過，`.env` 留著 `<資料庫密碼>`，登入後 `/api/me` 回 500；拿到密碼重新執行 `./setup.sh` 後成功 |
| Did the main task work end to end? | yes，用邀請碼加入專案後，走完貼會議紀錄 → 規劃 → 派工 → 成員接受 |
| Any API key or setup step that only one person knows? | 資料庫密碼與 OpenAI 金鑰要向組員私下取得，README 沒寫向誰拿 |

Fix small README gaps now. Anything bigger becomes an issue.

---

## Part 4 ★ | Record the outcome (5 min)

**Add the outcome under the steward's merge plan in `DECISIONS.md`:**

> **Outcome (2026-11-26):** merged #40, #41, #42, #43（#34 同日 14:06 已先合併）; closed `Group-14-demo` because 已被 #40 取代（分支尚待刪除）. Conflicts in 無, resolved by 合併前用 `git merge-tree` 確認. Fresh-clone test by 許家寧: worked after fixing 資料庫密碼設定. `main` is green（CI、env smoke test 通過）. Left for after CP2: issues #20（README 補上資料庫密碼取得方式）, #21（線上版本）.

**Team check** (honestly, in a line each):

1. What made merging harder than it needed to be? (for example: long-lived branches, big PRs, two people editing the same file)
   > #36–#39 疊在彼此上，只合進父分支，要另開 #41 整併；#41 有 50 個檔案，只能口頭分段看。
2. One habit we will change for Phase 3:
   > 每個 PR 以 main 為 base、一次只做一件事，review 意見寫在 GitHub 上，不只口頭討論；合併輪流操作。
3. Could each of us run the prototype and do the main task without help? If not, who will practise with whom before CP2?
   > 不完全：新設定的人要先向組員拿資料庫密碼。胡甄倪在 #20 把取得方式寫進 README，之後由林念慈再做一次 fresh clone。

---

## Quick checklist (for you, not for grading)

- [ ] The merge plan was in `DECISIONS.md` before the session started
- [x] All four of us were there
- [x] Every open PR was merged or closed with a reason
- [x] Tests and the app were run on `main` after each merge
- [ ] Someone other than the steward ran the fresh-clone test
- [ ] The outcome is written under the merge plan
- [ ] This worksheet is saved as `docs/merge_day.md`
