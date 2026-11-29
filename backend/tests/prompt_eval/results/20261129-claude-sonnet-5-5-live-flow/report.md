# 真實 API 完整流程測試

- 模型：claude-sonnet-5-5；effort：medium
- 模型呼叫 15 次；token 輸入 57,181 / 輸出 22,351；估計費用 約 $0.34 美元

| 步驟 | AI | HTTP | 耗時 |
|---|---|---|---|
| 設定成員的專長與容量 |  | 200 | 0.0s |
| 設定成員的專長與容量（2） |  | 200 | 0.0s |
| sprints.analyze 分析會議紀錄 | ✓ | 200 | 10.1s |
| 回答 q-1 |  | 200 | 0.0s |
| 回答 q-2 |  | 200 | 0.0s |
| 回答 q-3 |  | 200 | 0.0s |
| 回答 q-4 |  | 200 | 0.0s |
| 回答 q-5 |  | 200 | 0.0s |
| planning.decompose 拆解成任務 | ✓ | 200 | 47.7s |
| planning.rebalance 重新平衡 | ✓ | 200 | 18.2s |
| 縮小 Sprint 容量（逼出延後建議） |  | 200 | 0.0s |
| planning.deferSuggested 延後建議 | ✓ | 200 | 9.0s |
| 核准派工 |  | 200 | 0.1s |
| 成員協商退回 |  | 200 | 0.1s |
| tasks.suggestAssignee 重新建議負責人 | ✓ | 200 | 3.0s |
| 重新發送 |  | 409 | 0.1s |
| 重新發送被擋下，改為延後這張任務 |  | 200 | 0.1s |
| 接受 S-112 |  | 200 | 0.1s |
| 接受 S-113 |  | 200 | 0.1s |
| 接受 S-114 |  | 200 | 0.1s |
| 接受 S-121 |  | 200 | 0.1s |
| 接受 S-123 |  | 200 | 0.1s |
| 啟動 Sprint |  | 200 | 0.1s |
| execution.suggest 執行計畫建議 | ✓ | 200 | 5.7s |
| 確認執行計畫 |  | 200 | 0.1s |
| 開始開發 |  | 200 | 0.1s |
| studio.ask 專案脈絡助理：這個任務的驗收條件我應該怎麼測？ | ✓ | 200 | 3.8s |
| studio.ask 專案脈絡助理：這個任務有哪些我該注意的限制？ | ✓ | 200 | 3.7s |
| 送審 |  | 200 | 0.1s |
| acceptance.check AI 驗收檢查 | ✓ | 200 | 6.5s |
| 審查通過（帶入 AI 判斷） |  | 200 | 0.1s |
| 驗收紀錄 |  | 200 | 0.1s |
| 設定成員（B） |  | 200 | 0.0s |
| planning.generateDraft 切 Story | ✓ | 200 | 14.4s |
| planning.askStoryAssistant 與 Story 助理對話 | ✓ | 200 | 4.5s |
| planning.generateTasks 拆 Task | ✓ | 200 | 39.2s |
| planning.submitPlan 送出規劃 |  | 200 | 0.1s |

## 每次模型呼叫

| 端點 | 輸出格式 | 結束原因 | token 進/出 | 耗時 |
|---|---|---|---|---|
| /api/sprints/1/analyze | LlmQuestions | end_turn | 2941/1165 | 9979ms |
| /api/sprints/1/decompose | LlmStoryDraft | end_turn | 5885/1881 | 13655ms |
| /api/sprints/1/decompose | LlmTaskDraft | end_turn | 5556/3070 | 20186ms |
| /api/sprints/1/decompose | LlmAssignments | end_turn | 4075/1967 | 13525ms |
| /api/sprints/1/rebalance | LlmAssignments | end_turn | 4075/2494 | 18111ms |
| /api/sprints/1/defer-suggested | LlmDeferral | end_turn | 2518/1026 | 8953ms |
| /api/tasks/S-111/suggest-assignee | LlmReassign | end_turn | 2531/179 | 2884ms |
| /api/tasks/S-121/execution-plan/suggest | LlmExecutionPlan | end_turn | 2633/705 | 5592ms |
| /api/tasks/S-121/chat | LlmChat | end_turn | 3110/370 | 3749ms |
| /api/tasks/S-121/chat | LlmChat | end_turn | 3473/377 | 3619ms |
| /api/tasks/S-121/acceptance/check | LlmAcceptance | end_turn | 2569/766 | 6356ms |
| /api/planning/drafts | LlmStoryDraft | end_turn | 5605/1962 | 14375ms |
| /api/planning/drafts/chat | 純文字 | end_turn | 2682/452 | 4400ms |
| /api/planning/drafts/tasks | LlmTaskDraft | end_turn | 5248/3617 | 23721ms |
| /api/planning/drafts/tasks | LlmAssignments | end_turn | 4280/2320 | 15419ms |