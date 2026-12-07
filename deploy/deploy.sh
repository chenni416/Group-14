#!/usr/bin/env bash
# 在伺服器上建置並啟動（或更新）正式環境。
# GitHub Actions 的 Deploy workflow 會在 main 通過 CI 後自動執行；也可以手動執行：
#   ./deploy/deploy.sh
# 設定檔目錄預設 /srv/taskline，可用 TASKLINE_CONFIG_DIR 改；網頁 port 預設 8080，可用 TASKLINE_HTTP_PORT 改
set -euo pipefail

cd "$(dirname "$0")/.."

export TASKLINE_CONFIG_DIR="${TASKLINE_CONFIG_DIR:-/srv/taskline}"
export TASKLINE_HTTP_PORT="${TASKLINE_HTTP_PORT:-8080}"
COMPOSE=(docker compose -p taskline --env-file "$TASKLINE_CONFIG_DIR/frontend.env" -f docker-compose.prod.yml)

# 少了設定檔就停下來：缺 github-app.pem 時 Docker 會自動建一個同名「資料夾」，之後很難看出原因
missing=0
for f in backend.env frontend.env github-app.pem; do
  if [[ ! -f "$TASKLINE_CONFIG_DIR/$f" ]]; then
    echo "缺少 $TASKLINE_CONFIG_DIR/$f（步驟見 docs/deploy.md）" >&2
    missing=1
  fi
done
[[ $missing -eq 0 ]] || exit 1

echo "==> 部署 $(git rev-parse --short HEAD 2>/dev/null || echo '(非 git 目錄)')"
"${COMPOSE[@]}" up -d --build --remove-orphans

echo "==> 等待服務就緒"
for _ in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:$TASKLINE_HTTP_PORT/api/health" >/dev/null 2>&1; then
    echo "==> 完成：http://127.0.0.1:$TASKLINE_HTTP_PORT 可以連線"
    # 清掉被新版取代的舊映像檔，避免硬碟慢慢被吃光
    docker image prune -f >/dev/null
    exit 0
  fi
  sleep 2
done

echo "服務沒有在 60 秒內就緒，最近的日誌：" >&2
"${COMPOSE[@]}" ps >&2
"${COMPOSE[@]}" logs --tail 50 >&2
exit 1
