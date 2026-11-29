# GitHub 登入（Supabase Auth）

## 流程

```
前端 /login ──按下「以 GitHub 登入」──▶ Supabase ──▶ GitHub 授權頁
                                                       │ 使用者同意
前端 /auth/callback ◀── Supabase（建立 session）◀──────┘
   │ 取得 access token，之後每個 API 請求帶上 Authorization: Bearer <token>
後端 app/core/auth.py 驗證 token（簽章、有效期限、發行者、對象）
```

- 前端只在 `VITE_USE_MOCK=false` 時使用真正的登入；mock 模式維持假登入與身分切換
- 後端不處理 OAuth，只驗證 Supabase 簽發的 token
- 所有 GitHub 帳號都可以登入；第一次呼叫 `/api/me` 時在 `members` 資料表建立成員，之後同步 GitHub 帳號名稱、頭像與 email（以 GitHub id 比對）
- 顯示名稱預設為 GitHub 帳號名稱，可在設定頁修改（`PATCH /api/me`），登入時不會被覆蓋
- 專案內的角色、職稱、領域、容量取自目前專案的 `project_members`（前端以 `X-Project-Id` 標頭指定專案）；還沒有專案時回傳預設值（角色為 Member）

## 設定（團隊只需要做一次）

1. **Supabase**：Authentication → Sign In / Providers → GitHub，複製 Callback URL
2. **GitHub**：Settings → Developer settings → OAuth Apps → New OAuth App
   - Homepage URL：`http://localhost:5173`
   - Authorization callback URL：貼上第 1 步的 Callback URL
   - 建立後產生 Client Secret
3. **Supabase**：回到 GitHub provider，開啟並填入 Client ID 與 Client Secret，**記得按儲存**
4. **Supabase**：Authentication → URL Configuration
   - Site URL：`http://localhost:5173`
   - Redirect URLs：`http://localhost:5173/auth/callback`、`http://localhost:5174/auth/callback`、`http://localhost:5175/auth/callback`

## 個人設定

在根目錄執行 `./setup.sh` 會逐一詢問並寫入下列欄位；也可以手動填寫：

| 檔案 | 欄位 | 來源 |
|---|---|---|
| `frontend/.env.local` | `VITE_USE_MOCK=false` | 手動啟動時才需要；`./dev.sh full` 會自動設定 |
| | `VITE_SUPABASE_URL` | Project Settings → API Keys 的 Project URL |
| | `VITE_SUPABASE_PUBLISHABLE_KEY` | Project Settings → API Keys 的 publishable key |
| `backend/.env` | `SUPABASE_URL` | 同上 Project URL |
| | `SUPABASE_JWT_SECRET` | 專案使用新的 JWT Signing Keys（目前是 ES256）時留空 |

## 測試

```bash
./dev.sh full
```

打開 http://localhost:5173 ，應該會被導向登入頁；登入後右上角顯示 GitHub 名稱與頭像。
尚未實作的 API 會顯示「尚未實作」，屬於正常狀況；各端點的狀態見 [api-status.md](api-status.md)。

## 正式環境（`APP_ENV`）

`backend/.env` 的 `APP_ENV` **預設是 `development`**。部署到正式環境時必須設成 `production`（或任何不是 `development` 的值），否則下面這些示範功能會全部開著：

| 項目 | `development` | 其他（正式） |
|---|---|---|
| `X-Demo-User` 標頭（不登入就指定示範成員） | 可用 | 忽略，沒有登入一律 401 |
| `GET /api/planning/minutes/sample`（範例會議紀錄，來自 `seed.py` 假資料） | 可用 | 404 |
| CORS | 任何本機 port（`localhost`、`127.0.0.1`） | 只允許 `CORS_ORIGINS` 列出的網址 |

`/api/docs/search` 在任何環境都需要登入；GitHub 登入的成員沒有 RAG，回傳空清單，不會拿示意片段冒充專案文件。

部署後的檢查：不帶任何標頭呼叫 `/api/tasks` 應該回 401；帶 `X-Demo-User: m1` 也應該回 401。

## 常見問題

| 狀況 | 原因 |
|---|---|
| 跳轉後顯示 `Unsupported provider: provider is not enabled` | Supabase 的 GitHub provider 沒有開啟或沒有儲存，或設定在別的 Supabase 專案 |
| GitHub 顯示 redirect_uri 不符 | GitHub OAuth App 的 callback URL 與 Supabase 的 Callback URL 不一致 |
| 登入後回到 Site URL 而不是 `/auth/callback` | 前端的 port 沒有加入 Supabase 的 Redirect URLs |
| 登入後立刻被登出 | 後端驗證失敗：確認 `backend/.env` 的 `SUPABASE_URL` 與前端是同一個專案，並重新啟動後端 |
| 登入頁顯示「尚未設定 Supabase」 | `frontend/.env.local` 缺少 Supabase 欄位，填好後重新執行 `npm run dev` |
