# 正式環境的網頁伺服器：先打包前端，再交給 Caddy 提供靜態檔並把 /api 轉給後端
# 由 docker-compose.prod.yml 建置（context 是 frontend/，Caddyfile 來自 deploy/）

FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# VITE_* 在打包時就寫進 JS，所以要在這裡給，不能等到容器啟動時才設定
# Supabase 的 URL 與 publishable key 是公開值（設計上就是給瀏覽器用的）
ARG VITE_SUPABASE_URL
ARG VITE_SUPABASE_PUBLISHABLE_KEY
ENV VITE_USE_MOCK=false \
    VITE_API_URL=/api \
    VITE_SUPABASE_URL=${VITE_SUPABASE_URL} \
    VITE_SUPABASE_PUBLISHABLE_KEY=${VITE_SUPABASE_PUBLISHABLE_KEY}
RUN npm run build

FROM caddy:2.10-alpine
COPY --from=deploy Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
