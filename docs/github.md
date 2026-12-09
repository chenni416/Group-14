# GitHub 整合：資料表需求規格

給負責資料表的成員：這份文件列出 **GitHub 登入、專案建立與成員邀請、repo 綁定、讀取專案進度** 需要的所有資料表與欄位。
GitHub 整合的程式會等這些資料表完成後再實作，所以請盡量一次建齊，避免之後補欄位。

- 欄位名稱已依後端慣例使用 snake_case；API 會自動轉成前端使用的 camelCase
- 和其他功能共用的資料表（`members`、`projects`、`tasks`）只列出 GitHub 整合需要的欄位，其他欄位由負責人依 `frontend/src/types` 補上
- 有疑問或想調整的地方，直接在這份文件留言或在 PR 討論

## 實作進度

| 階段 | 內容 | 狀態 |
|---|---|---|
| 1 | 登入建立成員、同步 GitHub 資料、修改顯示名稱 | 完成 |
| 2 | 建立專案、切換目前的專案 | 完成（#22） |
| 2-1 | 新使用者歡迎頁、沒有專案時的空白狀態、建立專案與加入專案頁、刪除專案、移除成員 | 完成（`feat/new-user-welcome`） |
| 2-2 | 成員邀請（邀請碼＋Leader 同意、指定 GitHub 帳號） | 完成，設計見[第 7 節](#7-成員邀請的設計) |
| 3 | 安裝 GitHub App、連結 repo（建立專案時填寫 repo、專案設定重新連結） | 完成（`feat/github-repo-connect`），流程見[第 8 節](#8-連結-repo-的流程) |
| 4 | 同步 PR／審查／CI／commit、PR 合併自動完成任務、進度顯示 | 完成：同步規則（`feat/S111-pr-commit-sync`）、webhook 自動同步（`feat/github-webhook`），流程見[第 9 節](#9-同步-pr-與-commit) |
| 5 | 以實際 repo 端對端測試 | 尚未開始 |

## 目錄

1. [功能流程與資料表的關係](#1-功能流程與資料表的關係)
2. [資料表總覽](#2-資料表總覽)
3. [欄位規格](#3-欄位規格)
4. [共通規則](#4-共通規則)
5. [建立順序與驗收方式](#5-建立順序與驗收方式)
6. [已確認的決定](#6-已確認的決定)
7. [成員邀請的設計](#7-成員邀請的設計)
8. [連結 repo 的流程](#8-連結-repo-的流程)
9. [同步 PR 與 commit](#9-同步-pr-與-commit)

---

## 1. 功能流程與資料表的關係

```
① 使用者以 GitHub 登入（Supabase Auth）
     └─ 第一次登入時建立 members

② 使用者建立專案，成為 Leader
     └─ projects、project_members（role = Leader）

③ Leader 用 GitHub 帳號邀請成員；被邀請的人登入後加入專案
     └─ project_invitations → project_members

④ Leader 連結 repo：安裝 GitHub App → 回到系統 → 選擇 repo
     └─ github_installations；projects 寫入 repo 資訊

⑤ 系統讀取 repo 的 PR、審查、CI、commit，依 branch 名稱對應到任務
     └─ github_pull_requests、github_commits（任務 branch 的 commit）

⑥ PR 合併到預設 branch 時，對應的任務自動改為完成（DONE）
     └─ tasks 寫入完成時間與來源；github_pull_requests 記錄合併資訊

⑦ GitHub 透過 webhook 通知 push、PR、審查、CI 變動，系統自動執行⑤⑥
     └─ github_webhook_events
```

**branch 命名規則**（前端 `lib/planning.ts` 的 `branchName`）：`{prefix}/S{數字}-{slug}`

| branch | 對應任務 |
|---|---|
| `feat/S221-planning-split` | `S-221` |
| `fix/S3011-login-error` | `S-3011` |
| `docs/readme` | 無（標記為未對應任務） |

`prefix` 為 `feat`、`fix`、`test`、`refactor`、`chore` 其中之一。

**PR 合併後自動完成任務**：

- 條件：PR 合併到專案的預設 branch（`projects.github_default_branch`，通常是 `main`），且 PR 已對應到任務
- 結果：任務狀態改為 `DONE`，記錄完成時間、來源（`github_merge`）與觸發的 PR，並通知 Leader 與負責人
- 合併前的審查在 GitHub 上完成（repo 可設定合併前需要審查通過），所以合併即代表審查通過
- 不會自動完成的情況：合併到其他 branch、PR 關閉但沒有合併、任務已經是 `DONE` 或 `DEFERRED`
- 同一個任務有多個 PR 時，第一個合併的 PR 就會完成任務；之後合併的 PR 只更新 PR 狀態
- **完成之後又開出新的 PR → 退回 `IN_REVIEW`**：新的 PR＝開啟中、不是草稿、開啟時間晚於任務的完成時間（完成前就已經開著的 PR 不算；沒有完成時間的舊資料以最後一次合併的時間為準，兩者都沒有就不退回）。若新 PR 在 GitHub 上已被要求修改則退回 `IN_PROGRESS`。退回時清掉完成時間、完成來源與觸發完成的 PR，並通知負責人；新 PR 合併後會再完成一次（燃盡圖的完成時間也以最後一次為準）。第一個 PR 已經處理過，不會重複觸發
- 新 PR 被關閉但沒有合併時，任務停在 `IN_PROGRESS`（不會自動回到 `DONE`；系統內沒有手動改回的按鈕）。只 revert 的 commit 不會改變狀態，要有新的 PR 才會退回

---

## 2. 資料表總覽

| 資料表 | 用途 | 優先順序 | 備註 |
|---|---|---|---|
| `members` | 登入的使用者（一個 GitHub 帳號一筆） | 必要 | 與其他功能共用 |
| `projects` | 專案；包含綁定的 repo | 必要 | 與其他功能共用，GitHub 欄位見下方 |
| `project_members` | 成員與專案的關係、角色與專案內設定 | 必要 | 與其他功能共用 |
| `project_invitations` | 用 GitHub 帳號邀請成員 | 必要 | |
| `github_installations` | GitHub App 安裝紀錄 | 必要 | |
| `github_pull_requests` | PR 狀態快照 | 必要 | |
| `github_commits` | 任務 branch 上的 commit | 必要 | 判斷任務開始開發、在「交付與驗收」列出 |
| `github_branch_checks` | 沒有對應任務的 branch 與 AI 檢查結果 | 選用 | 見 3.10、9.6；成員自己開的 branch 也追蹤得到 |
| `github_webhook_events` | webhook 原始事件 | 必要 | 避免重複處理、記錄處理結果與失敗原因 |
| `tasks` | 任務 | 其他成員負責 | 只需要確認有 `code` 欄位，見 3.9 |

關係圖：

```
members ─┬─< project_members >── projects ──○ github_installations
         ├─< project_invitations >─┘  │
         └─ (installed_by)            ├─< github_pull_requests >──○ tasks
                                      ├─< github_commits
                                      └─< github_branch_checks >──○ tasks（matched_task_id）
github_webhook_events（獨立紀錄，以 installation_id、repo_id 對應）

─<  一對多      ○  可為空的關聯
```

---

## 3. 欄位規格

型別使用 PostgreSQL。`timestamptz` 一律存 UTC；「預設」欄位沒有寫的代表沒有預設值。

### 3.1 `members`：登入的使用者

一個 GitHub 帳號對應一筆，第一次登入時由後端建立，之後每次登入更新 GitHub 帳號名稱、頭像、email。
**專案內的角色、職稱、容量不放這裡**，放在 `project_members`（同一個人在不同專案可能是不同角色）。

**名稱規則**：系統內一律以 GitHub 帳號名稱（`github_login`）作為使用者的 ID 與預設顯示名稱。
使用者可以在設定頁修改顯示名稱，存在 `display_name`；畫面顯示 `display_name`，沒有設定時顯示 `github_login`。
每次登入只會更新 `github_login`，不會覆蓋使用者自己改過的 `display_name`。

| 欄位 | 型別 | 必填 | 預設 | 說明 |
|---|---|---|---|---|
| `id` | uuid | ✓ | `gen_random_uuid()` | 主鍵 |
| `auth_user_id` | uuid | ✓ | | Supabase Auth 的使用者 id（JWT 的 `sub`），**唯一** |
| `github_id` | bigint | ✓ | | GitHub 使用者 id（`user_metadata.provider_id`），**唯一**。帳號改名也不會變，比對以這個為準 |
| `github_login` | text | ✓ | | GitHub 帳號名稱（`user_metadata.user_name`），作為系統內的使用者 ID 與預設顯示名稱；在 GitHub 改名後，下次登入時更新 |
| `display_name` | text | | | 使用者在設定頁自訂的顯示名稱；為空時顯示 `github_login` |
| `email` | text | | | 可能為空 |
| `avatar_url` | text | | | GitHub 頭像網址 |
| `last_login_at` | timestamptz | | | |
| `created_at` | timestamptz | ✓ | `now()` | |
| `updated_at` | timestamptz | ✓ | `now()` | |

索引與約束：
- `UNIQUE (auth_user_id)`、`UNIQUE (github_id)`
- `lower(github_login)` 建索引（邀請時用帳號名稱查詢，不分大小寫）

> 不建議對 Supabase 的 `auth.users` 建外鍵：它在另一個 schema，Alembic 不管理，用唯一欄位對應即可。

### 3.2 `projects`：專案（GitHub 相關欄位）

| 欄位 | 型別 | 必填 | 預設 | 說明 |
|---|---|---|---|---|
| `id` | uuid | ✓ | `gen_random_uuid()` | 主鍵 |
| `name` | text | ✓ | | 專案名稱 |
| `created_by_member_id` | uuid | ✓ | | FK → `members.id`，建立專案的人 |
| `github_link_status` | text | ✓ | `'none'` | repo 連結狀態，見下表 |
| `github_installation_id` | bigint | | | FK → `github_installations.installation_id`，`ON DELETE SET NULL` |
| `github_repo_id` | bigint | | | GitHub repo id，改名或轉移都不會變，**同步資料以這個為準** |
| `github_repo_full_name` | text | | | `owner/name`，例如 `chenni416/Group-14`；改名時由系統更新 |
| `github_repo_url` | text | | | `https://github.com/owner/name` |
| `github_default_branch` | text | | | 例如 `main` |
| `github_repo_private` | boolean | | | |
| `github_linked_by_member_id` | uuid | | | FK → `members.id`，誰連結的 |
| `github_linked_at` | timestamptz | | | |
| `github_last_synced_at` | timestamptz | | | 最後一次成功同步 PR 的時間 |
| `github_sync_error` | text | | | 最後一次同步失敗的原因，成功時清空 |
| `created_at` | timestamptz | ✓ | `now()` | |
| `updated_at` | timestamptz | ✓ | `now()` | |

`github_link_status` 的值（`CHECK` 約束）：

| 值 | 說明 |
|---|---|
| `none` | 尚未連結 |
| `pending` | 已送出安裝請求，等待 repo 擁有者在 GitHub 核准 |
| `linked` | 已連結，可以讀取進度 |
| `revoked` | App 被移除、權限被收回或 repo 被刪除，需要重新連結 |

索引與約束：
- `UNIQUE (github_repo_id)`（`github_repo_id` 不為空時），**一個 repo 只能綁一個專案**，見[第 6 節](#6-已確認的決定)
- `github_installation_id` 建索引（App 被移除時要找出受影響的專案）

> 其他欄位（`goal`、`prefix`、`sprint_length`、`default_policy`、`active_sprint_id` 等）依 `frontend/src/types/project.ts` 由負責人補上。
> 前端的 `Project.repo` 對應 `github_repo_full_name`；`Project.provider` 目前固定為 `GitHub`。

### 3.3 `project_members`：專案成員

對應前端 `Member` 型別中「每個專案不同」的部分。前端看到的 `Member` 由 `members` + `project_members` 組成。

| 欄位 | 型別 | 必填 | 預設 | 說明 |
|---|---|---|---|---|
| `project_id` | uuid | ✓ | | FK → `projects.id`，`ON DELETE CASCADE` |
| `member_id` | uuid | ✓ | | FK → `members.id`，`ON DELETE CASCADE` |
| `role` | text | ✓ | `'Member'` | `Leader` 或 `Member`（`CHECK`） |
| `title` | text | ✓ | `''` | 職稱，例如 Backend Engineer |
| `domain` | text | | | `FE`、`BE`、`AI`、`QA`、`DS`（`CHECK`，可為空） |
| `tags` | text[] | ✓ | `'{}'` | 技能標籤 |
| `capacity` | integer | ✓ | `0` | 每個 Sprint 可承接的 Story Points，`>= 0` |
| `joined_at` | timestamptz | ✓ | `now()` | |

索引與約束：
- 主鍵 `(project_id, member_id)`
- `member_id` 建索引（查詢某人參與的所有專案）

> 每個專案至少要有一位 Leader，由後端在移除成員或變更角色時檢查，不需要用資料庫約束。

### 3.4 `project_invitations`：成員邀請

Leader 用 GitHub 帳號名稱邀請。被邀請的人用 GitHub 登入後，系統比對帳號並讓他接受邀請。

| 欄位 | 型別 | 必填 | 預設 | 說明 |
|---|---|---|---|---|
| `id` | uuid | ✓ | `gen_random_uuid()` | 主鍵 |
| `project_id` | uuid | ✓ | | FK → `projects.id`，`ON DELETE CASCADE` |
| `github_login` | text | ✓ | | 被邀請的 GitHub 帳號名稱，**存小寫**（比對時不分大小寫） |
| `github_id` | bigint | | | 邀請時若能查到 GitHub id 就一起存，比對更準確 |
| `role` | text | ✓ | `'Member'` | 加入後的角色（`Leader` 或 `Member`） |
| `title` | text | ✓ | `''` | 加入後的職稱，可由 Leader 預先填寫 |
| `domain` | text | | | 加入後的領域 |
| `capacity` | integer | ✓ | `0` | 加入後的容量 |
| `status` | text | ✓ | `'pending'` | `pending`、`accepted`、`declined`、`revoked`（`CHECK`） |
| `invited_by_member_id` | uuid | ✓ | | FK → `members.id` |
| `accepted_by_member_id` | uuid | | | FK → `members.id`，實際接受的人 |
| `created_at` | timestamptz | ✓ | `now()` | |
| `responded_at` | timestamptz | | | 接受、拒絕或撤銷的時間 |

索引與約束：
- `UNIQUE (project_id, github_login)` 限定 `status = 'pending'`（部分唯一索引），同一個帳號不能重複邀請
- `github_login` 建索引（登入時查詢自己有沒有待接受的邀請）

### 3.5 `github_installations`：GitHub App 安裝紀錄

Leader 把 GitHub App 安裝到帳號或組織時建立。一個安裝可以授權多個 repo，也可以被多個專案使用。

| 欄位 | 型別 | 必填 | 預設 | 說明 |
|---|---|---|---|---|
| `installation_id` | bigint | ✓ | | 主鍵，GitHub 提供的安裝 id |
| `account_id` | bigint | ✓ | | 安裝到的 GitHub 帳號或組織 id |
| `account_login` | text | ✓ | | 帳號或組織名稱，例如 `chenni416` |
| `account_type` | text | ✓ | | `User` 或 `Organization`（`CHECK`） |
| `account_avatar_url` | text | | | |
| `repository_selection` | text | ✓ | | `all`（全部 repo）或 `selected`（指定 repo）（`CHECK`） |
| `status` | text | ✓ | `'active'` | `active`、`suspended`、`deleted`（`CHECK`） |
| `installed_by_member_id` | uuid | | | FK → `members.id`，`ON DELETE SET NULL`；透過核准請求安裝時可能不是系統內的成員 |
| `suspended_at` | timestamptz | | | |
| `deleted_at` | timestamptz | | | App 被移除時記錄，不刪除資料列 |
| `created_at` | timestamptz | ✓ | `now()` | |
| `updated_at` | timestamptz | ✓ | `now()` | |

索引：`account_id`。

> 不需要存 installation token：token 一小時就會過期，由後端用 private key 隨時換新的，只放在記憶體。
> 已授權的 repo 清單也不存：需要時即時向 GitHub 查詢。

### 3.6 `github_pull_requests`：PR 狀態快照

同步時寫入或更新（以 `github_id` 為準 upsert），畫面顯示進度時讀這張表，不用每次呼叫 GitHub。
對應前端 `Task.pr`（`frontend/src/types/task.ts` 的 `PullRequest`）。

| 欄位 | 型別 | 必填 | 預設 | 說明 |
|---|---|---|---|---|
| `id` | uuid | ✓ | `gen_random_uuid()` | 主鍵 |
| `project_id` | uuid | ✓ | | FK → `projects.id`，`ON DELETE CASCADE` |
| `github_id` | bigint | ✓ | | GitHub 的 PR id，**唯一** |
| `repo_id` | bigint | ✓ | | 所屬 repo 的 GitHub id |
| `number` | integer | ✓ | | PR 編號，例如 `#33` |
| `title` | text | ✓ | | |
| `body` | text | ✓ | `''` | PR 說明；AI 驗收檢查當作 PR 摘要 |
| `url` | text | ✓ | | PR 網址 |
| `author_login` | text | ✓ | | 開 PR 的人 |
| `author_github_id` | bigint | | | 開 PR 的人的 GitHub id，用來對應 `members.github_id` |
| `head_branch` | text | ✓ | | 來源 branch，例如 `feat/S221-planning-split` |
| `base_branch` | text | ✓ | | 目標 branch，例如 `main` |
| `head_sha` | text | ✓ | | 最新 commit，用來查 CI 結果 |
| `state` | text | ✓ | | `open`、`closed`、`merged`（`CHECK`） |
| `draft` | boolean | ✓ | `false` | 是否為草稿 PR |
| `review_state` | text | ✓ | `'none'` | `none`、`approved`、`changes_requested`、`commented`（`CHECK`），取每位審查者最新的結果彙整 |
| `requested_reviewers` | text[] | ✓ | `'{}'` | 被要求審查的 GitHub 帳號 |
| `checks_state` | text | ✓ | `'none'` | CI 結果：`none`、`pending`、`passed`、`failed`（`CHECK`），對應前端 `PullRequest.tests` |
| `changed_files` | integer | ✓ | `0` | |
| `changed_file_paths` | text[] | ✓ | `'{}'` | 變更的檔案路徑；AI 驗收檢查用 |
| `additions` | integer | ✓ | `0` | |
| `deletions` | integer | ✓ | `0` | |
| `task_code` | text | | | 從 `head_branch` 解析出的任務編號，例如 `S-221`；解析不到時為空 |
| `task_id` | uuid | | | FK → `tasks.id`，`ON DELETE SET NULL`；任務表完成後由後端依 `task_code` 對應 |
| `opened_at` | timestamptz | ✓ | | PR 建立時間 |
| `merged_at` | timestamptz | | | |
| `merged_by_login` | text | | | 按下合併的 GitHub 帳號 |
| `merged_by_github_id` | bigint | | | 對應 `members.github_id` |
| `merge_commit_sha` | text | | | 合併產生的 commit |
| `completed_task` | boolean | ✓ | `false` | 這個 PR 的合併是否觸發了任務自動完成；避免同一事件重複處理 |
| `closed_at` | timestamptz | | | |
| `github_updated_at` | timestamptz | ✓ | | GitHub 上的最後更新時間，用來判斷要不要更新 |
| `synced_at` | timestamptz | ✓ | `now()` | 最後一次寫入這筆資料的時間 |

索引與約束：
- `UNIQUE (github_id)`、`UNIQUE (repo_id, number)`
- `(project_id, state)`：畫面依狀態分類
- `(project_id, task_code)`：依任務查詢 PR
- `task_id`

### 3.7 `github_commits`：任務 branch 上的 commit

同步時讀取每個任務 branch 相對於預設 branch 多出的 commit（GitHub compare `{預設 branch}...{任務 branch}`），
不會把預設 branch 的歷史一起帶進來。用途：任務在 `TODO` 時偵測到 commit 就改為 `IN_PROGRESS`；「交付與驗收」列出這個 branch 的 commit。

| 欄位 | 型別 | 必填 | 預設 | 說明 |
|---|---|---|---|---|
| `id` | uuid | ✓ | `gen_random_uuid()` | 主鍵 |
| `project_id` | uuid | ✓ | | FK → `projects.id`，`ON DELETE CASCADE` |
| `repo_id` | bigint | ✓ | | |
| `sha` | text | ✓ | | commit SHA |
| `branch` | text | ✓ | | 任務 branch，例如 `feat/S221-planning-split` |
| `message` | text | ✓ | | commit 訊息第一行 |
| `author_login` | text | | | GitHub 帳號；作者沒有綁定 GitHub 時為空 |
| `author_name` | text | ✓ | | git 設定的作者名稱 |
| `author_github_id` | bigint | | | 對應 `members.github_id` |
| `url` | text | ✓ | | |
| `pull_request_number` | integer | | | 由 PR 合併產生時記錄 |
| `task_code` | text | | | 從 branch 名稱解析的任務編號 |
| `task_id` | uuid | | | FK → `tasks.id`，`ON DELETE CASCADE` |
| `committed_at` | timestamptz | ✓ | | |
| `synced_at` | timestamptz | ✓ | `now()` | |

索引與約束：
- `UNIQUE (repo_id, branch, sha)`：同一個 commit 可能出現在多個任務 branch
- `(project_id, committed_at DESC)`
- `(task_id, committed_at DESC)`

### 3.8 `github_webhook_events`：webhook 原始事件

GitHub 每次通知都先寫入這張表再處理：可以用 `delivery_id` 避免重複處理，也方便除錯與重新處理。處理流程見 [9.1](#91-觸發方式)。

| 欄位 | 型別 | 必填 | 預設 | 說明 |
|---|---|---|---|---|
| `delivery_id` | text | ✓ | | 主鍵，`X-GitHub-Delivery` 標頭 |
| `event` | text | ✓ | | `X-GitHub-Event`，例如 `pull_request` |
| `action` | text | | | payload 的 `action`，例如 `opened`、`closed` |
| `installation_id` | bigint | | | |
| `repo_id` | bigint | | | |
| `payload` | jsonb | ✓ | | 完整內容 |
| `status` | text | ✓ | `'received'` | `received`、`processed`、`ignored`、`failed`（`CHECK`） |
| `error` | text | | | 處理失敗的原因 |
| `received_at` | timestamptz | ✓ | `now()` | |
| `processed_at` | timestamptz | | | |

索引：`received_at`、`(status, received_at)`。預計保留 30 天，之後由排程刪除（排程尚未實作）。

### 3.10 `github_branch_checks`：沒有對應任務的 branch 與 AI 檢查結果

規格與流程見 9.6。每個 branch 一筆（`UNIQUE (repo_id, branch)`），同步第一次看到時建立。

| 欄位 | 型別 | 必填 | 預設 | 說明 |
|---|---|---|---|---|
| `id` | uuid | ✓ | `gen_random_uuid()` | 主鍵 |
| `project_id` | uuid | ✓ | | → `projects.id`（CASCADE） |
| `repo_id` | bigint | ✓ | | GitHub repo id |
| `branch` | text | ✓ | | branch 名稱，例如 `feat/login-page` |
| `head_sha` | text | ✓ | | 發現（或最近一次檢查）時 branch 最新的 commit |
| `author_login` | text | | | branch 作者的 GitHub 帳號：PR 作者，沒有 PR 時取 commit 最多的作者 |
| `author_member_id` | uuid | | | 對應到的專案成員；找不到時為空；→ `members.id`（SET NULL） |
| `pr_number`、`pr_title` | integer、text | | | 這個 branch 的 PR（沒有就空） |
| `status` | text | ✓ | `pending` | `pending`、`linked`、`criteria_added`、`conflict`、`needs_attention`、`unassigned`、`failed`、`unclear`、`task_created`（CHECK） |
| `matched_task_id` | uuid | | | `linked` 對應的任務、`criteria_added` 加了條件的任務、`task_created` 新建立的任務；→ `tasks.id`（SET NULL） |
| `added_criteria` | jsonb | ✓ | `[]` | 這次加進任務的驗收條件（`task_created` 是新任務的驗收條件） |
| `conflict_task_ids` | jsonb | ✓ | `[]` | 衝突或重複的任務編號（例如 `S-221`） |
| `ai_verdict` | text | | | AI 原本的判斷；`status` 是程式依規則處理後的結果，兩者可以不同（例如 AI 說 `same_as_task`，但那是別人的任務 → `needs_attention`） |
| `reason` | text | ✓ | `''` | 給成員看的說明 |
| `attempts` | integer | ✓ | `0` | AI 呼叫失敗的次數（自動重試上限 3） |
| `checked_at` | timestamptz | | | 最近一次處理的時間 |
| `created_at` | timestamptz | ✓ | `now()` | |

索引：`(project_id, created_at DESC)`。

### 3.9 `tasks`（其他成員負責）

GitHub 整合只需要確認任務表有以下欄位，用來把 PR 對應到任務：

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | uuid | 主鍵，`github_pull_requests.task_id` 會參照 |
| `project_id` | uuid | 所屬專案 |
| `code` | text | 任務編號，例如 `S-221`；**同一個專案內唯一**（`UNIQUE (project_id, code)`） |
| `branch` | text | 規劃時產生的 branch 名稱，例如 `feat/S221-planning-split` |
| `state` | text | 任務狀態（`TODO`、`IN_PROGRESS`、`IN_REVIEW`、`DONE` 等，見 `frontend/src/types/task.ts`）；PR 合併時改為 `DONE` |
| `completed_at` | timestamptz | 完成時間；可為空 |
| `completion_source` | text | 完成的方式：`review`（系統內審查通過）或 `github_merge`（PR 合併自動完成）（`CHECK`，可為空） |
| `completed_by_pull_request_id` | uuid | FK → `github_pull_requests.id`，`ON DELETE SET NULL`；自動完成時是哪個 PR 觸發的 |

前端 `Task.pr` 會由「這個任務最新的一筆 `github_pull_requests`」組成，不需要在任務表另外存 PR 欄位。

> `tasks.completed_by_pull_request_id` 與 `github_pull_requests.task_id` 互相參照，建立時先建兩張表，再用另一個遷移加上其中一邊的外鍵。

---

## 4. 共通規則

1. **只用 Alembic 建立與修改**：在 `backend/app/models/` 定義資料表，用 `uv run alembic revision --autogenerate` 產生遷移檔；不要在 Supabase 後台手動建表或改欄位
2. **每張表都啟用 RLS 且不建立 policy**：遷移檔加上 `ALTER TABLE ... ENABLE ROW LEVEL SECURITY`。後端以資料表擁有者連線，不受影響；前端的 publishable key 則完全讀不到這些表
3. **列舉值用 `text` + `CHECK` 約束**，不用 PostgreSQL enum：之後新增值只需要改約束，遷移比較簡單
4. **時間一律 `timestamptz`**，`updated_at` 由後端在更新時寫入
5. **GitHub 的 id 一律存 `bigint`**：GitHub 的 id 會超過 `integer` 範圍
6. **GitHub 的 id 是比對依據**，帳號名稱、repo 名稱都可能被改名，只作為顯示用
7. **外鍵刪除行為**依各表說明：專案刪除時，成員關係、邀請、PR、commit 一起刪除；成員刪除時，紀錄類欄位設為空

---

## 5. 建立順序與驗收方式

**建議的遷移順序**（後面的表會參照前面的表）：

1. `members`
2. `github_installations`
3. `projects`
4. `project_members`、`project_invitations`
5. `github_pull_requests`（`task_id` 外鍵可等 `tasks` 建好後再加）
6. `github_commits`、`github_webhook_events`

**完成後請確認**：

- [ ] `uv run alembic upgrade head` 可以在乾淨的資料庫從頭建立所有表
- [ ] `uv run alembic downgrade base` 可以完整還原
- [ ] 每張表都已啟用 RLS（Supabase 後台 Table Editor 顯示 RLS enabled）
- [ ] 所有唯一約束與索引都已建立（特別是 `members.github_id`、`projects.github_repo_id`、`github_pull_requests.github_id`）
- [ ] `backend/app/models/` 有對應的 SQLAlchemy model，並在 `app/models/__init__.py` 匯入
- [ ] 更新 `docs/api.md` 或在 PR 說明列出新增的資料表

完成後通知負責 GitHub 整合的成員，開始實作登入建立成員、專案建立與邀請、repo 綁定與進度同步。

---

## 6. 已確認的決定

以下決定已確認：

| 問題 | 決定 | 影響的欄位 |
|---|---|---|
| 一個 repo 可以綁到多個專案嗎？ | **不行**，一個 repo 只對應一個專案，避免同一個 PR 出現在多個專案 | `projects.github_repo_id` 的唯一約束 |
| 一個專案可以綁多個 repo 嗎？ | **第一版不行**，之後需要時再拆出 `project_repositories` 表 | `projects` 上的 repo 欄位 |
| 邀請用什麼比對？ | **GitHub 帳號名稱**（存小寫），能查到 GitHub id 時一併比對 | `project_invitations.github_login`、`github_id` |
| PR 合併後要自動把任務改成完成嗎？ | **要**，合併到預設 branch 即自動完成（規則見[第 1 節](#1-功能流程與資料表的關係)） | `tasks.completed_at`、`completion_source`、`completed_by_pull_request_id`；`github_pull_requests` 的合併欄位 |
| 使用者名稱怎麼決定？ | 以 **GitHub 帳號名稱**作為使用者 ID 與預設名稱，可在設定頁修改顯示名稱 | `members.github_login`、`display_name` |
| commit 要存資料庫嗎？ | **要**，存任務 branch 的 commit（不存預設 branch 的歷史），同步時寫入 | `github_commits` |

---

## 7. 成員邀請的設計

已確認提供兩種方式，在下一個分支（`feat/project-invitations`）實作。被邀請的人都在「建立或加入專案」頁（`/projects/new?mode=join`）加入。

### 7.1 指定 GitHub 帳號

1. Leader 在團隊頁輸入對方的 GitHub 帳號，系統向 GitHub 確認帳號存在並顯示頭像；可預先設定角色、職稱、領域、容量
2. 建立邀請後產生**邀請連結**，Leader 自行貼到 LINE、Discord 等（不寄信）
3. 對方點連結並以 GitHub 登入後看到確認頁（誰邀請、哪個專案、什麼角色），按接受即加入；也可以拒絕
4. **只有被邀請的 GitHub 帳號能接受**，連結外流也無法使用；對方沒點連結時，直接登入也會在加入頁看到邀請
5. Leader 可以看到邀請狀態並撤銷

使用現有的 `project_invitations` 資料表（3.4），不需要新增欄位。

### 7.2 邀請碼＋Leader 同意

1. Leader 產生專案的邀請碼（例如 `TL-7K2QX9`），可以設定有效期限、重新產生或停用
2. 任何人登入後在加入頁輸入邀請碼，送出加入申請
3. Leader 在團隊頁看到待審核的申請，同意後對方才加入專案；也可以拒絕
4. 邀請碼外流時，未經 Leader 同意也無法加入

**需要新增的資料表**（請負責資料表的成員建立）：

`project_join_codes`：專案邀請碼

| 欄位 | 型別 | 必填 | 預設 | 說明 |
|---|---|---|---|---|
| `id` | uuid | ✓ | `gen_random_uuid()` | 主鍵 |
| `project_id` | uuid | ✓ | | FK → `projects.id`，`ON DELETE CASCADE` |
| `code` | text | ✓ | | 邀請碼，**唯一**；不分大小寫比對（存大寫） |
| `role` | text | ✓ | `'Member'` | 經同意加入後的角色（`CHECK`：`Leader`、`Member`） |
| `expires_at` | timestamptz | | | 為空表示不會過期 |
| `revoked_at` | timestamptz | | | 停用時間；停用後不能再申請 |
| `created_by_member_id` | uuid | ✓ | | FK → `members.id` |
| `created_at` | timestamptz | ✓ | `now()` | |

索引：`UNIQUE (code)`；`project_id`。同一個專案同時只會有一組有效的邀請碼，由後端在產生新碼時停用舊碼。

`project_join_requests`：用邀請碼送出的加入申請

| 欄位 | 型別 | 必填 | 預設 | 說明 |
|---|---|---|---|---|
| `id` | uuid | ✓ | `gen_random_uuid()` | 主鍵 |
| `project_id` | uuid | ✓ | | FK → `projects.id`，`ON DELETE CASCADE` |
| `join_code_id` | uuid | | | FK → `project_join_codes.id`，`ON DELETE SET NULL`；用哪組邀請碼申請的 |
| `member_id` | uuid | ✓ | | FK → `members.id`，`ON DELETE CASCADE`；申請的人 |
| `status` | text | ✓ | `'pending'` | `pending`、`approved`、`rejected`、`cancelled`（`CHECK`） |
| `decided_by_member_id` | uuid | | | FK → `members.id`，`ON DELETE SET NULL`；同意或拒絕的 Leader |
| `created_at` | timestamptz | ✓ | `now()` | |
| `decided_at` | timestamptz | | | |

索引與約束：`UNIQUE (project_id, member_id)` 限定 `status = 'pending'`（部分唯一索引），同一個人對同一個專案只能有一筆待審核的申請；`(project_id, status)`。

兩張表都要啟用 RLS（[第 4 節](#4-共通規則)）。

---

## 8. 連結 repo 的流程

### 8.1 使用者操作

1. **建立專案**：選擇「整合 GitHub」時必須填寫 repo（`https://github.com/owner/repo` 或 `owner/repo`）；選擇「不整合」時可以不填
2. 按「建立專案並連結 GitHub」→ 前往 GitHub 安裝 Taskline App，勾選該 repo
3. 回到 `/github/callback`，結果有三種：
   - **已連結**：回到專案設定第二步（從專案設定發起時回到基本資訊）
   - **等待核准**：不是 repo 擁有者時 GitHub 只送出安裝請求；擁有者核准後，在專案設定的基本資訊按「重新連結」
   - **選擇 repo**：安裝沒有包含填寫的 repo 時，從已授權的 repo 中選擇，或重新安裝並勾選
4. 之後可以在**專案設定 → 基本資訊**查看狀態、重新連結或解除連結

### 8.2 安全檢查（`backend/app/services/github_link.py`）

- 安裝網址帶有簽章的 `state`（專案、發起的 Leader、30 分鐘期限），回呼時驗證，不能偽造或拿去綁別的專案
- 用安裝時取得的使用者授權查詢「登入者可以存取的安裝」，確認 `installation_id` 不是貼上別人的
- 只有 Leader、且專案開啟 Git 整合時才能連結；一個 repo 只能綁一個專案

### 8.3 GitHub App 需要的設定

在 GitHub App 設定頁確認：

| 項目 | 設定 |
|---|---|
| Callback URL | `http://localhost:5173/github/callback`（5174、5175 也加入；部署後加上正式網址） |
| Request user authorization (OAuth) during installation | 勾選 |
| Webhook | Active；URL `https://<正式網址>/api/github/webhook`；Secret 與後端 `GITHUB_WEBHOOK_SECRET` 相同（見 docs/deploy.md 第 9 步） |
| Repository permissions | Contents、Metadata、Pull requests、Checks、Commit statuses 皆為 Read-only |
| Where can this GitHub App be installed | Any account |

後端需要 `backend/.env` 的 `GITHUB_APP_ID`、`GITHUB_APP_SLUG`、`GITHUB_CLIENT_ID`、`GITHUB_CLIENT_SECRET`、`GITHUB_PRIVATE_KEY_PATH`（`./setup.sh` 的 GitHub 整合步驟會詢問）。

---

## 9. 同步 PR 與 commit

程式：`backend/app/services/github_sync.py`（流程與規則）、`backend/app/integrations/github/client.py`（GitHub API）、
`backend/app/integrations/github/branch.py`（branch → 任務編號）。

### 9.1 觸發方式

平常由 **webhook** 自動同步；畫面上沒有同步按鈕。

程式：`backend/app/api/routes/github.py`（`POST /api/github/webhook`）、`backend/app/services/github_webhook.py`（記錄與處理）、
`backend/app/integrations/github/webhook.py`（簽章驗證）。

1. **接收**：以 `GITHUB_WEBHOOK_SECRET` 驗證 `X-Hub-Signature-256`，接著寫入 `github_webhook_events`，然後回 202

   | 情況 | 回應 | 事件狀態 |
   |---|---|---|
   | `push`、`pull_request`、`pull_request_review`、`check_run` | 202 `{"status":"received"}` | `received`，在背景處理 |
   | 其他事件（例如設定 webhook 時的 `ping`） | 202 `{"status":"ignored"}` | `ignored` |
   | 同一個 `X-GitHub-Delivery` 再送一次（Redeliver） | 202 `{"status":"duplicate"}` | 不變 |
   | 簽章錯誤或缺少 | 401 `INVALID_SIGNATURE` | 不寫入 |
   | 後端沒有設定 secret | 503 `WEBHOOK_NOT_CONFIGURED` | 不寫入 |
   | 內容不是 JSON 物件 | 400 `INVALID_PAYLOAD` | 不寫入 |

2. **處理**（回應之後在背景進行，因為 GitHub 等超過 10 秒就會當作失敗）
   - 以事件的 `installation.id` 與 `repository.id` 找出已連結的專案（Git 整合開啟、`github_link_status = linked`）
   - 每個專案執行一次**完整同步**（`github_sync.sync_project`，規則見 9.2、9.3）。同步可以重複執行、結果不變，
     所以不依事件種類分別處理；專案的鎖讓同一專案的事件依序進行
   - 結果寫回事件：全部成功 → `processed`；沒有對應的專案 → `ignored`；同步失敗 → `failed`，原因寫在 `error`，該專案的變更不寫入
   - 有任務的 PR 出現新 commit 時，接著重新判定驗收條件（9.5）

**補救**：`POST /api/github/sync` 保留在 API（專案成員都可以呼叫，畫面上沒有入口），和 webhook 執行同一套同步。適用情況：
- 伺服器重新部署或停機時漏掉的事件。GitHub App 的 webhook 不會自動重送，也可以到 GitHub App → Advanced → Recent Deliveries 找到那一筆按 **Redeliver**
- webhook 啟用前就存在的 PR（之後 repo 有任何新事件時也會一起同步）
- 本機開發：GitHub 只能送到正式網址，本機收不到 webhook

查詢最近失敗的事件：`select delivery_id, event, error, received_at from github_webhook_events where status = 'failed' order by received_at desc limit 20;`

### 9.2 讀取內容

| 資料 | GitHub API | 寫入 | 說明 |
|---|---|---|---|
| branch | `GET /repos/{repo}/branches` | — | 依命名規則對應任務；不符合規則或預設 branch 略過 |
| commit | `GET /repos/{repo}/compare/{預設 branch}...{任務 branch}` | `github_commits` | 只取 branch 自己的 commit；branch 最新 commit 已記錄過就不再呼叫；force push 後不在 branch 上的 commit 移除 |
| PR | `GET /repos/{repo}/pulls?state=all` | `github_pull_requests` | 全部寫入；`closed` 再依 `merged_at` 區分 `merged` |
| PR 細節 | `pulls/{n}`、`pulls/{n}/files`、`pulls/{n}/reviews`、`commits/{sha}/check-runs` | 同上 | 只讀取對應到任務、且 GitHub 上有更新（或 CI 還在執行）的 PR |

### 9.3 任務狀態規則

任務的 `TODO`／`IN_PROGRESS`／`IN_REVIEW`／`DONE` **完全由 GitHub 決定**：每次同步（按鈕或 webhook，同一個函式 `derive_state`）依 branch 與 PR 重新計算，可以往前也可以往回。
看板上沒有「開始開發」「送審」「認領審查」「核准」「要求修改」「補審查」按鈕，也沒有對應的 API；Active Board 只顯示結果，審查在 GitHub 上進行。
只處理看板上的任務（`TODO`、`IN_PROGRESS`、`IN_REVIEW`），規劃中、已延後的任務不動；已完成的任務只有「完成之後又開出新的 PR」時才會退回（見下表第一列之後的說明）。

| 條件（由上往下，第一條符合的） | 結果 |
|---|---|
| PR 合併到預設 branch，且這個 PR 還沒有觸發過完成 | → `DONE`；`completion_source = github_merge`、`completed_by_pull_request_id`；通知負責人。完成後除非又開出新的 PR，否則不再變動 |
| 有未關閉、不是草稿的 PR，且 GitHub 上的審查結果是「要求修改」（`changes_requested`） | → `IN_PROGRESS`；通知負責人 |
| 有未關閉、不是草稿的 PR | → `IN_REVIEW`；通知負責人（CI 沒過時另外提醒） |
| 有草稿 PR、被關閉沒合併的 PR、合併到其他 branch 的 PR，或任務 branch 上有 commit | → `IN_PROGRESS` |
| 什麼都沒有 | → `TODO` |

說明：
- 修改後審查者再核准（或新的審查沒有要求修改），下次同步會回到 `IN_REVIEW`；PR 被關閉會回到 `IN_PROGRESS`
- 有 PR 時，交付內容（`tasks.delivery`）依 PR 自動填入並跟著更新（PR 連結、CI 結果），AI 驗收檢查與畫面都用它
- 不再依 Review 策略（Leader／公共池／指定成員）通知看板審查者；`reviewer_member_id`、`approvals`、`claimed_at` 等欄位保留在資料表，但不再使用

### 9.6 新 branch 的 AI 檢查

branch 與任務的對應原本只看名稱（`feat/S221-xxx` → `S-221`），成員自己開的 branch（例如 `feat/login-page`）會被忽略。現在**不必先開任務、也不必改 branch 名稱**：

**對應**：`tasks.branch` 先查（任務明確記錄的 branch），查不到再用名稱格式。所以任務記錄了 `feat/login-page` 之後，這個 branch 的 commit、PR 與狀態推導（9.3）都照常運作；GitHub 上的 branch 名稱從不被修改。

**發現**：同步（手動按鈕與 webhook 共用 `github_sync.sync_project`）看到沒有對應任務的 branch（不含預設 branch 與 `dependabot/`、`renovate/` 開頭的機器人 branch），每個記一筆 `pending`（`github_branch_checks`，回應的 `newBranches` 列出這次新發現的）。同步結束後在**背景**請 AI 檢查（`services/branch_check.py`）。

**AI 判斷**（`prompts/branch_match.md`）：輸入 branch 名稱、PR 標題與說明、commit 訊息、變更的檔案路徑（同一次 compare 讀取），加上作者自己在進行中 Sprint 的任務，以及其他成員任務的精簡清單。輸出四選一：

| 判斷 | 意思 |
|---|---|
| `same_as_task` | 這個 branch 做的就是某個既有任務的工作 |
| `new_scope` | 不在任何任務內容裡，是新增的範圍（附 1–3 條建議的驗收條件與最相關的任務） |
| `conflict` | 和別人的任務重複或衝突 |
| `unclear` | 無法判斷 |

**AI 的輸出不被信任，實際做什麼由程式的規則決定**（`branch_check.apply_verdict`）。作者＝GitHub 帳號（不分大小寫）對得上的專案成員；**只會修改作者自己的任務，絕不修改別人的任務**：

| 判斷 | 條件 | 結果（`status`） |
|---|---|---|
| `same_as_task` | 作者自己的任務，而且 GitHub 上還沒有任何 branch／PR 在追蹤它 | 把任務的 `branch` 設成這個 branch（`linked`） |
| `same_as_task` | 別人的任務，或任務已經有別的 branch／PR | 不修改，通知負責人與作者（`needs_attention`） |
| `same_as_task`、`new_scope` | 找不到作者對應的成員，或（new_scope）作者在進行中 Sprint 沒有任務 | 不修改（`unassigned`） |
| `new_scope` | 作者有自己的任務 | 新條件加到最相關的**作者自己的**任務（`criteria_added`），經由驗收條件修改紀錄留下來源（原因以「[AI 分支檢查]」開頭），並標示「AI 新增」（`Task.aiAddedCriteria`、`task_acceptance_items.ai_added`）；每個 branch 最多 3 條，去掉已有或重複的，總數不超過 12 條 |
| `conflict` | 指到的任務存在 | 不修改，通知那些任務的負責人與作者（`conflict`） |
| 任何判斷 | 任務編號不在進行中的 Sprint、AI 輸出不合規定 | 不採用（`unclear`） |

**費用控制**：每個 branch **只自動檢查一次**；每次同步最多檢查 3 個 branch（其餘下次）；沒有 commit 的新 branch 先不檢查（記下檢查時間，輪到別的 branch）；最後一個 commit 超過 30 天的舊 branch 直接記為 `unclear`、不呼叫 AI。AI 呼叫期間不持有專案的鎖與資料庫連線（和 9.5 相同）。AI 失敗記為 `failed`（`attempts` 加 1），之後的同步最多自動重試 3 次，不影響同步本身。成員隨時可以按「重新檢查」。

**API**（專案成員都可以用）：

| 端點 | 說明 |
|---|---|
| `GET /api/github/branch-checks` | 目前專案的 branch 檢查，新的在前（示範資料與沒有連結 GitHub 時回傳 `[]`） |
| `POST /api/github/branch-checks/{id}/recheck` | 請 AI 重新檢查這個 branch，規則與第一次相同，回傳更新後的紀錄；不是這個專案的 id 回 404；已經建立任務（`task_created`）的不會再檢查 |
| `POST /api/github/branch-checks/{id}/create-task` | 依這個 branch 建立任務（見 9.7）；回傳 `{task, check, overlaps, usedFallback}` |

`BranchCheck`：`{id, branch, branchUrl, authorLogin, authorMemberId, prNumber, prTitle, status, matchedTaskId, addedCriteria, conflictTaskIds, reason, checkedAt, createdAt}`。

**限制**：`linked` 之後，這個 branch 的 commit 與 PR 要等**下一次同步**才會讀進來；AI 的判斷來自 commit 訊息、PR 說明與檔案路徑，不讀程式碼內容；第一次部署時，repo 裡原本就有的舊 branch 也會被記錄，但最後 commit 超過 30 天的不會花費 AI。

### 9.7 手動新增任務與新 branch 的結合

手動新增任務（Active Board 的「新增任務」，`sprints.addTask`）與 9.6 的新 branch 檢查配合：成員實際開的 branch 名稱常常和系統產生的不同，這三件事讓兩邊接得上。

**A. 新增任務時填實際的 branch**（`AddSprintTaskInput.branch`，選填）：已經有 branch 的人直接填，任務就記錄這個名稱（不填則產生 `feat/S301-task`），之後的 commit、PR 與狀態推導用 `tasks.branch` 追蹤（9.6），不需要等 AI。名稱必須是安全的 git 分支名稱（不能有空白、控制字元、`~ ^ : ? * [`、反斜線，不能有 `..`、`//`、`@{`，不能以 `-`、`/`、`.` 開頭或結尾，每一段不能以 `.` 開頭或以 `.lock` 結尾，最長 200 字元）、不能是專案的預設 branch（含 `main`、`master`），也不能和其他任務的 branch 相同（409）。權限與以前相同：成員只能新增給自己的任務。

**B. 從 branch 建立任務**（`POST /api/github/branch-checks/{id}/create-task`，專案成員都可以）：9.6 判斷不出屬於哪個任務的 branch（狀態 `unassigned`、`unclear`）可以補一張任務來追蹤。其他狀態回 409 `INVALID_STATE`；沒有進行中的 Sprint 回 409 `NO_ACTIVE_SPRINT`；找不到檢查紀錄（或不是這個專案的）回 404；示範帳號回 400。

| 欄位 | 內容 |
|---|---|
| Sprint、狀態 | 進行中的 Sprint、`TODO`（下次同步依 commit 變成 `IN_PROGRESS`） |
| 負責人 | branch 作者（GitHub 帳號對應到的專案成員）；找不到作者時是按下按鈕的人。**成員只能建立自己的任務**，作者是別人時 403，Leader 可以建立給別人（和手動新增任務相同） |
| 標題、說明、驗收條件 | AI 草擬（`prompts/branch_task_draft.md`）：標題 40 字內、驗收條件 1–5 條（2–200 字、不重複）。AI 失敗或沒有可用的條件時用 PR 標題（沒有就用 commit 訊息，去掉 `feat:` 之類的前綴）與領域的預設驗收條件，回應的 `usedFallback` 為 `true` |
| 其他 | 點數 2、領域是負責人的領域、`epic = 延伸任務`、`story = 由 branch 建立`、`origin = human`；任務的 `branch` 記錄這個 branch（**不改 GitHub 上的 branch 名稱**） |
| 檢查紀錄 | 狀態改為 `task_created`，`matched_task_id` 指向新任務；之後不會再被重新檢查 |

AI 同時指出這個 branch 和 Sprint 裡哪些任務重複、重疊或衝突（`overlaps`）：**只通知那些任務的負責人，絕不修改別人的任務**，建立仍然會進行。AI 的輸出不被信任：任務編號必須真的在這個 Sprint 裡、同一個編號只留一個、最多 5 項。AI 呼叫期間不持有專案的鎖與資料庫連線（先讀取、結束交易、呼叫 AI、再上鎖寫回，和 9.6 相同）；GitHub 暫時讀不到 commit 時只用已經記錄的 branch 名稱、作者與 PR 標題。

**C. 新增前的重複檢查**（`POST /api/sprints/{sprintId}/tasks/check`，任何成員，body 與新增任務相同，**不會新增任何東西**）：AI（`prompts/task_overlap_check.md`）比對準備新增的任務和這個 Sprint 的任務（不含已延後與還沒確認派工的草稿，最多 40 個），回傳 `{checked, summary, findings: [{taskId, title, assigneeId, relation, reason}]}`，`relation` 是 `duplicate`（幾乎一樣）、`overlap`（部分重疊）或 `conflict`（互相衝突）。只是提醒，由使用者決定要不要照樣新增，不修改、也不通知任何任務。`checked = false`（不是錯誤）的情況：Sprint 沒有其他任務、AI 無法使用或失敗、示範帳號；這時仍然可以新增。標題空白或 branch 名稱不正確時和新增任務相同，回 422。

**D. 填了 branch 就依它實際做的事整理驗收條件**（同一個 `POST /api/sprints/{sprintId}/tasks/check`，不多一個端點、不多一次 AI 呼叫）：
使用者填了 `branch`、專案連結了 GitHub 時，路由在關閉資料庫連線之前讀這個 branch 的 commit 與變更檔案（`services/new_task_branch.py`，和 9.6 共用 `branch_check.gather_facts`：一次 compare，commit 最多 30 筆、檔案最多 60 個、PR 說明最多 2000 字，PR 標題與說明從資料庫的 `github_pull_requests` 找），整理成 `<branch>` 區塊和重複檢查一起給 AI（`prompts/task_overlap_check.md`），AI 多回 `suggested_criteria`。回傳的 `TaskOverlapCheck` 多兩個欄位：

| 欄位 | 內容 |
|---|---|
| `suggestedCriteria` | 永遠有，可能是空陣列。AI 依 branch 整理的驗收條件，最多 5 條、每條 2–200 字，已清掉空白、過短過長、和使用者已經寫的或彼此重複的（不分大小寫與空白）；沒有 `<branch>` 時 AI 回了也一律忽略 |
| `branchNote` | 沒有填 branch 時是空字串；否則是和 branch 有關的說明，例如專案還沒有連結 GitHub、GitHub 上找不到這個 branch、這個 branch 還沒有自己的 commit、讀取 GitHub 失敗、AI 失敗、AI 次數用完、AI 沒有整理出可以新增的條件。**都不是錯誤，新增照常進行** |

新增任務時，使用者把收下的條件放進 `acceptanceCriteria`（和自己寫的一起），並用 `AddSprintTaskInput.aiAddedCriteria` 標出哪幾條是 AI 整理的：每一條必須和 `acceptanceCriteria` 裡的某一條完全相同（去掉前後空白），否則 422 且不新增；標示存進 `task_acceptance_items.ai_added`（沒有新的 migration），新增的回應與 `GET /tasks` 都帶 `aiAddedCriteria`，畫面標示「AI 新增」。「自己寫的條件全部空白才補預設條件」的規則不變；新增時驗收條件最多 12 條、每條 2–200 字（和之後修改的規定一樣，超過回 422）。

頻率限制：這次檢查會呼叫 AI 就計一次額度（有其他任務可以比對，或填了 branch）；額度用完時不讀 GitHub、不呼叫 AI，回 `checked: false`，`branchNote` 說明這次沒有整理，仍然可以新增。輸入不合規定（標題空白、branch 名稱不合法或已被使用）直接回 422，不計額度。AI 只在使用者按「新增」前被呼叫，不會自己新增或修改任何任務。

**限制**：AI 的判斷來自標題、說明、驗收條件與 commit 訊息、PR 說明、檔案路徑，不讀程式碼內容（D 整理的驗收條件也一樣，只是依 commit 訊息與檔案路徑推測 branch 做了什麼，使用者收下前可以調整）；branch 在 GitHub 上還不存在或還沒有 commit 時沒有東西可以整理，之後有 commit 也不會自動補（可以到任務的「AI 驗收」或手動新增條件）；從 branch 建立的任務預設 2 點，需要時到任務修改。

#### 9.7.1 新增任務的保護（重複送出、頻率限制、branch 名稱）

| 保護 | 規則 |
|---|---|
| 重複送出 | 同一個 Sprint、同一位負責人、標題相同（去掉前後空白、連續空白當成一個、不分大小寫）的任務，**15 秒內**已經新增過，再新增回 **409 `DUPLICATE_TASK`**（訊息會說是哪個任務）。資料庫的專案用 `tasks.created_at` 判斷（路由已鎖住專案，同時送出的兩個請求依序處理，第二個一定看得到第一個），示範資料用行程記憶體。標題不同、負責人不同（Leader 把同一件事分給兩個人）、超過 15 秒都不受影響。依 branch 建立任務也經過同一個檢查 |
| AI 頻率限制 | 每位成員**每分鐘最多 10 次**（`services/ai_limits.py`，滑動視窗、放在行程記憶體；多個行程時各自計算）。適用於 `sprints.checkNewTask`、`github.createTaskFromBranch`、`github.recheckBranchCheck`；同步與 webhook 自動觸發的 AI 檢查有各自的上限，不算在內。超過時**不會讓使用者做不了事**：`checkNewTask` 回 `checked: false` 與說明文字（仍然可以新增）；`createTaskFromBranch` 不呼叫 AI，直接用 PR 標題或 commit 與預設條件建立（`usedFallback: true`，`check.reason` 說明額度用完）；`recheck` 回 **429 `AI_RATE_LIMITED`**（已經建立任務的 branch 不會再呼叫 AI，不算次數） |
| branch 名稱撞到別的任務 | 自訂 branch 的名稱如果對得到另一個既有任務的編號（例如 `feat/S215-xxx`，而 S-215 已經存在）回 422：同步會用編號對應，畫面上會像是那個任務的 branch，容易混淆。名稱對不到編號、或對到沒有任務使用的編號（包含新任務自己的預設編號）都可以 |

#### 9.7.2 前置任務（依賴與平行）

- **新增時指定**：`AddSprintTaskInput.dependsOn`（任務編號，最多 5 個）：任務必須存在、不能重複、**不能是已完成（DONE）或已延後（DEFERRED）**（等已經完成的任務沒有意義）、不能是之後 Sprint 的任務（依賴只會指向同一個或更早的 Sprint）；違反回 404／422，什麼都不會新增。存成這個新任務的前置任務（理由「新增任務時指定」）。新任務沒有人依賴它，所以不可能形成循環（仍保留防禦用的循環檢查 `task_edit_flow.would_create_cycle`）
- **AI 建議**：新增前檢查（`TaskOverlapCheck.suggestedPrerequisites`）與依 branch 建立任務（`CreateTaskFromBranchResult.suggestedPrerequisites`）的 AI 會看到每個任務的前置任務與狀態（每行「前置：S-215（TODO）」），並建議「這個新工作可能要等哪些任務先完成」。同樣不被信任：編號必須在給 AI 的任務裡、不能是已完成或已延後、不能是使用者已經選了的、最多 5 個、理由 300 字內。新增前檢查**只是建議**（使用者選了才會送 `dependsOn`）；依 branch 建立任務時，驗證後的建議**存進新任務自己的前置任務**（理由「AI 建議」，寫回時再檢查一次），因為只動到這張全新的任務、不會改到別人的任務
- 每項建議的格式：`{taskId, title, assigneeId, state, reason}`

#### 9.7.3 任務被刪除之後

依 branch 建立的任務被刪除（Sprint 規劃中刪除、上輪未完成選擇移除，見 `task_edit_flow.delete_task`）時：它的前置任務、commit 一起刪除（外鍵 CASCADE）；`github_branch_checks.matched_task_id` 因為 `ON DELETE SET NULL` 變成空。這時那個 branch 又沒有任何任務對得上了，**下一次同步會把原本狀態是 `task_created`、`linked` 而 `matched_task_id` 已經是空的檢查紀錄重設為 `pending`**（`attempts` 歸零），背景請 AI 重新檢查，之後可以再依它建立任務；不然它會永遠停在「已建立任務」，工作又看不到。

#### 9.7.4 刪除新增的任務

`DELETE /api/tasks/{id}`（`tasks.remove`）：**新增的任務**由負責人或 Leader 自己刪除。API 的 `Task.added` 標示哪些是新增的任務：
epic 是 `手動任務` 或 `延伸任務`，但規劃時 Leader 手動新增的草稿（`POST /tasks`，`story = Leader 新增`）不算。

| 任務 | 誰可以刪 | 什麼狀態、什麼時候 |
|---|---|---|
| 新增的任務（`added = true`） | 任務的負責人或任何 Leader；其他成員 `403 FORBIDDEN` | 已指派、待辦、進行中、審查中，Sprint 進行中也可以；已完成 `409 INVALID_STATE`（要保留完成紀錄）；Sprint 已結束 `409 INVALID_STATE` |
| 其他任務（規劃出來的、規劃草稿） | 只有 Leader（成員 `403`） | 和以前一樣：規劃中、尚未啟動的 Sprint 才能刪，已開始的只能延後（`409`） |

刪除時：

- 負責人不是刪除的人時，收到一則資訊通知（「某某刪除了新增的任務 S-xxx …」）。
- 指向它的前置任務、它自己的前置任務、通知、延續事項、執行計畫、Prompt 紀錄、驗收紀錄與驗收條件修改紀錄一起刪除；其他任務的 `depends_on` 不會留下指向已刪除任務的項目。
- GitHub 資料：PR 紀錄保留（`task_id` 變空）；**該 branch 的 commit 紀錄會跟著刪除**（`github_commits.task_id` 是 `ON DELETE CASCADE`，這次沒有改資料庫結構）；沒有任何任務對得上的 branch，下一次同步會重新登記為待檢查（見 9.7.3）。
- 燃盡圖、Sprint 摘要與看板直接少掉這個任務，不會出錯。

### 9.5 新 commit 後自動重新判定驗收條件（S112）

AI 驗收檢查（`POST /api/tasks/{id}/acceptance/check`）會讀這個 PR 的程式碼變更（`pulls/{n}/files`，檢查當下才向 GitHub 取，不存資料庫）：

- 每行帶新檔案的行號，AI 要為「符合」的條件引用「檔案:行號」，程式會驗證那個位置真的出現在送出的內容裡
- 敏感檔案（`.env*`、`*.pem`、檔名含 `secret` 或 `credential`）整個不送；其他內容送出前遮蔽金鑰格式；鎖定檔、壓縮檔、圖片略過；總量上限約 6 萬字元
- 變更很大、額度不夠時的**讀取順序**：測試結果與紀錄檔（`results/`、`*.jsonl`、`*.log`）直接略過；其餘依「原始碼 → 測試 → 文件與資料」的順序，同一層再依**任務的領域**（前端任務先讀前端、後端任務先讀後端）與條件關鍵字排序。條件是中文、抽不出關鍵字時，領域是更可靠的線索。有檔案因為超過上限沒讀時，會在送給 AI 的內容結尾說明「只是一部分、找不到證據請給 unclear」，畫面也會提醒
- 讀不到（沒連結 GitHub、沒有 PR、GitHub 連不上）時不會讓檢查失敗，退回只看 PR 摘要與檔名，並在結果說明原因

同步發現某任務 PR 的 head commit 變了，會在**背景**重新判定（手動同步時，任務編號也會放在回應的 `newCommitTasks`）：

| 規則 | 內容 |
|---|---|
| 觸發 | 每次同步時：webhook 收到 push、PR 等事件後的背景同步（即時），或手動呼叫 `POST /api/github/sync` |
| 處理對象 | 進行中或審查中，而且**已經有人按過「請 AI 幫我看」**的任務；沒有人要求過的不會替它花費 |
| 控制 | 同一任務至少間隔 2 分鐘；每次同步最多 3 個任務 |
| 鎖 | AI 呼叫期間不持有專案的鎖與資料庫連線，結論寫回時才重新載入並上鎖 |
| 失敗 | 單一任務失敗只記錄，不影響同步與其他任務 |

畫面：PR 之後又有新 commit 時，AI 的判斷會變淡並提示「可能已過期」；原本符合、重新判斷後變成不符的條件標示「比上次差」。

### 9.8 新 commit 後 AI 自動新增驗收條件（`services/scope_check.py`）

任務已經對應到 branch（命名符合 `feat/S221-xxx`，或任務的 `branch` 欄位記錄了成員自己的 branch）之後，**branch 又有新的 commit** 時，AI 會判斷這些 commit 有沒有做了**現有驗收條件沒涵蓋**的事；有的話，自動把新條件加到**這個任務自己身上**，標示「AI 新增」。這是接在 9.5 的重新判定**之前**執行的（`scope_check.run` 先、`auto_check.run` 後；三個觸發點相同：同步按鈕的背景工作、webhook、新增任務後的立刻同步）。

| 項目 | 內容 |
|---|---|
| 觸發 | 同步發現已對應任務的 branch 有新 commit（還沒有 PR 也算），或 PR 的 head 變了。這份名單是同步結果裡**只給後端用、不會出現在 API 回應**的 `scope_check_tasks`；API 的 `newCommitTasks` 的意思沒有改（只有 PR 的 head 變了） |
| 處理對象 | 只有**進行中、審查中**的任務；待辦、已完成、規劃中、已延後的任務都不檢查。只加在任務自己身上，**不會動別人的任務** |
| AI 看到的 | 任務目標與目前全部驗收條件、**自上次檢查之後**新的 commit 訊息（新的在前，最多 30 個）、PR 標題與說明（最多 2000 字）、變更的檔案路徑（最多 60 個）。**不讀程式碼內容**。一次 AI 呼叫（`prompts/scope_check.md`，輸出 `new_criteria`、`reason`），預設答案是「沒有超出現有條件」；重構、改名、補測試、補文件、修 typo、設定與依賴更新都不算新範圍 |
| 程式驗證 | AI 的輸出不被信任：每條 2–200 字，去掉和既有條件、彼此重複的（不分大小寫與空白），再依下面的上限截斷 |
| 上限 | 每次每個任務最多 **2** 條；每個任務滾動 24 小時最多 **3** 條（從修改紀錄裡原因以 `[AI 新 commit 檢查]` 開頭的紀錄算出來，**重新啟動不會歸零**）；驗收條件總數仍不超過 **12** 條；同一個任務兩次檢查至少間隔 **5 分鐘**；每次同步最多檢查 **3** 個任務；每個專案每小時最多 **20** 次這種 AI 呼叫 |
| 不計入 | 系統自己觸發的，不佔用成員每分鐘 10 次的 AI 次數（9.7.1） |
| 記憶 | 「上次檢查到哪個 commit」與「上次檢查的時間」只放在**後端行程的記憶體**（不新增資料表欄位）：head 沒變就不檢查；重新啟動後每個任務最多多檢查一次（預設答案是不新增，24 小時上限來自資料庫，所以不會失控）；有多個行程時各自記錄。AI 失敗不會記下「已檢查」，間隔過了之後會再試 |
| 新增時 | 透過 `criteria_change.add_by_commit_ai`：修改紀錄的修改人是任務負責人，原因是 `[AI 新 commit 檢查] commit <前 7 碼>：<AI 的一句說明>`；條件標示「AI 新增」（`task_acceptance_items.ai_added`，任務 JSON 的 `aiAddedCriteria`）；**一則通知**給負責人與所有 Leader，列出新增的條件 |
| 鎖 | AI 呼叫期間不持有專案的鎖與資料庫連線：讀取、關閉連線、呼叫 AI、重新載入（這時才上鎖）、**重新檢查狀態與上限**、寫回 |
| 失敗 | AI 或 GitHub 暫時有問題、AI 沒有金鑰：只記錄，不影響同步，也不影響其他任務 |

限制與沒有驗證的部分：AI 判斷「有沒有做了新範圍」的準確度沒有用真實模型評估（prompt 只有靜態檢查）；只看 commit 訊息、PR 文字與檔案路徑，不讀程式碼；沒有「每個任務關閉這個功能」的開關（需要資料表欄位，之後再決定）；沒有 API 或畫面上的變更（只是任務的驗收條件多了「AI 新增」的項目與一則通知）。
