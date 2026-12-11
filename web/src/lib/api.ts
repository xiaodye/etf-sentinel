import type {
  AlertItem,
  AppConfigResponse,
  ChartPeriod,
  HealthResponse,
  IntradayBatchResponse,
  KlineBatchResponse,
  KlineSeries,
  LiveResponse,
  SharesHistoryResponse,
  ThresholdsConfig,
  WatchlistConfigItem,
} from "../types/api";

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data?.detail || res.statusText || "请求失败");
  }
  return data as T;
}

export const sentinelApi = {
  getHealth: () => request<HealthResponse>("/api/health"),
  getLive: (refresh = false) =>
    request<LiveResponse>(`/api/live${refresh ? "?refresh=true" : ""}`),
  getIntradayBatch: () => request<IntradayBatchResponse>("/api/intraday-batch"),
  getKlinesBatch: (period: Exclude<ChartPeriod, "intraday">, limit = 160) =>
    request<KlineBatchResponse>(`/api/klines-batch?period=${period}&limit=${limit}`),
  getSingleKline: (code: string, period: Exclude<ChartPeriod, "intraday">, limit = 180) =>
    request<KlineSeries>(`/api/klines/${code}?period=${period}&limit=${limit}`),
  getSharesHistory: (days = 35) =>
    request<SharesHistoryResponse>(`/api/shares/history?days=${days}`),
  syncShares: (backfillDays = 5) =>
    request<{
      ok: boolean;
      rows_saved: number;
      prices_healed?: number;
      sse_date: string;
      szse_date: string;
      szse_raw_date?: string;
      szse_dropped_reason?: string;
    }>(`/api/shares/sync?backfill_days=${backfillDays}`, { method: "POST" }),
  getAlerts: (level = "", limit = 100) =>
    request<{ alerts: AlertItem[] }>(
      `/api/alerts?limit=${limit}${level ? `&level=${level}` : ""}`
    ),
  getConfig: () => request<AppConfigResponse>("/api/config"),
  saveThresholds: (payload: Partial<ThresholdsConfig>) =>
    request<{ ok: boolean }>("/api/config/thresholds", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  saveWatchlist: (items: WatchlistConfigItem[]) =>
    request<{ ok: boolean; count: number }>("/api/config/watchlist", {
      method: "PUT",
      body: JSON.stringify(items),
    }),
  saveFeishu: (payload: {
    app_id: string;
    app_secret: string | null;
    receive_id: string;
    receive_id_type: string;
  }) =>
    request<{ ok: boolean; configured: boolean }>("/api/config/feishu", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  testFeishu: () =>
    request<{ ok: boolean; error: string }>("/api/feishu/test", { method: "POST" }),
  triggerReport: (kind: "close" | "preopen") =>
    request<{ pushed?: boolean; error?: string; skipped?: string }>(
      `/api/reports/${kind}`,
      { method: "POST" }
    ),
  setMute: (minutes: number | null) =>
    request<{ ok: boolean; muted: boolean }>("/api/mute", {
      method: "POST",
      body: JSON.stringify({ minutes }),
    }),
};
