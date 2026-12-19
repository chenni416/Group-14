# 專案決策紀錄

## Decision 001：用 GitHub PR 做 code review
- 日期：2026-10-23　狀態：已採用
- 內容：完成 CP1 討論；每週四 21:00–22:00 例會；指定第一任 code steward：林念慈（@NienTL），負責維持程式品質、協調 review、記錄重要技術決策。
- 更新（2026-11-24）：steward 交接給葉沛鑫（@leafs2），見 Decision 002。

---

## Decision 002：Steward 交接給葉沛鑫（@leafs2）
- 日期：2026-11-24　狀態：已採用　決定：全組，2026-11-24，LINE 群組
- 原因：每人 CP2（11/29）前都要當過一次 steward。
- 前任：林念慈 @NienTL，10/23–11/23；新任：葉沛鑫 @leafs2，11/24 起。
- 職責：review 並合併 PR、每次 approval 都要有具體留言（指出檔案或行數，加上問題、疑慮或建議）、維護本檔、merge day 前寫 merge plan。
- 交接事項：
  - Open PR：#24（AI 使用規範 v1.1，作者 @ning415415）；#1（9/21 測試 PR，關閉不合併）
  - Steward 不審核、不合併自己的 PR；自 #18 起所有 PR 用 `.github/pull_request_template.md`
  - Week 12 Lab 的 issue：#19、#20、#21，負責人與期限待定
- 更新（2026-11-26 補記）：任期到 11/24 結束，見 Decision 009。

---

<!-- Decision 003–008 於 2026-11-26 依 PR、issue、EVAL_LOG 補記；日期為當時 PR 的日期 -->

## Decision 003：前端先用 mock 做完整流程，各層並行開發
- 日期：11/20–11/22（補記）　主導：@leafs2（#8）、@chenni416（#16）
- 選擇：前端用 `contracts.ts` 定義 API，mock 與 http 可切換；後端規劃流程先存記憶體，不等資料表。
- 原因：資料表還沒完成，前後端也能並行，並先拿 mock 給人看。
- 結果：11/22 #16 合併後第一次整條跑通；Sprint 與任務存在記憶體（假裝的部分），11/26 #41 改存 Supabase。
- 教訓：各層分開做，接起來才發現同一個端點有兩套實作（見 Decision 007）。
- Walking skeleton session（2026-11-26，與 merge day 同一天）：切片是讓 Sprint、任務、規劃、延續事項、通知改存資料庫（依專案隔離），刻意不做仍回 501 的 30 個端點；假裝的部分是這些端點與 Dashboard 動態；PR #41。工作單見 `docs/walking_skeleton.md`。（補記 2026-12-16：補上原本空白的欄位）

---

## Decision 004：FastAPI＋全組共用 Supabase，GitHub 登入
- 日期：11/20–11/25（補記）　主導：@leafs2（#9、#11、#27、#31）、@NienTL（#12、#13、#15、#17、#26、#29）
- 選擇：GitHub 登入由 Supabase Auth 處理，後端只驗 JWT；資料表分批遷移；連線走 Transaction pooler；成員用 GitHub 帳號或邀請碼加入；repo 用 GitHub App 連結。
- 不採用：自己做 OAuth（風險高）；第一版做 RAG（太複雜）；只縮小連線池（#32，被 #31 取代）。

---

## Decision 005：AI 只產生草稿，程式能判斷的規則交給程式
- 日期：11/21–11/25（補記）　主導：@ning415415（prompt 與測試）、@chenni416（AI 後端）
- 選擇：gpt-4.1 結構化輸出；Story、Task、指派都是草稿，Leader 確認才生效，成員可協商退回；負載、相依、金鑰遮蔽由程式處理。
- 原因：prompt 測試集用真實模型跑，只改提示詞修不好 C07、C09、C15；改由程式處理後 110 → 118/118。
- 不採用：用 suggestion 提醒 Leader 惡意內容（反而讓模型為惡意行建 Story）。
- 證據：PR #10、#16、#33；`CLAUDE.md`、`EVAL_LOG.md`

---

## Decision 006：review 與 AI 使用要「看 PR 就能檢查」
- 日期：10/23–11/26（補記）　主導：@NienTL（#5）、@ning415415（#18、#24）
- 選擇：所有 PR 用課程範本；AI 使用規範 v1.1：approval 要有具體留言、PR 寫出 AI 做了什麼、改 prompt 要附測試結果；PR 一律以 main 為 base，不疊 PR。
- 原因：#1–#14 的 16 次 approval 只有 2 次有具體留言；#36–#39 疊在一起只合進父分支，靠 #41 補進 main，且都沒有 review。

---

## Decision 007：後端先讓問題查得到，再把資料搬進資料庫
- 日期：11/25–11/26（補記）　主導：@chenni416　證據：PR #22、#34–#41
- 選擇：分階段整理——加 request id 與日誌、`X-Project-Id` 無效時明確報錯、跨平台環境檢查、Sprint 與任務改存資料庫。
- 原因：一個端點兩套實作、出錯沒線索，畫面與資料可能來自不同專案卻不報錯。
- 不採用：先搬資料夾（容易和其他分支衝突）。
- Review：@ning415415 在 #34 指出 500 回應少了 CORS 標頭、@leafs2 在 #35 建議守門測試，皆已採納。

---

## Decision 008：Week 12 Lab 第 2 組的回饋
- 日期：11/23（補記）　主導：@ning415415
- 形式：第 2 組陳宥丞看我們 demo 後審查，對方沒有親自操作。

| 回饋 | 決定 | 證據 |
|---|---|---|
| 會議紀錄可能夾帶「不要分配工作給某人」 | 新增測試並修正（Decision 005） | #19、#33 |
| Leader 權力太大 | 維持 AI 建議、Leader 決定；以公開負載與成員協商制衡 | — |
| AI 不能用時系統會停 | AI 產出都是草稿，可手動修改；Phase 3 加入手動新增任務（Decision 019） | #85、#88 |
| 別人難以自行架設 | 修 README 與腳本；提供線上版本 | #20、#21 |

- 缺口：CP2 要求至少 2 場組外使用者親自操作，CP2 前完成 0 場（兩場都是觀看 demo）。後續見 Decision 014。（更正 2026-12-14）

---

## Decision 009：Steward 胡甄倪（@chenni416），11/25（補記）
- 決定：全組在 LINE 決定剩下兩人輪流：@chenni416 11/25、@ning415415 11/26 起（LINE 訊息的日期沒有保留）。當時沒寫進本檔，在此補記。
- 不採用：@leafs2 擔任到 CP2（另外兩人就沒機會）。
- 任內 review：#33（具體留言）、#31（只有一句「已確認」）。
- 教訓：只在 LINE 決定沒有記錄，交接沒留下說明；之後交接當天就記錄。

---

## Decision 010：Steward 交接給許家寧（@ning415415）
- 日期：2026-11-26　任期：到 CP2 繳交，含 merge day
- 任內 review：#34（兩則行內留言）；merge day 的 #40–#43 由 @NienTL 操作合併，只有口頭 review（Decision 011）
- 交接事項：沒有 open PR；open issue #20、#21；#26、#36–#39 沒有 review 就合併，請作者補說明；`.github/DECISIONS.md` 是沒用到的課程範本，決定是否刪除。

---

## Decision 011：Merge plan（CP2 merge day）
- Merge day：2026-11-26　狀態：已完成　Steward：@ning415415　計畫撰寫：@chenni416（PR #42，21:25）　工作單：`docs/merge_day.md`
- 補記：merge day 結束後依 GitHub 合併紀錄、CI 結果與成員回憶補寫；#40、#41 合併時計畫只有口頭討論，#42 起才有書面計畫。

**1. 分支與 PR**

| # | 分支／PR | 內容 | 作者 | 處置 |
|---|---|---|---|---|
| 1 | #40 `feat/cors-localhost-any-port` | 開發環境 CORS 放行任何本機 port | @chenni416 | 合併 |
| 2 | #41 `integration/phase0-to-2` | 整併 #36–#39 | @chenni416 | 合併 |
| 3 | #42 `docs/decisions-backfill` | 補記決策與 merge plan | @chenni416 | 合併 |
| 4 | #43 `docs/evaluation-report-interim` | 期中評估報告 | @chenni416 | 合併 |
| 5 | `Group-14-demo` | 11/23 展示用分支 | @chenni416 | 關閉（已被 #40 取代） |

另外關閉 `fix/db-pool-size`（#32，已被 #31 取代）。

**2. 合併順序**：#40 → #41 → #42 → #43。小而獨立的先合；#41 改動最大，合完確認 CI 與 env smoke test；文件最後。

**3. 預期衝突**：`backend/app/main.py`（#34 與 #40 都改 CORS）；#41 合併前用 `git merge-tree` 模擬，預期沒有衝突。

**4. 完成的定義**：main 的 CI 與 env smoke test 通過；非作者的人在新資料夾 clone，只照 README 用 full 模式走完「貼會議紀錄 → 規劃 → 派工 → 成員接受」。

**5. 結果（2026-11-26）**
- 參與者：林念慈、葉沛鑫、胡甄倪、許家寧（四人都在）
- 合併順序與結果：#40（16:00）→ #41（16:01）→ #42、#43（23:18），四次都沒有衝突，每次合併後 main 的 CI 都通過（`8d6cc39`、`61e8182`、`cc3bac5`、`4251e07`）；#34 同日 14:06 已先合併
- Fresh clone：許家寧測試，README 部分可用；卡在資料庫密碼（`setup.sh` 略過後 `.env` 仍是 `<資料庫密碼>`，`/api/me` 回 500），拿到密碼重新設定後走完主要任務
- 與計畫不同：書面計畫在 #40、#41 合併後才寫成；review 只有口頭討論，#42、#43 的 approval 沒有留言；`Group-14-demo` 決定關閉但分支尚未刪除；fresh clone 由 steward 做，不是範本建議的非 steward
- 學到什麼：疊 PR（#36–#39）只合進父分支，要另開 #41 整併；Phase 3 每個 PR 以 main 為 base、一次只做一件事，review 意見寫在 GitHub 上
- CP2 後處理：issue #20（README 補上資料庫密碼取得方式）、#21（線上版本）

---

## Decision 012：`ProjectStore` 不常用的資料改為用到才查資料庫（`LazyStore`）
- 日期：2026-12-05　狀態：已採用　主導：@NienTL　證據：PR #68
- 範圍：延續事項、執行計畫、Prompt 與對話、通知、驗收紀錄、驗收條件修改紀錄、文件全文，改為第一次讀取時才查資料庫。
- 原因：連 Supabase 時查詢次數直接決定 API 速度；看板等常用 API 每次少約 10 次查詢，且不用改任何 service。
- 不採用：每支路由宣告需要的資料（改動範圍太大）；連線池（另案討論）。
- 更正（2026-12-07）：原本誤編為 009 並插在 Decision 008 中間，移到此處並改編 012。

---

## Decision 013：按鈕延遲先用前端樂觀更新改善
- 日期：2026-12-07　狀態：已採用　主導：@NienTL　證據：PR #77
- 選擇：「帶入本輪」、「納入本輪 / 放回 Backlog」、「交付」、「協商退回」、退回後「重新發送」按下後先更新前端快取，畫面立即改變再等 API；「確認派工」改為後端成功即跳轉、不等重新抓取。失敗時回復原狀並顯示錯誤；請求進行中只停用正在送出的那一列，同類請求依序送出。共用工具放在 `frontend/src/lib/optimistic.ts`，之後其他按鈕沿用。
- 原因：後端回應約 2.5 秒，主要來自 Supabase 往返與寫入鎖，短期難以大幅縮短；使用者以為沒按到而重複點擊。
- 不採用：任一請求進行中就停用整頁按鈕（連續操作多列太卡）；先優化後端回應時間（改動大、風險高，之後另行處理）。
- 注意：前端先算的結果要與後端規則一致，`applyCarry` 照抄 `task_edit_flow.apply_carry`；後端規則改動時要一起改。

---

<!-- Decision 014–023 於 2026-12-14 依 PR 紀錄補記（012、013 為當時記錄）；日期為當時 PR 的日期。review 數字來自 `gh pr list` 匯出的 #44–#96 -->

## Decision 014：CP2 回饋（79/100）的處理
- 日期：2026-12-15（記錄）　狀態：進行中　主導：@ning415415
- 期限：CP3 繳交（12/24）前完成；每完成一項，在這裡改狀態並寫上日期與證據。

| CP2 回饋 | 扣分 | 處理 | 證據 | 狀態 |
|---|---|---|---|---|
| Fresh clone 需要私人的資料庫密碼 | −2 | 本機 Docker 資料庫的說明原本就有，但在 README 的手動安裝折疊區塊裡；改放到快速開始，寫成不需要密碼的 5 個步驟（只改 README，不改 `setup.sh`） | PR `docs/readme-local-db` | 進行中 |
| 沒有線上版本 | 同上 | 已部署到自己的伺服器，main 通過 CI 後自動部署（Decision 018）；README 最上方加上線上網址 https://taskline.tailcf313a.ts.net | #75、PR `docs/readme-local-db` | 進行中（README） |
| 使用者測試是課堂 demo 的互評，不是組外使用者親自操作 | −4 | 用線上版本找至少 2 位組外使用者親自操作主要流程，記錄完成時間與卡住的地方 | — | 待辦 |
| 期中評估與設計理由對測試場次的說法矛盾 | −1 | 期末報告統一寫法：CP2 前 2 場都是觀看 demo、0 場親自操作；Phase 3 的實測另外列出 | Decision 008 | 待辦（期末報告） |
| 貢獻量不平均，一人只剛好達到最低要求 | −3 | Phase 3 合併的 PR 為 14／10／6／4，仍不平均；12/24 前 PR 較少的成員各再完成一個實質 PR | Decision 022 | 未改善 |
| 多數 approval 空白，一人沒有留 review 留言 | −5 | Phase 3 共 32 次 approval，0 次 request changes，30 次沒有文字；之後每次 approval 都要有具體留言，每人至少走完一次「要求修改 → 修改 → 核准」 | #44–#96、Decision 022 | 未改善 |
| 決策大多同一晚補記，仍有空白欄位 | −4 | 012、013 與 PR 同日記錄；空白欄位已在 2026-12-14 補完；014–023 仍是補記，之後的決定在做的當天記錄 | #68、#77 | 部分改善 |
| Team session 工作單沒有放進 repo | −2 | 把繳交給 E3 的兩份工作單原樣放進 `docs/walking_skeleton.md`、`docs/merge_day.md` | `docs/` | 已處理（2026-12-16） |
| 兩場 session 在同一天，merge plan 寫在 PR 合併之後 | 同上 | 已無法補救；CP3 前若再整併，先把計畫寫進本檔再合併（Decision 022 的 steward 規則） | Decision 011 | 記錄為教訓 |

---

## Decision 015：AI 模型從 OpenAI 改為 Anthropic Claude
- 日期：2026-11-29～30（補記）　狀態：已採用　主導：@chenni416　證據：PR #55
- 選擇：`AnthropicLlm` 取代 `OpenAILlm`，結構化輸出用 JSON schema，先檢查 `stop_reason`（拒絕、截斷）再驗證；預設 `claude-sonnet-5-5`（effort medium），可用 `ANTHROPIC_MODEL` 切換。
- 原因（預設用 Sonnet）：Opus 較慢、較貴，拆解較多任務時可能逼近前端 120 秒逾時。PR 沒有寫明更換供應商本身的原因。
- 結果：提示詞未修改，用 Sonnet 重跑提示詞測試為 115/118（C05、C12、C16 各 1 項失敗，記錄在 EVAL_LOG R9–R11）。

---

## Decision 016：補齊 API 端點先分開開 PR，再整併成一個 PR
- 日期：2026-11-29（補記）　狀態：已採用　主導：@chenni416　證據：PR #45–#52（關閉）、#53、#54
- 選擇：八個功能各自開 PR（#45–#52），最後關閉，改由 #53 一次合併；同時清除使用者看得到的假資料，正式環境不開示範功能（`APP_ENV`）。
- 原因：各分支各自重新產生的 `api-status.md` 互相衝突，整併後再產生一次。
- 教訓：和 CP2 的 #36–#39 相同，八個 PR 都沒有被個別 review；之後一個 PR 一件事、以 main 為 base，產生的文件在合併後再更新（Decision 022）。

---

## Decision 017：任務狀態以 GitHub 為準
- 日期：2026-11-30～12-09（補記）　狀態：已採用　主導：@leafs2（#60、#76）、@chenni416（#81、#82、#96）
- 演進：
  1. #60（11/30）：手動按「同步 GitHub」，讀取 PR 與 commit 推進任務狀態。
  2. #76（12/07）：改用 GitHub webhook 自動同步（驗證簽章、在背景處理），移除同步按鈕；有新 commit 時重新判定驗收條件。
  3. #81、#82（12/08）：狀態由 GitHub 推導（合併到預設 branch → Done；open 且非草稿的 PR → In Review；branch 有 commit → In Progress；其餘 To Do），移除手動開始開發、送審、審查與勾選。
  4. #96（12/09）：新增任務可填 branch，AI 依 branch 的 commit 草擬驗收條件、檢查重複與前置任務。
- 不採用：保留手動送審與審查流程（#81 刪除）。
- 注意：#81 沒有新增遷移，審查者、勾選相關欄位留在資料庫但不再使用。

---

## Decision 018：部署到自己的 Linux 伺服器，main 通過 CI 後自動部署
- 日期：2026-12-07（補記）　狀態：已採用　主導：@leafs2　證據：PR #75、`docs/deploy.md`
- 選擇：Docker（backend＋Caddy）、Cloudflare Tunnel 對外；self-hosted runner 只部署 CI 檢查過的 main commit，PR 與 fork 不會跑到伺服器；資料庫仍是共用 Supabase。
- 原因：回應 CP2「沒有線上版本」的扣分（Decision 014）。

---

## Decision 019：手動新增任務（AI 之外的路徑）
- 日期：2026-12-08（補記）　狀態：已採用　主導：@NienTL　證據：PR #85、#86（還原）、#88
- 選擇：在 Active Board 與派工追蹤可以手動新增任務；成員只能指派給自己，Leader 可指派給任何人；不需要成員確認，進行中的 Sprint 直接進 To Do，規劃中的 Sprint 直接算已接受。
- 原因：AI 失敗或 Sprint 中出現臨時工作時，仍能把工作放上看板（對應 Decision 008 的「AI 不能用時系統會停」）。
- 過程：#85 合併後當晚被 #86 還原，再由 #88 加回；PR 沒有寫明還原的原因。

---

## Decision 020：即時更新用 SSE，並以輪詢資料庫偵測變動
- 日期：2026-12-08（補記）　狀態：已採用　主導：@ning415415　證據：PR #74（關閉）、#80
- 選擇：`GET /api/realtime` 推送兩種事件：我的通知、目前專案的任務／Sprint／延續事項有變動；後端每 2 秒查一次摘要，有變才推送；前端收到後重新讀取，斷線自動重連並補上錯過的變動。
- 原因：webhook 的背景工作、其他請求都會改資料表，輪詢資料庫才看得到所有變動；每次查詢開新的 session，不佔住 Supabase Transaction pooler 有限的連線。
- 不採用：只通知通知鈴的版本（#74，關閉）；在程式內廣播（看不到背景工作與其他程式的修改）；瀏覽器的 EventSource（不能帶 Authorization 標頭，改用 fetch 讀串流）。
- 注意：Caddy 對 `/api/realtime` 不壓縮，否則事件會被累積才送出。

---

## Decision 021：Sprint 啟動前可以刪除任務；上輪未完成任務可選「移除」
- 日期：2026-12-08（補記）　狀態：已採用　主導：@ning415415　證據：PR #93、遷移 `f7a2c4d9e1b6`
- 選擇：Leader 在 Sprint 啟動前可以刪除任務（含已發送派工、成員已接受的），並通知負責人；上輪未完成任務多一個「移除」，啟動 Sprint 時才刪除，在那之前都能改回；新增欄位 `tasks.carry_remove`。
- 原因：規劃時誤建或 AI 產生的多餘任務只能延後，延續事項會越積越多。
- 不採用：選了移除就立刻刪除（和其他「啟動時才生效」的決定不一致）；讓成員刪除（成員改用協商退回）。

---

## Decision 022：Phase 3 code steward 紀錄與剩下的輪值
- 日期：2026-12-14（紀錄）、2026-12-16（輪值）　狀態：紀錄為補記；剩下的輪值已採用（全組，2026-12-16，LINE 群組）
- Phase 3 沒有事先排輪值。下表依 GitHub 上實際核准與合併的人認定（補記）：

| 期間 | Steward | 證據 |
|---|---|---|
| 11/27–12/01 | @NienTL | 核准並合併 #53、#54、#55、#56 |
| 12/02–12/05 | @chenni416 | 核准並合併 #63、#68、#69、#70、#71（@leafs2 核准 #62、#67） |
| 12/06–12/07 | @NienTL | 核准 #72、#73、#75、#76（@leafs2 也核准 #73） |
| 12/08–12/09 | @chenni416 | 核准 #77–#79、#83–#85、#89、#93（@ning415415 核准 #86，@NienTL 核准 #96） |

- 每人累計：@NienTL 3 次、@chenni416 3 次、@leafs2 1 次（Decision 002）、@ning415415 1 次（Decision 010）。CP3 要求每人至少 2 次。
- 剩下的輪值：

| 期間 | Steward | 交接 |
|---|---|---|
| 12/16–12/19 | @leafs2 | 從 @chenni416 接手；交接事項：open PR `docs/readme-local-db`、`docs/cp2-sessions-and-decisions`（作者 @ning415415） |
| 12/20–12/24 | @ning415415 | 從 @leafs2 接手，到 CP3 繳交；交接當天在此補上交接事項 |

- 任期內每個由 steward 合併的 PR，approval 都要有具體留言；任期結束時在上表補上 review 過的 PR 編號。
- Steward 規則（沿用 Decision 002，新增後兩條）：
  - 每次 approval 都要有具體留言（檔案或行數，加上問題、疑慮或建議）。
  - 有需要修改的地方就按 Request changes，作者修改後再 approve。
  - 只有 steward 合併別人的 PR；steward 自己的 PR 由上一任 review 並合併。

---

## Decision 023：共用資料庫只跑已進 main 的遷移（重申既有規則）
- 日期：2026-12-16　狀態：提議，待全組在 LINE 確認　主導：@ning415415
- 既有規則：`docs/database.md`「本機 Docker 資料庫」已寫明「不要在遷移檔合併前把它套用到 Supabase」。
- 起因：12/08 共用 Supabase 停在 GitHub 上找不到的遷移 `f6d02b38c1a9`，違反這條規則，其他人的 `alembic` 全部報 `Can't locate revision`；資料庫復原後，#93 的遷移又被三條開了 7–12 分鐘的 `idle in transaction` 連線擋住而逾時。
- 選擇：
  - 分支上的遷移先在本機 Docker 的 Postgres 測（`docker compose up -d`）。
  - PR 合併後才對共用 Supabase 跑 `alembic upgrade head`，並在 LINE 公告版本號。
  - 新增：在 Supabase 設定 `idle_in_transaction_session_timeout`，避免卡住的連線擋住遷移。
- 不採用：在共用資料庫直接 `alembic stamp` 或手動改欄位（會蓋掉別人的變更）。
