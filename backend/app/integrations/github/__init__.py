"""GitHub 整合：以 GitHub App 讀取專案 repo。

- client.py：呼叫 GitHub API（App 認證、installation token、使用者授權、repo 清單、branch／commit／PR）
- state.py：安裝流程的 state 參數（簽章，防止偽造或被用在別的專案）
- webhook.py：webhook 的簽章驗證（X-Hub-Signature-256）
- 商業邏輯在 app/services/github_link.py（連結 repo）、app/services/github_sync.py（同步 PR 與 commit）
  與 app/services/github_webhook.py（接收 webhook 後在背景同步）
"""
