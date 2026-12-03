import { useQuery } from '@tanstack/react-query';
import { Button, Callout } from '@/components/ui';
import { http } from '@/services/http/client';
import { USE_MOCK } from '@/services';

interface AiHealth {
  status: 'ok' | 'not_configured' | 'invalid_key' | 'busy' | 'unavailable';
  message: string;
}

/**
 * AI 服務有問題時（金鑰失效、沒有設定、服務連不上）在頁面上方提醒，
 * 讓使用者在按下 AI 功能「之前」就知道，而不是等它失敗。每分鐘重新檢查一次，恢復後自動消失。
 * 原型（mock 模式）沒有後端，不檢查。
 */
export function AiStatusBanner() {
  const { data, refetch, isFetching } = useQuery({
    queryKey: ['ai-health'],
    queryFn: () => http.get<AiHealth>('/health/ai').then((r) => r.data),
    enabled: !USE_MOCK,
    refetchInterval: 60_000,
    retry: false,
  });
  if (!data || data.status === 'ok') return null;
  return (
    <Callout tone={data.status === 'busy' ? 'warning' : 'danger'} title="AI 功能目前無法正常使用" className="mb-4">
      <div role="alert" className="flex flex-wrap items-center justify-between gap-2">
        <span>{data.message}</span>
        <Button size="xs" loading={isFetching} onClick={() => void refetch()}>
          重新檢查
        </Button>
      </div>
    </Callout>
  );
}
