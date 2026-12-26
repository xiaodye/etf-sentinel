export type DegradedItemCode =
  | "baseline_insufficient"
  | "quote_degraded"
  | "shares_attention"
  | "futures_unavailable";

export interface DegradedItem {
  code: DegradedItemCode;
  severity: "warning" | "info";
  label: string;
  detail: string;
}

export interface HealthResponse {
  status: string;
  now: string;
  market_status: string;
  source: string;
  last_poll_at: string;
  consecutive_errors: number;
  feishu_configured: boolean;
  backfill_status: string;
  muted: boolean;
  mute_state: { muted_until?: string | null };
  degraded_items?: DegradedItem[];
}

export interface BenchmarkQuote {
  code: string;
  name: string;
  price: number;
  pct_chg: number;
  amount?: number;
}

export type PrimaryQuoteSource = "tencent" | "sina";
export type WatchlistRole = "leader" | "secondary";
export type PremiumSource = "iopv" | "index_proxy";
export type FuturesCausality = "ETF_LED" | "FUTURES_LED" | "SYNC" | "UNAVAILABLE";
export type ActionPattern =
  | "SWEEP_BUY"
  | "SUPPORT_ABSORB"
  | "DUMP_SELL"
  | "CAP_PRESSURE"
  | "DIVERGENCE";
export type RadarAttribution =
  | "NATIONAL_TEAM_LED"
  | "FUTURES_LED"
  | "SENTIMENT_PULSE";

export interface FuturesQuote {
  symbol: string;
  index_group: string;
  name: string;
  price: number;
  pre_settle: number;
  pct_chg: number;
  basis_pct: number;
  pct_30s: number;
  pct_60s: number;
  delta_basis_60s: number;
  volume: number;
  open_interest: number;
  timestamp?: string;
}

export interface GroupSummary {
  group: string;
  benchmark_name: string;
  benchmark_pct: number;
  etf_count: number;
  active_warn: number;
  active_strong: number;
  total_amount_yi: number;
  est_intraday_net_flow_yi?: number;
  avg_rel_premium_pct: number;
  avg_iopv_premium_pct?: number;
  avg_iopv_premium_source?: PremiumSource;
  base_secondary_share?: number | null;
  secondary_share_surge?: number | null;
  futures_causality?: FuturesCausality;
  dominant_pattern?: ActionPattern | null;
  direction_bias: "BUY" | "SELL" | "NEUTRAL";
}

export interface RealtimeQuote {
  code: string;
  name: string;
  exchange: "SH" | "SZ";
  index_group: string;
  role?: WatchlistRole;
  price: number;
  pre_close: number;
  open_price: number;
  high: number;
  low: number;
  pct_chg: number;
  volume: number;
  amount: number;
  outer_vol: number | null;
  inner_vol: number | null;
  bid5_amount_wan: number;
  ask5_amount_wan: number;
  benchmark_pct: number;
  rel_premium_pct: number;
  iopv?: number | null;
  iopv_premium_pct?: number | null;
  vwap?: number | null;
  premium_source?: PremiumSource;
  effective_premium_pct?: number;
  quote_source?: PrimaryQuoteSource;
  source: string;
  timestamp: string;
  pct_30s?: number;
  pct_60s?: number;
  delta_prem_60s?: number;
  amount_30s_wan?: number;
  vol_ratio_30s?: number;
  amount_1m_wan: number;
  amount_5m_wan: number;
  vol_ratio_1m: number;
  vol_ratio_5m: number;
  baseline_days_count?: number;
  outer_inner_delta_5m: number | null;
  ofi_60s?: number | null;
  ofi_300s?: number | null;
  action_pattern?: ActionPattern | null;
  confidence_score?: number;
  est_intraday_net_flow_yi?: number;
  signal_level: "NORMAL" | "WARN" | "STRONG";
  signal_direction: "BUY" | "SELL" | "NEUTRAL";
}

export interface LiveResponse {
  now: string;
  market_status: string;
  source: string;
  last_poll_at: string;
  muted: boolean;
  mute_state: { muted_until: string | null };
  feishu_configured: boolean;
  backfill_status: string;
  degraded_items?: DegradedItem[];
  benchmarks: Record<string, BenchmarkQuote>;
  futures?: Record<string, FuturesQuote>;
  total_est_intraday_net_flow_yi?: number;
  est_flow_partial?: boolean;
  groups: GroupSummary[];
  quotes: RealtimeQuote[];
}

export type ChartPeriod = "intraday" | "5m" | "15m" | "60m" | "1d" | "1w";
export type DailySubPane = "volume" | "net_flow";

export interface IntradayBar {
  hhmm: string;
  price: number;
  vwap: number;
  amount_wan: number;
  baseline_wan: number;
  vol_ratio: number;
  dir?: number;
}

export interface IntradaySeries {
  code: string;
  trade_date: string;
  pre_close: number;
  bars: IntradayBar[];
}

export interface IntradayBatchResponse {
  items: Record<string, IntradaySeries>;
}

export interface KlineBar {
  time: string;
  open: number;
  close: number;
  high: number;
  low: number;
  volume_lots: number;
  amount_wan: number;
  amount_yi: number;
  pct_chg: number;
  ma5: number | null;
  ma10: number | null;
  ma20: number | null;
  ma60: number | null;
  net_flow_yi: number | null;
}

export interface KlineSeries {
  code: string;
  period: Exclude<ChartPeriod, "intraday">;
  bars: KlineBar[];
}

export interface KlineBatchResponse {
  period: Exclude<ChartPeriod, "intraday">;
  items: Record<string, KlineSeries>;
}

export type ShareDeltaStatus = "ok" | "first" | "gap" | "no_price";

export interface DailyShareAgg {
  trade_date: string;
  total_net_flow_yi: number | null;
  total_turnover_yi: number;
  cumulative_flow_yi: number;
  valid_count?: number;
  gap_count?: number;
  groups: Record<string, number>;
  hs300_close?: number;
  hs300_pct?: number;
  intraday_est_flow_yi?: number | null;
  flow_est_diff_yi?: number | null;
  flow_direction_match?: boolean | null;
}

export interface ShareBreakdownRow {
  trade_date: string;
  code: string;
  name: string;
  exchange: string;
  index_group: string;
  total_shares_wan: number;
  share_change_wan: number | null;
  close_price: number;
  pct_chg: number;
  turnover_yi: number;
  est_net_flow_yi: number | null;
  delta_status?: ShareDeltaStatus;
  source: string;
}

export interface MissingShareWatchlistItem {
  code: string;
  name: string;
  exchange: string;
  index_group: string;
}

export interface ShareSyncSummary {
  rows_saved?: number;
  prices_healed?: number;
  sse_date?: string;
  szse_date?: string;
  szse_raw_date?: string;
  szse_dropped_reason?: string;
}

export interface SharesHistoryResponse {
  latest_date: string | null;
  sse_latest_date?: string | null;
  szse_latest_date?: string | null;
  daily: DailyShareAgg[];
  latest_breakdown: ShareBreakdownRow[];
  missing_latest_items?: MissingShareWatchlistItem[];
  last_sync?: ShareSyncSummary;
}

export type AlertCategory =
  | "SINGLE"
  | "GROUP_RESONANCE"
  | "CROSS_RESONANCE"
  | "FAST_SINGLE"
  | "FAST_RESONANCE"
  | "SYSTEM";

export interface AlertItem {
  id: number;
  ts: string;
  trade_date: string;
  level: "WARN" | "STRONG" | "HEALTH";
  direction: "BUY" | "SELL" | "NEUTRAL";
  category: AlertCategory | (string & {});
  index_group: string;
  codes: string[];
  title: string;
  summary: string;
  metrics: Record<string, unknown>;
  pushed: boolean;
  push_error: string;
  official_day_flow_yi?: number | null;
  official_day_flow_partial?: boolean;
}

export interface WatchlistConfigItem {
  code: string;
  name: string;
  exchange: "SH" | "SZ";
  index_group: string;
  role?: WatchlistRole;
  enabled: boolean;
  weight: number;
}

export interface ThresholdsConfig {
  // 轨道 2 极速行情雷达阈值（30s / 60s）
  enable_radar_resonance_push: boolean;
  enable_radar_single_push: boolean;
  enable_fast_push: boolean;
  fast_pct_30s_large: number;
  fast_pct_60s_large: number;
  fast_pct_30s_high_beta: number;
  fast_pct_60s_high_beta: number;
  fast_vol_ratio: number;
  fast_min_amount_30s_wan: number;
  fast_min_amount_1m_wan: number;
  fast_resonance_window_sec: number;
  fast_cooldown_min: number;
  fast_open_guard_minutes: number;
  fast_open_guard_multiplier: number;
  // 国家队放量与共振阈值（双轨 B）
  warn_vol_ratio_5m: number;
  strong_vol_ratio_5m: number;
  warn_vol_ratio_1m: number;
  strong_vol_ratio_1m: number;
  min_amount_5m_wan: number;
  strong_amount_5m_wan: number;
  min_amount_1m_wan: number;
  secondary_min_amount_5m_wan: number;
  secondary_strong_amount_5m_wan: number;
  secondary_min_amount_1m_wan: number;
  nt_warn_score: number;
  nt_strong_score: number;
  premium_threshold_pct: number;
  resonance_window_sec: number;
  same_group_resonance_count: number;
  cross_group_resonance_count: number;
  open_guard_minutes: number;
  open_guard_multiplier: number;
  warn_cooldown_min: number;
  strong_cooldown_min: number;
  baseline_days: number;
  enable_nt_strong_push: boolean;
  enable_nt_warn_push: boolean;
  enable_warn_push: boolean;
  enable_strong_push: boolean;
  enable_close_report: boolean;
  enable_preopen_share_report: boolean;
}

export type NumericThresholdKey = {
  [K in keyof ThresholdsConfig]: ThresholdsConfig[K] extends number ? K : never;
}[keyof ThresholdsConfig];

export type BooleanThresholdKey = {
  [K in keyof ThresholdsConfig]: ThresholdsConfig[K] extends boolean ? K : never;
}[keyof ThresholdsConfig];

export interface FeishuConfigSummary {
  app_id: string;
  app_secret_masked: string;
  has_secret: boolean;
  receive_id: string;
  receive_id_type: string;
  web_base_url: string;
}

export interface AppConfigResponse {
  watchlist: WatchlistConfigItem[];
  thresholds: ThresholdsConfig;
  feishu: FeishuConfigSummary;
  benchmark_groups: string[];
}
