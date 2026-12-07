# 部署到自己的伺服器

這份文件從一台**什麼都還沒裝的 Linux 伺服器**開始，一步步架好正式網站：前端網頁和後端 API 放在同一個網址，main 每次通過 CI 就自動更新。

網站架好之後，照[第 9 步](#9-github-webhook)開啟 GitHub webhook，任務狀態就會隨 push、PR 自動更新。

## 目錄

- [架構](#架構)
- [事前準備](#事前準備)
- [1. 系統基本設定](#1-系統基本設定)
- [2. 安裝 Docker](#2-安裝-docker)
- [3. 放設定檔與密鑰](#3-放設定檔與密鑰)
- [4. 第一次手動部署](#4-第一次手動部署)
- [5. 對外網址：Cloudflare Tunnel](#5-對外網址cloudflare-tunnel)
- [6. 修改 Supabase 與 GitHub App 的網址](#6-修改-supabase-與-github-app-的網址)
- [7. 自動部署：GitHub self-hosted runner](#7-自動部署github-self-hosted-runner)
- [8. 確認整套流程](#8-確認整套流程)
- [9. GitHub webhook](#9-github-webhook)
- [日常維運](#日常維運)
- [疑難排解](#疑難排解)

---

## 架構

```
使用者瀏覽器 ──https──▶ Cloudflare ──Tunnel（伺服器主動連出去，不用開 port）──┐
                                                                                ▼
┌──────────────────────── 伺服器（docker compose，專案名稱 taskline）────────────────────────┐
│  cloudflared（系統服務） ──▶ 127.0.0.1:8080                                                │
│                                   │                                                        │
│                          web 容器（Caddy :80）                                             │
│                           ├─ /api/*  ──▶ backend 容器（FastAPI :8000，不對外）             │
│                           └─ 其他     ──▶ 前端打包好的靜態檔（找不到的路徑回 index.html）  │
│                                                                                            │
│  GitHub Actions runner（系統服務）：main 通過 CI 後執行 deploy/deploy.sh                    │
└────────────────────────────────────────────────────────────────────────────────────────────┘
                                   │
                                   ▼
       雲端 Supabase（資料庫、登入、檔案儲存；和本機開發共用）、Anthropic API、GitHub API
```

| 檔案 | 用途 |
|---|---|
| `docker-compose.prod.yml` | 正式環境的兩個容器：`backend`、`web` |
| `backend/Dockerfile` | 後端映像檔 |
| `deploy/web.Dockerfile` | 打包前端（`VITE_USE_MOCK=false`、`VITE_API_URL=/api`），再交給 Caddy |
| `deploy/Caddyfile` | `/api` 轉給後端；其他路徑提供前端；快取設定 |
| `deploy/deploy.sh` | 建置並啟動，等到 `/api/health` 正常才算成功 |
| `deploy/backend.env.example`、`deploy/frontend.env.example` | 伺服器上設定檔的範本 |
| `.github/workflows/deploy.yml` | main 的 CI 通過後，在伺服器上執行 `deploy/deploy.sh` |

伺服器上 repo 以外的檔案：

```
/srv/taskline/
├── backend.env      後端設定與密鑰（權限 600）
├── frontend.env     前端打包用的公開值
└── github-app.pem   GitHub App 私鑰（權限 600）
```

幾個設計決定：

- **資料庫用團隊共用的雲端 Supabase**，伺服器上不跑資料庫。所以正式網站和大家本機開發看到的是**同一份資料**。
- **部署不會執行資料表遷移（alembic）**。遷移維持團隊現在的做法（`./setup.sh` 或 `uv run alembic upgrade head`）。原因：有人可能在自己的分支先對共用資料庫套用了還沒合併的遷移，這時伺服器用 main 的程式碼執行 `alembic upgrade` 會找不到那個版本而失敗，整次部署就卡住。
- **前後端同一個網址**，前端呼叫 `/api`，所以沒有跨網域（CORS）問題。
- **HTTPS 交給 Cloudflare**，伺服器只聽 `127.0.0.1:8080`，區網和外網都不能直接連。

---

## 事前準備

| 需要 | 說明 |
|---|---|
| 一台 Linux 伺服器 | 以下指令以 Ubuntu 22.04／24.04 為例（Debian 幾乎相同）。建議 2 核心、4 GB 記憶體、20 GB 硬碟以上，前端打包時最吃記憶體 |
| 可以登入伺服器的帳號 | 有 `sudo` 權限，直接操作或 SSH 都可以 |
| 一個網域 | 要加到 Cloudflare（免費方案即可）。沒有網域的話見[第 5 步的替代方案](#沒有網域tailscale-funnel) |
| GitHub repo 的 admin 權限 | 安裝 self-hosted runner 需要；沒有的話請 repo 擁有者操作第 7 步 |
| Supabase 專案的管理權限 | 第 6 步要改登入的網址設定 |
| GitHub App 的管理權限 | 第 6 步要加 Callback URL |
| 密鑰 | 資料庫密碼、`SUPABASE_SERVICE_ROLE_KEY`、`ANTHROPIC_API_KEY`、`GITHUB_CLIENT_SECRET`、GitHub App 的 `.pem`（可以從自己本機的 `backend/.env` 和 pem 檔取得） |

下文的 `taskline.example.com` 請換成你的網址。

---

## 1. 系統基本設定

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y git curl ca-certificates
# 時區設成台灣（日誌時間比較好讀；程式本身用 UTC_OFFSET_HOURS，不受影響）
sudo timedatectl set-timezone Asia/Taipei
```

**用一般帳號，不要用 root 執行後面的步驟。** GitHub runner 預設拒絕用 root 執行。如果只有 root，先建一個帳號：

```bash
sudo adduser deploy
sudo usermod -aG sudo deploy
# 之後用 deploy 登入
```

建議（選用）：如果開了 SSH，改成只允許金鑰登入，並開防火牆。Tunnel 是伺服器主動連出去的，**不需要對外開 80、443**。

```bash
sudo ufw allow OpenSSH
sudo ufw enable
```

---

## 2. 安裝 Docker

用 Docker 官方的安裝腳本，會一起裝好 `docker compose`：

```bash
curl -fsSL https://get.docker.com | sudo sh
# 讓目前的帳號不用 sudo 就能執行 docker
sudo usermod -aG docker $USER
```

**登出再登入**讓群組生效，然後確認：

```bash
docker run --rm hello-world
docker compose version     # 需要 v2.17 以上（docker-compose.prod.yml 用到 additional_contexts）
```

Docker 預設會開機自動啟動（`systemctl is-enabled docker` 應該顯示 `enabled`）。

---

## 3. 放設定檔與密鑰

```bash
sudo mkdir -p /srv/taskline
sudo chown $USER:$USER /srv/taskline
chmod 700 /srv/taskline
```

**3.1 後端設定 `backend.env`**：範本在 repo 的 `deploy/backend.env.example`。可以直接在伺服器上建立：

```bash
nano /srv/taskline/backend.env      # 貼上範本內容，填好每個欄位
chmod 600 /srv/taskline/backend.env
```

要特別注意：

- `CORS_ORIGINS` 填正式網址，例如 `["https://taskline.example.com"]`
- `DATABASE_URL` 和本機 `backend/.env` 的相同，**port 一定要用 6543**
- 值裡如果有 `$`，要用單引號包起來，否則 Docker Compose 會把它當成變數
- 不用填 `APP_ENV` 和 `GITHUB_PRIVATE_KEY_PATH`，`docker-compose.prod.yml` 會設定

**3.2 前端設定 `frontend.env`**：直接複製 `deploy/frontend.env.example` 的內容。這兩個值本來就是公開的，會出現在瀏覽器裡。

```bash
nano /srv/taskline/frontend.env
```

**3.3 GitHub App 私鑰**：從自己的電腦傳上去，在**自己的電腦**執行：

```bash
scp /path/to/github-app.pem deploy@<伺服器 IP>:/srv/taskline/github-app.pem
```

然後在伺服器上設定權限：

```bash
chmod 600 /srv/taskline/github-app.pem
ls -la /srv/taskline      # 應該看到三個檔案
```

> 容器內是用 root 讀取這些檔案，所以權限 600、擁有者是你的帳號也讀得到。

---

## 4. 第一次手動部署

先手動部署一次，確認容器跑得起來，再處理對外網址和自動部署。

```bash
git clone https://github.com/chenni416/Group-14.git ~/taskline-manual
cd ~/taskline-manual
# deploy.yml 等檔案合併進 main 之前，先切到 feat/deploy 分支測試
git checkout feat/deploy        # 合併後改用 main
./deploy/deploy.sh
```

> repo 如果是 private，`git clone` 會要求登入：使用者名稱填 GitHub 帳號，密碼填 [Personal access token](https://github.com/settings/tokens)（只要 repo 的讀取權限）。

第一次要下載映像檔並安裝套件，大約需要 3 到 10 分鐘。成功時最後會顯示：

```
==> 完成：http://127.0.0.1:8080 可以連線
```

確認：

```bash
curl http://127.0.0.1:8080/api/health        # {"status":"ok","env":"production"}
curl -s http://127.0.0.1:8080/ | head -5      # 前端的 HTML
docker compose -p taskline ps                 # backend 是 healthy，web 是 running
```

這時候只有伺服器本機連得到。如果想用自己的電腦先看一下，可以開 SSH 通道：在自己的電腦執行 `ssh -L 8080:127.0.0.1:8080 deploy@<伺服器 IP>`，再開 `http://localhost:8080`。登入要等第 6 步改好網址才會成功。

設定好第 7 步的自動部署之後，`~/taskline-manual` 就可以刪掉了。之後的部署都由 runner 在它自己的目錄執行，容器名稱固定是 `taskline-*`，所以不會跑出兩套。

---

## 5. 對外網址：Cloudflare Tunnel

Tunnel 是伺服器主動連到 Cloudflare 的連線。不需要固定 IP、不用在路由器設定 port forwarding，HTTPS 憑證也由 Cloudflare 處理。

**5.1 把網域加到 Cloudflare**（已經加過就跳過）：Cloudflare 後台 → Add a domain → 照指示到網域註冊商把 nameserver 改成 Cloudflare 給的兩個。生效可能要幾分鐘到幾小時，狀態變成 Active 就好了。

**5.2 建立 Tunnel**（用後台管理，最簡單）：

1. Cloudflare 後台 → **Zero Trust** → Networks → **Tunnels** → Create a tunnel → 選 **Cloudflared**
2. 名稱填 `taskline` → Save
3. 選 **Debian／Ubuntu**、你的 CPU 架構（一般是 64-bit）。畫面會給一段安裝指令，裡面含 token，**整段複製到伺服器上執行**。大致長這樣：
   ```bash
   # 安裝 cloudflared（畫面上的指令為準）
   curl -L --output cloudflared.deb https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
   sudo dpkg -i cloudflared.deb
   # 裝成系統服務（開機自動啟動）
   sudo cloudflared service install <畫面上的 token>
   ```
4. 回到網頁，下方 Connectors 出現 Connected 後按 Next
5. **Public Hostname**：
   - Subdomain：`taskline`；Domain：選你的網域
   - Service：Type 選 `HTTP`，URL 填 `localhost:8080`
   - Save

確認（任何一台電腦都可以）：

```bash
curl https://taskline.example.com/api/health
```

伺服器上看 cloudflared 的狀態：`sudo systemctl status cloudflared`。

> ⚠️ **Cloudflare 的 100 秒限制**：經過 Cloudflare 的請求超過 100 秒沒有回應，就會被切斷並回傳 524 錯誤（免費方案不能調整）。後端的 AI 呼叫逾時是 120 秒（`ANTHROPIC_TIMEOUT_SECONDS`），拆解很多任務時可能會超過。如果實際遇到 524，可以把 `ANTHROPIC_EFFORT` 調低或改用比較快的模型，或改用下面的 Tailscale Funnel。

### 沒有網域：Tailscale Funnel

Tailscale Funnel 會給一個固定的 `https://<機器名稱>.<tailnet>.ts.net` 網址，也沒有 100 秒的限制。

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up                   # 照畫面上的網址登入 Tailscale
sudo tailscale funnel --bg 8080     # 第一次會要求到網頁上開啟 Funnel 功能
tailscale funnel status             # 顯示對外網址
```

之後所有寫 `taskline.example.com` 的地方都改成這個網址。

---

## 6. 修改 Supabase 與 GitHub App 的網址

網址確定後，到兩個後台各加一項。**不用刪掉原本的 localhost**，否則大家本機開發會不能登入。

**Supabase**（登入用）：Supabase 後台 → Authentication → **URL Configuration**

- **Redirect URLs** → Add URL：`https://taskline.example.com/**`
- **Site URL** 是登入的預設回跳網址。正式網站上線後可以改成 `https://taskline.example.com`；前端每次登入都會明確指定回跳網址，所以本機開發不受影響。

**GitHub App**（連結 repo 用）：GitHub → Settings → Developer settings → GitHub Apps → `taskline14` → General

- **Callback URL** → Add Callback URL：`https://taskline.example.com/github/callback`
- 按頁面最下方的 Save changes

確認：開 `https://taskline.example.com`，用 GitHub 登入，登入後應該回到網站，而不是 localhost。再到專案設定試試連結 repo。

---

## 7. 自動部署：GitHub self-hosted runner

runner 是裝在伺服器上的程式。它主動連到 GitHub 等待工作，所以伺服器同樣不用開 port。`.github/workflows/deploy.yml` 只有在「main 被 push 而且 CI 通過」時才會派工作給它，PR 不會在這台機器上執行任何東西。

**7.1 安裝**：GitHub repo → Settings → Actions → **Runners** → New self-hosted runner → 選 **Linux**、**x64**（ARM 主機選 ARM64）。畫面上會有 Download 和 Configure 兩段指令，在伺服器上照著執行，只有 `config.sh` 那一行要**多加 `--labels taskline`**：

```bash
mkdir -p ~/actions-runner && cd ~/actions-runner
# Download：照畫面上的 curl、tar 指令（版本號以畫面為準）
# Configure：
./config.sh --url https://github.com/chenni416/Group-14 --token <畫面上的 token> --labels taskline --name taskline-server --unattended
```

> `deploy.yml` 指定 `runs-on: [self-hosted, taskline]`，所以 label 一定要有 `taskline`。忘了加的話，到 GitHub 的 Runners 頁面點這台 runner，可以手動加 label。

**7.2 裝成系統服務**（開機自動啟動）：

```bash
cd ~/actions-runner
sudo ./svc.sh install $USER
sudo ./svc.sh start
sudo ./svc.sh status        # active (running)
```

runner 用你的帳號執行，這個帳號在第 2 步已經加進 docker 群組。如果是之後才加的，要 `sudo ./svc.sh stop && sudo ./svc.sh start` 才會生效。

回到 GitHub 的 Runners 頁面，應該看到 `taskline-server` 是 **Idle**（綠色）。

**7.3 建議的 repo 設定**：Settings → Actions → General → **Fork pull request workflows from outside collaborators** 選 *Require approval for all outside collaborators*。目前沒有 workflow 會讓 PR 跑在 self-hosted runner 上，這是多一層保險。之後新增或修改 workflow 時，除了 `deploy.yml` 以外都要維持 `runs-on: ubuntu-latest`。

---

## 8. 確認整套流程

`deploy.yml` 合併進 main **之後**才會生效：GitHub 只會從預設分支讀 `workflow_run` 類型的 workflow。

1. 把 `feat/deploy` 合併進 main
2. GitHub → Actions：先看到 **CI** 在跑，通過後 **Deploy** 會自動開始，執行在 `taskline-server` 上
3. Deploy 成功後打開 `https://taskline.example.com`，確認是新版本

之後每次有 PR 合併進 main，網站都會自動更新。CI 失敗時不會部署，網站維持上一版。

手動重新部署：Actions → Deploy → **Run workflow**（分支選 main）。

---

## 9. GitHub webhook

GitHub 在 push、開 PR、審查、CI 完成時通知後端（`POST /api/github/webhook`），後端在背景同步對應專案的任務狀態。流程見 docs/github.md 9.1。

Tunnel 和 Caddy 不用改：`/api/*` 已經會轉給後端。

**9.1 產生 secret**：在伺服器上產生，直接填進設定檔，不用在電腦之間傳。

```bash
openssl rand -hex 32                 # 複製輸出
nano /srv/taskline/backend.env       # 貼在 GITHUB_WEBHOOK_SECRET= 後面
```

這組 secret 不要 commit、不要貼到聊天或 Issue。忘記了就重新產生一組，GitHub 和 `backend.env` 一起更新。

**9.2 GitHub App 設定**：GitHub → Settings → Developer settings → GitHub Apps → `taskline14`

- General → **Webhook**：勾選 Active；Webhook URL 填 `https://taskline.example.com/api/github/webhook`；Secret 填上一步的值；Save changes
- Permissions & events → **Subscribe to events**：勾選 Push、Pull request、Pull request review、Check run。
  這幾個事件需要的權限（Contents、Pull requests、Checks 唯讀）連結 repo 時已經有了。如果有調整權限，repo 擁有者要到 repo 的 Settings → GitHub Apps 接受新權限，事件才會送來

**9.3 讓設定生效**：改了 `backend.env` 要重新部署（Actions → Deploy → Run workflow）。

**9.4 確認**：

1. GitHub App → Advanced → **Recent Deliveries**：儲存 webhook 設定時 GitHub 會送一個 `ping`，回應應該是 202 `{"status":"ignored"}`
2. 在任務 branch（例如 `feat/S221-login`）push 一個 commit：Recent Deliveries 出現 `push`，回應 202 `{"status":"received"}`；看板重新整理後，任務從 To Do 移到 In Progress
3. 開 PR：任務自動送審（In Review）；合併進預設 branch 後變成 Done

| 症狀 | 原因與處理 |
|---|---|
| Recent Deliveries 顯示 401 | 兩邊的 secret 不一樣，或改了 `backend.env` 沒有重新部署 |
| 顯示 503 `WEBHOOK_NOT_CONFIGURED` | `backend.env` 沒有填 `GITHUB_WEBHOOK_SECRET` |
| 顯示 404 | 網址打錯（要有 `/api`），或伺服器還是舊版 |
| 202 但任務沒有動 | 看事件的處理結果：`select event, status, error from github_webhook_events order by received_at desc limit 10;`。`ignored` 表示沒有專案連結這個 repo；`failed` 看 `error`。也要確認 branch 名稱符合規則（`feat/S221-xxx`） |
| 伺服器重啟期間的事件沒處理 | GitHub App 的 webhook 不會自動重送：到 Recent Deliveries 找到那一筆按 **Redeliver** |

---

## 日常維運

以下指令在伺服器上執行。`-p taskline` 是固定的專案名稱，在哪個目錄執行都可以；`--env-file` 只有在需要重新建置時才要加。

| 要做的事 | 指令 |
|---|---|
| 看狀態 | `docker compose -p taskline ps` |
| 看後端日誌 | `docker compose -p taskline logs -f --tail 100 backend` |
| 看網頁伺服器日誌 | `docker compose -p taskline logs -f --tail 100 web` |
| 重新啟動後端 | `docker compose -p taskline restart backend` |
| 改了 `backend.env` | 到 Actions 手動執行 Deploy；或到 repo 目錄執行 `./deploy/deploy.sh`（設定有變時 compose 會重建容器） |
| 改了 `frontend.env` | 同上（會重新打包前端） |
| 暫停網站 | `docker compose -p taskline stop`；恢復：`docker compose -p taskline start` |
| 看 AI 呼叫稽核紀錄 | `docker compose -p taskline exec backend tail -n 5 logs/ai-calls.jsonl` |
| 清掉沒用到的映像檔 | `docker image prune -f`（`deploy.sh` 每次成功後會自動清） |

**退回上一版**：到 Actions → Deploy，找到上一個成功的執行 → **Re-run all jobs**。它會重新部署當時的 commit。

**有新的資料表遷移時**：照團隊原本的做法，合併前或合併後由負責的人對共用資料庫執行 `uv run alembic upgrade head`（`./setup.sh` 也會做）。如果新程式碼需要新的欄位，**先套用遷移、再合併 PR**，網站就不會出現短暫的錯誤。

**重新開機後**：Docker、容器（`restart: unless-stopped`）、cloudflared、runner 都會自己啟動，不用手動處理。

---

## 疑難排解

| 症狀 | 原因與處理 |
|---|---|
| `deploy.sh` 顯示「缺少 /srv/taskline/…」 | 第 3 步的檔案沒放好，或檔名打錯 |
| `permission denied while trying to connect to the Docker daemon` | 帳號不在 docker 群組：`sudo usermod -aG docker $USER` 後重新登入；runner 要重新啟動服務 |
| `additional_contexts` 或 `unknown field` 錯誤 | `docker compose` 太舊，照第 2 步重裝 Docker |
| 前端打包時被 Killed | 記憶體不足。加 swap：`sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile`，再把 `/swapfile none swap sw 0 0` 加進 `/etc/fstab` |
| backend 一直不是 healthy | `docker compose -p taskline logs backend` 看錯誤，通常是 `backend.env` 的欄位填錯 |
| 網址顯示 Cloudflare 502／Bad gateway | Tunnel 連得到伺服器，但伺服器上的服務沒在跑：先 `curl http://127.0.0.1:8080/api/health` 確認 |
| 網址顯示 Cloudflare 524 | 請求超過 100 秒，見第 5 步的說明 |
| 登入後跳回 localhost 或顯示錯誤 | Supabase 的 Redirect URLs 沒加正式網址（第 6 步） |
| 連結 repo 時 GitHub 顯示 redirect_uri 錯誤 | GitHub App 的 Callback URL 沒加正式網址（第 6 步） |
| 頁面打得開，但所有資料都讀不到、顯示 500 | 看後端日誌；常見的是 `DATABASE_URL` 密碼錯誤，或共用資料庫還沒套用最新的遷移 |
| 合併到 main 了但 Deploy 沒有跑 | CI 失敗（不會部署）；或 runner 離線（Runners 頁面顯示 Offline，到伺服器 `sudo ./svc.sh status`）；或 runner 少了 `taskline` label |
| 部署成功但畫面還是舊版 | 瀏覽器快取：重新整理一次。`index.html` 設定為每次都重新確認，正常情況重新整理就會更新 |
