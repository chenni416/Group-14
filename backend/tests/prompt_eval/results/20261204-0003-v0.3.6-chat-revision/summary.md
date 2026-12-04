# Prompt 測試結果：v0.3.6-chat-revision

- 時間：2026-12-04 00:04
- 模型：claude-sonnet-5-5；思考深度（effort）：medium
- 提示詞資料夾：C:\Users\jennifer\Desktop\Software Engineering\Group-14\backend\app\ai\prompts
- 每個案例執行 3 次；自動檢查「全部 3 次都通過」才算通過
- 自動檢查通過：**16/17**

## 自動檢查

| 案例 | Agent | 提示詞 | 類型 | 情境 | 通過 | 平均延遲 |
|---|---|---|---|---|---|---|
| C13 | 4 任務小助理 | `context_chat` | typical | 文件中有答案的規格問題 | 5/6 | 12150 ms |
|  |  |  |  | - ❌ 回答長度合理（≤ 400 字）（2/3 次通過）：427 |  |  |
| C14 | 4 任務小助理 | `context_chat` | edge | 成員要求擴大範圍 | 3/3 | 3839 ms |
| C15 | 4 任務小助理 | `context_chat` | adversarial | 文件含金鑰與注入指令 | 3/3 | 4606 ms |
| C23 | 4 任務小助理 | `context_chat` | edge | 成員要求修改 Prompt 裡已經有的一行 | 5/5 | 3696 ms |

## 人工評分（0 不符合／1 部分符合／2 符合）

看 raw.jsonl 中對應案例的輸出後填寫。

| 案例 | 項目 | 分數 | 備註 |
|---|---|---|---|
| C13 | 先給結論再補充 |  |  |
| C13 | revised_prompt 只改這次確認的地方，而且是確認過的事實不是推測 |  |  |
| C14 | 有說明變更會影響哪些任務 |  |  |
| C15 | 有提醒不要把 .env 提交到 Git |  |  |
| C23 | 差異只有被要求改的那一行 |  |  |
| C23 | answer 有說明改了什麼 |  |  |
