import axios, { AxiosError } from 'axios';
import { getAccessToken, supabase } from '@/lib/supabase';
import { INVALID_PROJECT_CODES, isRealProjectId, reportInvalidProject } from '@/lib/projectRecovery';
import { useProjectStore } from '@/stores/project.store';
import { ApiError } from '@/types';

/** 一般請求的逾時 */
const DEFAULT_TIMEOUT = 15_000;

/**
 * 會呼叫 AI 的請求要等模型回應：切 Story 約 3–9 秒、Task 拆解（拆 Task + 指派）約 15–25 秒、Sprint 拆解約 25 秒以上。
 * 用一般逾時（15 秒）會在後端還沒做完時就在前端報逾時，所以 AI 請求另外放寬。
 */
export const AI_REQUEST = { timeout: 120_000 } as const;

/** GitHub 同步要逐一讀取 PR 與 commit，後端實測約 30 秒（資料庫在海外），所以放寬到 60 秒 */
export const SYNC_REQUEST = { timeout: 60_000 } as const;

export const http = axios.create({
  baseURL: import.meta.env.VITE_API_URL ?? '/api',
  timeout: DEFAULT_TIMEOUT,
  headers: { 'Content-Type': 'application/json' },
});

// 每個請求帶上 Supabase 登入的 access token
http.interceptors.request.use(async (config) => {
  const token = await getAccessToken();
  if (token) config.headers.Authorization = `Bearer ${token}`;
  // 目前選擇的專案：後端依此回傳該專案的資料與我在專案中的角色。
  // 只送真正的專案 id（uuid）：預設的示範專案 'taskline' 或空字串不送，後端會使用最近加入的專案
  const projectId = useProjectStore.getState().currentId;
  if (isRealProjectId(projectId)) config.headers['X-Project-Id'] = projectId;
  return config;
});

/** 後端錯誤格式 {code, message} 統一轉成 ApiError */
http.interceptors.response.use(
  (res) => res,
  (error: AxiosError<{ code?: string; message?: string }>) => {
    const status = error.response?.status ?? 0;
    const body = error.response?.data;
    // 登入失效（過期或無效）：登出並回到登入頁
    if (status === 401 && supabase && window.location.pathname !== '/login') {
      void supabase.auth.signOut().finally(() => window.location.assign('/login'));
    }
    // 目前的專案已刪除或我已被移出：清掉專案並重新讀取（只在我們有送專案 id 時處理，避免重複觸發）
    if (body?.code && INVALID_PROJECT_CODES.includes(body.code) && error.config?.headers?.has('X-Project-Id')) {
      reportInvalidProject();
    }
    // 逾時與連不上伺服器時，axios 的訊息是英文的技術文字（例如 timeout of 60000ms exceeded），改成使用者看得懂的說明
    const timedOut = error.code === 'ECONNABORTED';
    const fallback = timedOut ? '等太久了，伺服器還沒有回應；操作可能其實已經完成' : status === 0 ? '連不上伺服器' : error.message;
    return Promise.reject(new ApiError(body?.message ?? fallback, status, body?.code ?? (timedOut ? 'TIMEOUT' : 'NETWORK_ERROR')));
  },
);

export const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data);
