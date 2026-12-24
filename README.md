# Taskline（Group-14）

以會議紀錄為起點的 Sprint 規劃與任務協作平台：AI 協助 Leader 拆解 Story 與任務、建議指派，成員在同一個地方接收任務、規劃執行、回報問題、送審驗收，最後完成回顧。

## 專案結構

```
Group-14/
├── frontend/            React + TypeScript + Vite（完整的 mock 模式，可獨立運作）
├── backend/             Python FastAPI（端點的實作狀態見 docs/api-status.md）
├── docs/                架構說明、API 實作狀態、「出問題先看哪裡」對照表
├── setup.sh             第一次使用的初始化腳本
├── dev.sh               啟動前端（mock）或前後端（full）
├── doctor.sh            環境檢查：找出這台電腦上會讓腳本或後端出問題的地方，並說明怎麼修
├── docker-compose.yml   本機資料庫（選用：沒有團隊資料庫密碼時、或跑後端資料庫測試時）
└── .github/             CI、PR 範本與決策紀錄
```

各資料夾的詳細說明：[frontend](frontend/README.md)、[backend](backend/README.md)、[docs](docs/README.md)。

## 線上版本

**https://taskline.tailcf313a.ts.net** ：用 GitHub 帳號登入就能使用，不需要安裝任何東西。

- 對外網址目前用 Tailscale Funnel（`*.ts.net`），設定方式見 [docs/deploy.md 的「沒有網域：Tailscale Funnel」](docs/deploy.md#沒有網域tailscale-funnel)；docs/deploy.md 其他段落的 Cloudflare Tunnel 是有自己網域時的做法
- PR 合併進 `main`、CI 通過後，伺服器上的 self-hosted runner 會自動重新部署；每次部署的結果在 GitHub 的 Actions → Deploy

## 快速開始（從原始碼執行）

只要三步，不需要手動一步步設定：

```bash
git clone https://github.com/chenni416/Group-14.git
cd Group-14
./setup.sh        # 第一次：安裝套件、建立設定檔、輸入 Supabase 設定
./dev.sh          # 之後每次：選擇模式並啟動
```

**沒有團隊的資料庫密碼？**（例如剛加入的成員、助教）改用本機 Docker 的資料庫，不需要向任何人拿密碼，步驟見下方[本機資料庫](#沒有資料庫密碼使用本機資料庫)。

事前只需要自己安裝 **Git** 與 **Node.js 22 以上**；uv（Python 套件管理）會由 `setup.sh` 詢問後自動安裝。
Windows 請在 Git Bash 或 WSL 執行這兩個腳本，注意事項見下方 [Windows 使用者](#windows-使用者)。
**遇到任何問題，先執行 `./doctor.sh`**：它會檢查這台電腦的環境並說明怎麼修。

## 腳本說明

### `setup.sh`：第一次使用的初始化

```bash
./setup.sh             # 完整設定（前端 + 後端 + 登入）
./setup.sh --frontend  # 只做前端、只用模擬資料時
```

依序完成：

1. 檢查 Git、Node.js 版本；沒有 uv 時詢問是否自動安裝；檢查 Docker（選用）
2. 安裝前端套件，建立 `frontend/.env.local`
3. 安裝 Python 3.12 與後端套件，建立 `backend/.env`
4. Supabase 設定：團隊共用的公開值（Project URL、publishable key）會自動帶入，**只需要輸入資料庫密碼**（輸入時不會顯示，密碼中的特殊符號會自動處理；沒有密碼時按 Enter 略過，改用[本機資料庫](#沒有資料庫密碼使用本機資料庫)）
5. GitHub 整合（選用）：GitHub App 的公開值自動帶入；只有在本機開發或測試 GitHub 功能的人，需要再輸入 Client secret 與 private key 檔案路徑（會檢查檔案格式，並把權限改成只有自己可讀）
6. 執行後端測試、檢查資料庫連線，並套用資料表遷移

可以重複執行：已完成的步驟會略過，不會覆蓋已填好的設定。設定有缺漏或資料庫連不上時，會直接說明原因與解決方式。

**每個人需要自己準備的機密值**

| 值 | 誰需要 | 向誰取得 |
|---|---|---|
| 資料庫密碼 | 要連團隊共用資料庫的人（用本機資料庫時不需要） | 建立 Supabase 專案的人 |
| GitHub Client secret 與 private key（`.pem`） | 只有在本機開發 GitHub 整合的人 | GitHub App 擁有者（可以為每個人各產生一把 private key） |

機密值請用密碼管理工具或當面傳送，不要貼在群組或 commit。公開值已寫在 `.env.example`，不需要另外索取。

Supabase 與 GitHub 登入的團隊設定（整個團隊只需做一次，已完成）見 [docs/auth.md](docs/auth.md)。

### 沒有資料庫密碼：使用本機資料庫

不需要任何機密值：資料庫用本機 Docker 的 Postgres，登入一樣用 GitHub（Supabase 的公開設定會自動帶入）。需要先安裝並開啟 [Docker Desktop](https://www.docker.com/products/docker-desktop/)。

1. 在 repo 根目錄啟動本機資料庫（第一次要下載映像檔，約 1–2 分鐘）：
   ```bash
   docker compose up -d
   ```
2. 執行 `./setup.sh`；問資料庫密碼時**直接按 Enter 略過**。最後出現「DATABASE_URL 尚未設定，略過資料庫連線檢查」是正常的
3. 用編輯器打開 `backend/.env`，把 `DATABASE_URL=` 開頭的那一行**整行換成**：
   ```
   DATABASE_URL=postgresql+psycopg://taskline:taskline@127.0.0.1:5433/taskline
   ```
   這一行在 `backend/.env.example` 裡也有（被註解的那行）。帳號、密碼與 port 都是 `docker-compose.yml` 設定的，只在這台電腦有效，不是機密。
   - **確認同一個檔案裡 `MIGRATION_DATABASE_URL` 那行是註解掉的（前面有 `#`）**：資料表遷移會優先用這一行，沒註解的話，下一步的 `./setup.sh` 會把遷移跑到它指向的資料庫（例如團隊共用的 Supabase），而不是本機
   - 位址寫 `127.0.0.1`，不要寫 `localhost`：Windows 會先把 `localhost` 解析成 IPv6（`::1`），每次連線實測多等約 15 秒，後端和測試會慢到像當掉
   - 如果用環境變數 `TASKLINE_DB_PORT` 改過本機資料庫的 port，連線字串裡的 `5433` 也要改成同一個數字
4. 再執行一次 `./setup.sh`：這次會顯示「資料庫連線正常」與「資料表已是最新版本」，資料表就建立好了
5. `./dev.sh full` 啟動，用 GitHub 登入

- 資料只在這台電腦：資料庫一開始是空的，登入後先建立專案，再用邀請碼讓其他帳號加入；不會影響團隊共用的資料庫
- **本機資料庫的限制**（不是 bug）：
  - GitHub webhook 只會送到線上版本，本機收不到，所以任務狀態不會隨 push、PR 自動更新，只有線上版本會
  - 連結 GitHub repo 需要 GitHub App 的 Client secret 與 private key（見上方機密值表格），沒有時這部分不能用
  - AI 功能（拆解會議紀錄、指派建議、驗收檢查等）需要在 `backend/.env` 填自己的 `ANTHROPIC_API_KEY`；不論用哪個資料庫都一樣
- 電腦重新開機後，先開啟 Docker Desktop 並在根目錄執行 `docker compose up -d`，再 `./dev.sh full`
- 不再需要時在根目錄執行 `docker compose down`（加 `-v` 會連資料一起刪掉）
- 之後拿到團隊的資料庫密碼、想改用共用資料庫：把 `backend/.env` 的 `DATABASE_URL` 換回 `backend/.env.example` 裡 Supabase 的那一行，重新執行 `./setup.sh` 輸入密碼；一樣先確認 `MIGRATION_DATABASE_URL` 是註解掉的，或指向同一個資料庫

### `dev.sh`：啟動開發環境

```bash
./dev.sh          # 顯示選單，輸入 1 或 2
./dev.sh mock     # 只啟動前端，使用模擬資料（不需要後端與登入）
./dev.sh full     # 同時啟動後端與前端，使用真正的 GitHub 登入與後端 API
```

| 模式 | 啟動的服務 | 適合 |
|---|---|---|
| `mock` | 前端 http://localhost:5173 | 開發畫面、展示流程；從右上角切換 Leader 與成員 |
| `full` | 後端 http://localhost:8000 （API 文件在 `/docs`）+ 前端 | 開發或測試後端、GitHub 登入 |

- 按 Ctrl+C 會一起關閉前後端
- 腳本會直接指定模式，不需要手動修改 `frontend/.env.local` 的 `VITE_USE_MOCK`
- 8000 port 被占用時：`BACKEND_PORT=8001 ./dev.sh full`
- `full` 模式會先檢查 Supabase 設定，缺少時會提示重新執行 `./setup.sh`
- 後端的 API 端點都已實作（見 [docs/api-status.md](docs/api-status.md)）；GitHub PR／commit 同步（含 webhook）也已完成；目前尚未完成的是檔案上傳到 Storage 與背景工作佇列，見 [docs/architecture.md](docs/architecture.md) 的「尚未實作的設計」

### `doctor.sh`：環境檢查

```bash
./doctor.sh            # 完整檢查（含連到 Supabase 與資料庫）
./doctor.sh --offline  # 只檢查這台電腦本身，不連網路
```

檢查工具版本（Git、Node.js 22 以上、uv；Docker 選用）、腳本的換行符號、`alembic.ini` 的編碼、設定檔欄位有沒有填（**只顯示欄位名稱，不顯示內容**）、
前後端是不是同一個 Supabase 專案、後端程式能不能載入（有沒有被 Windows 的「應用程式控制」擋下）、port 8000／5173 有沒有被占用、
資料庫連得上嗎（應用程式用的連線與遷移用的連線都會測）、資料表遷移是不是最新。
每個問題都會說明原因與修法。只讀取、不修改任何檔案。

## Windows 使用者

| 項目 | 說明 |
|---|---|
| 在哪裡執行 | **Git Bash**（安裝 Git for Windows 就有）最簡單；也可以用 WSL |
| 用 WSL | 專案請 clone 在 WSL 的家目錄（`cd ~ && git clone <repo 網址>`），**不要放在 `/mnt/c/...`**：那裡檔案讀寫很慢，換行符號也容易出問題。WSL 裡要自己裝 Node.js 22 以上（apt 預設的版本通常太舊）與 uv |
| 本機資料庫（選用） | **不需要 Docker Desktop**，WSL 裡的 Docker 就可以：在 WSL 的專案資料夾執行 `docker compose up -d db`，Windows 端連 `127.0.0.1:5433`（已在 `.wslconfig` 設 `networkingMode=mirrored` 的機器上實測；預設模式通常也可以，連不上時 `./doctor.sh` 會說明）。只用雲端 Supabase 時完全不需要 |
| 資料庫位址 | 本機資料庫一律寫 `127.0.0.1`，**不要寫 `localhost`**：Windows 會先試 IPv6（`::1`），每次連線實測多等約 15 秒 |
| 換行符號 | repo 有 `.gitattributes`，檢出的腳本一律是 LF。**如果你在這個設定加入前就 clone 了**，腳本可能還是 CRLF，在 WSL 會出現 `env: 'bash\r': No such file or directory`：`git pull` 後執行 `./doctor.sh`，它會告訴你怎麼修 |
| 繁體中文系統 | Python 的預設編碼是 cp950，而 Alembic 讀 `backend/alembic.ini` 時用的是系統編碼（`PYTHONUTF8=1` 也沒用），所以這個檔案請維持純 ASCII（有測試守著），否則 `alembic upgrade` 會 `UnicodeDecodeError` |

## 日常開發

```bash
git pull          # 先同步 main 的最新內容
./setup.sh        # 有人新增套件或資料表遷移時（會自動 npm install、uv sync、alembic upgrade）
./dev.sh          # 啟動
```

後端有一部分測試需要資料庫（`backend/tests/db`），使用本機 Docker 的 Postgres，**不會連到共用的 Supabase**：

```bash
docker compose up -d     # 本機 Postgres 在 port 5433（Docker Desktop，或 WSL 裡的 Docker 都可以）
```

沒有啟動時這些測試會在幾秒內自動略過；CI 上會使用自己的 Postgres 服務一律執行。

發 PR 前先在本機跑一次 CI 會檢查的項目：

```bash
cd frontend && npm run lint && npm run build
cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest
```

## 常見問題

| 狀況 | 解決方式 |
|---|---|
| 不確定問題在哪 | 執行 `./doctor.sh`（見上方說明） |
| `env: 'bash\r': No such file or directory`、`syntax error near unexpected token $'in\r''` | 腳本是 CRLF（Windows 換行）。`git pull` 後執行 `./doctor.sh`，它會告訴你怎麼修 |
| `UnicodeDecodeError: 'cp950' codec can't decode…`（執行 alembic 時） | `alembic.ini` 含中文註解；已改成 ASCII，`git pull` 即可 |
| `Failed to spawn: uvicorn … An Application Control policy has blocked this file (os error 4551)` | Windows 的「應用程式控制」（Smart App Control 或 WDAC）擋下新建立的未簽章執行檔。`./dev.sh` 已改用 `python -m uvicorn` 避開；其他檔案也被擋時 `./doctor.sh` 會說明，不想更動安全性設定可改在 WSL 開發 |
| 資料庫測試跑很久、像當掉 | 本機資料庫位址要用 `127.0.0.1`；沒有本機資料庫時應該在幾秒內略過，若不是請 `git pull` |
| `permission denied: ./setup.sh` | 執行 `chmod +x setup.sh dev.sh` |
| `uv: command not found` | 安裝後要重新開啟終端機；仍然找不到時，依安裝程式最後的提示把路徑加入 PATH |
| `brew install uv` 跑了很久 | 部分 macOS 版本會從原始碼編譯，改用 `./setup.sh` 或官方安裝程式 `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| 資料庫連線失敗：`tenant/user ... not found` | 連線字串的使用者名稱要是 `postgres.<專案代號>`（Project URL 的子網域），不是專案名稱；到 Connect → Session pooler 重新複製 |
| 前端 port 不是 5173 | 5173 被占用時 Vite 會改用 5174、5175，後端與 Supabase 都已允許這三個 port |
| 前端出現 Network Error | 後端沒有啟動；用 `./dev.sh full` 會一起啟動 |
| GitHub 登入相關錯誤 | 見 [docs/auth.md](docs/auth.md) 的常見問題 |

<details>
<summary>不使用腳本的手動設定</summary>

```bash
# 前端
cd frontend
npm install
cp .env.example .env.local      # 填入 Supabase 設定（只用 mock 模式可以不填）
npm run dev                     # mock 模式；要接後端時在 .env.local 設 VITE_USE_MOCK=false

# 後端（需要先安裝 uv）
cd backend
cp .env.example .env            # 填入 DATABASE_URL（Supabase 要用 port 6543）與 SUPABASE_URL
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

只想用本機資料庫時：見上方[沒有資料庫密碼：使用本機資料庫](#沒有資料庫密碼使用本機資料庫)。

</details>

## 技術選擇

| 項目 | 選擇 |
|---|---|
| 前端 | React 18、TypeScript、Vite、Tailwind CSS、TanStack Query、Zustand |
| 後端 | Python 3.12、FastAPI、SQLAlchemy 2、Alembic、uv |
| 資料庫 | PostgreSQL（雲端使用 Supabase） |
| 登入 | Supabase Auth（GitHub 登入） |
| AI | Anthropic Claude API（預設 `claude-sonnet-5-5`，結構化輸出） |
| 版本與審查 | GitHub Pull Request（見 [DECISIONS.md](DECISIONS.md)） |

完整的架構與原因見 [docs/architecture.md](docs/architecture.md)。

## 協作流程

- 從 `main` 開分支，命名例如 `feat/...`、`fix/...`、`chore/...`
- 完成後發 PR 到 `main`，依 PR 範本填寫，由 code steward 審查
- CI 會自動檢查前端的 lint 與 build、後端的 lint、格式與測試
- 金鑰只放在 `.env`，不要 commit；新增設定時同步更新 `.env.example`

## 相關文件

- [docs/where-to-look.md](docs/where-to-look.md)：除錯與修改時，從症狀找到對應的檔案
- [docs/api-status.md](docs/api-status.md)：每個 API 端點是否已實作、資料來源、是否需要登入
- [DECISIONS.md](DECISIONS.md)：專案決策紀錄
- [CONTRIBUTORS.md](CONTRIBUTORS.md)：成員
- [Problem_Grounding_and_Evaluation_Plan_Draft.md](Problem_Grounding_and_Evaluation_Plan_Draft.md)：問題定義與評估計畫
- [AI_Usage_Guidelines](AI_Usage_Guidelines)：AI 使用規範
