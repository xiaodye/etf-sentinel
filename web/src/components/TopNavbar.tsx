import { useEffect, useState } from "react";
import { Button, Chip, Dropdown, Tooltip } from "@heroui/react";
import { Link, useRouterState } from "@tanstack/react-router";
import {
  Activity,
  BarChart3,
  Bell,
  BellOff,
  BellRing,
  Database,
  Monitor,
  Moon,
  Radio,
  RefreshCw,
  Settings,
  ShieldCheck,
  Sun,
} from "lucide-react";
import type {
  BenchmarkQuote,
  DegradedItem,
  FuturesQuote,
  HealthResponse,
  LiveResponse,
} from "../types/api";
import { ashareTextClass, fmtSigned } from "../lib/format";
import type { SseConnectionState } from "../lib/sse";
import { useTheme, type ThemeMode } from "../lib/theme";
import { DegradedStatusPopover } from "./DegradedStatusPopover";

interface TopNavbarProps {
  live?: LiveResponse;
  health?: HealthResponse;
  sseStatus: SseConnectionState;
  isFetching?: boolean;
  isMuting?: boolean;
  onToggleMute?: () => void;
  onRefresh?: () => void;
}

const NAV_ITEMS = [
  { to: "/", label: "实时看盘", icon: Activity },
  { to: "/shares", label: "官方份额", icon: BarChart3 },
  { to: "/alerts", label: "异动回放", icon: Bell },
  { to: "/settings", label: "系统配置", icon: Settings },
] as const;

const BENCH_ORDER = [
  "SSE",
  "HS300",
  "SSE50",
  "CSI500",
  "CSI1000",
  "CHINEXT",
  "STAR50",
  "SZ100",
  "SSE180",
  "CSI800",
  "SSE180FIN",
] as const;

const FUTURES_ORDER = ["IF0", "IH0", "IC0", "IM0"] as const;

export function TopNavbar({
  live,
  health,
  sseStatus,
  isFetching = false,
  isMuting = false,
  onToggleMute,
  onRefresh,
}: TopNavbarProps) {
  const { themeMode, isDark, setThemeMode } = useTheme();
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const marketStatus = live?.market_status || health?.market_status || "连接中...";
  const source = live?.source || health?.source || "--";
  const lastPollAt = live?.last_poll_at || health?.last_poll_at || live?.now || health?.now || "";
  const backfillStatus = live?.backfill_status || health?.backfill_status || "";
  const feishuConfigured = Boolean(live?.feishu_configured ?? health?.feishu_configured);
  const muted = Boolean(live?.muted ?? health?.muted);
  const degradedItems: DegradedItem[] = live?.degraded_items ?? health?.degraded_items ?? [];
  const benchmarks: Record<string, BenchmarkQuote> = live?.benchmarks || {};
  const futuresMap: Record<string, FuturesQuote> = live?.futures || {};
  const totalEstFlowYi =
    typeof live?.total_est_intraday_net_flow_yi === "number"
      ? live.total_est_intraday_net_flow_yi
      : null;
  const estFlowPartial = Boolean(live?.est_flow_partial);
  const isTrading = marketStatus.includes("交易中") || marketStatus.includes("竞价");

  const benchEntries = BENCH_ORDER.map((key) => ({ key, data: benchmarks[key] })).filter(
    (entry): entry is { key: (typeof BENCH_ORDER)[number]; data: BenchmarkQuote } =>
      Boolean(entry.data)
  );
  const futuresEntries = FUTURES_ORDER.map((sym) => ({
    sym,
    data: futuresMap[sym],
  })).filter(
    (entry): entry is { sym: (typeof FUTURES_ORDER)[number]; data: FuturesQuote } =>
      Boolean(entry.data && entry.data.price > 0)
  );

  return (
    <header className="sticky top-0 z-40 w-full border-b border-border bg-background/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-2.5 px-4 py-2.5 sm:px-6">
        {/* Brand + Market Status */}
        <Link to="/" className="flex items-center gap-2.5 no-underline">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-foreground text-background">
            <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none">
              <path
                d="M4 16L9 11L13 13.5L19 7"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <circle cx="19" cy="7" r="2" fill="#e5484d" />
            </svg>
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold tracking-tight text-foreground sm:text-base">
                ETF Sentinel
              </span>
              <Chip
                size="sm"
                variant="soft"
                color={isTrading ? "danger" : "default"}
                className="h-5 gap-1.5 px-2 text-xs font-normal"
              >
                <span className="relative flex h-1.5 w-1.5">
                  {isTrading && (
                    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#e5484d] opacity-75" />
                  )}
                  <span
                    className={`relative inline-flex h-1.5 w-1.5 rounded-full ${
                      isTrading ? "bg-[#e5484d]" : "bg-muted"
                    }`}
                  />
                </span>
                <span>{marketStatus}</span>
              </Chip>
              <Chip
                size="sm"
                variant="soft"
                color={
                  sseStatus === "connected"
                    ? "success"
                    : sseStatus === "fallback"
                      ? "warning"
                      : "default"
                }
                className="hidden sm:inline-flex h-5 gap-1 px-2 font-mono text-[11px] font-normal"
              >
                <Radio className="h-3 w-3 stroke-[1.75]" />
                <span>
                  {sseStatus === "connected"
                    ? "SSE 实时"
                    : sseStatus === "fallback"
                      ? "轮询兜底"
                      : "连接中"}
                </span>
              </Chip>
            </div>
            <p className="truncate text-xs text-muted tabular-nums">
              数据源 {source} · 更新 {lastPollAt ? lastPollAt.slice(11) : "--"}
            </p>
          </div>
        </Link>

        {/* Top-level Route Navigation */}
        <nav aria-label="主导航" className="flex items-center gap-1">
          {NAV_ITEMS.map(({ to, label, icon: Icon }) => {
            const isActive =
              mounted && (to === "/" ? pathname === "/" : pathname.startsWith(to));
            return (
              <Link
                key={to}
                to={to}
                activeOptions={{ exact: to === "/" }}
                className={`inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-sm transition-colors no-underline ${
                  isActive
                    ? "border-border bg-surface font-medium text-foreground shadow-xs"
                    : "border-transparent text-muted hover:bg-surface/60 hover:text-foreground"
                }`}
              >
                <Icon className="h-4 w-4 stroke-[1.5]" />
                <span>{label}</span>
              </Link>
            );
          })}
        </nav>

        {/* Right Controls */}
        <div className="flex items-center gap-2">
          <DegradedStatusPopover items={degradedItems} />

          {backfillStatus && (
            <Chip
              size="sm"
              variant="soft"
              color={backfillStatus === "running" ? "warning" : "default"}
              className="hidden lg:inline-flex h-7 gap-1.5 px-2.5 font-mono text-xs"
            >
              <Database className="h-3.5 w-3.5 stroke-[1.5]" />
              <span>
                {backfillStatus === "running"
                  ? "历史回填中"
                  : backfillStatus === "done"
                    ? "基线就绪"
                    : `回填:${backfillStatus}`}
              </span>
            </Chip>
          )}

          <Tooltip delay={200}>
            <Tooltip.Trigger className="hidden xl:inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs text-muted outline-none">
              <ShieldCheck className="h-4 w-4 stroke-[1.5]" />
              <span>{feishuConfigured ? "飞书已连通" : "待配飞书密钥"}</span>
            </Tooltip.Trigger>
            <Tooltip.Content>
              活跃数据源: {source} · 通道: {sseStatus === "connected" ? "SSE 推送" : "轮询兜底"}
            </Tooltip.Content>
          </Tooltip>

          {onToggleMute && (
            <Tooltip delay={200}>
              <Button
                size="sm"
                variant={muted ? "danger-soft" : "outline"}
                className="h-8 rounded-lg px-2.5 text-xs font-normal"
                isDisabled={isMuting}
                onPress={onToggleMute}
              >
                {muted ? (
                  <BellOff className="h-3.5 w-3.5 stroke-[1.5]" />
                ) : (
                  <BellRing className="h-3.5 w-3.5 stroke-[1.5] text-muted" />
                )}
                <span>{muted ? "静音中" : "静音 30 分"}</span>
              </Button>
              <Tooltip.Content>
                {muted ? "点击恢复盘中飞书推送" : "盘中临时静音 30 分钟"}
              </Tooltip.Content>
            </Tooltip>
          )}

          <Dropdown>
            <Button
              isIconOnly
              size="sm"
              variant="outline"
              className="h-8 w-8 rounded-lg"
              aria-label="切换外观主题"
            >
              {themeMode === "system" ? (
                <Monitor className="h-4 w-4 stroke-[1.5]" />
              ) : themeMode === "dark" ? (
                <Moon className="h-4 w-4 stroke-[1.5]" />
              ) : (
                <Sun className="h-4 w-4 stroke-[1.5]" />
              )}
            </Button>
            <Dropdown.Popover placement="bottom end">
              <Dropdown.Menu
                aria-label="主题外观模式"
                selectionMode="single"
                disallowEmptySelection
                selectedKeys={new Set([themeMode])}
                onSelectionChange={(keys) => {
                  const selected = Array.from(keys)[0] as ThemeMode | undefined;
                  if (selected) setThemeMode(selected);
                }}
              >
                <Dropdown.Item id="system" textValue="跟随系统">
                  <div className="flex items-center gap-2">
                    <Monitor className="h-4 w-4 stroke-[1.5] text-muted" />
                    <div className="flex flex-col">
                      <span className="text-sm">跟随系统</span>
                      <span className="text-xs text-muted">
                        当前{isDark ? "深色" : "浅色"}
                      </span>
                    </div>
                  </div>
                </Dropdown.Item>
                <Dropdown.Item id="light" textValue="白天模式">
                  <div className="flex items-center gap-2">
                    <Sun className="h-4 w-4 stroke-[1.5] text-muted" />
                    <span className="text-sm">白天模式</span>
                  </div>
                </Dropdown.Item>
                <Dropdown.Item id="dark" textValue="夜间模式">
                  <div className="flex items-center gap-2">
                    <Moon className="h-4 w-4 stroke-[1.5] text-muted" />
                    <span className="text-sm">夜间模式</span>
                  </div>
                </Dropdown.Item>
              </Dropdown.Menu>
            </Dropdown.Popover>
          </Dropdown>

          {onRefresh && (
            <Button
              size="sm"
              variant="primary"
              className="h-8 rounded-lg px-3 text-xs font-medium"
              isDisabled={isFetching}
              onPress={onRefresh}
            >
              <RefreshCw className={`h-3.5 w-3.5 stroke-[1.5] ${isFetching ? "animate-spin" : ""}`} />
              <span>刷新</span>
            </Button>
          )}
        </div>
      </div>

      {/* Benchmark Indices, Index Futures & Intraday Net Flow Ticker Strip */}
      {(benchEntries.length > 0 || futuresEntries.length > 0 || totalEstFlowYi !== null) && (
        <div className="border-t border-border/70 bg-surface/60">
          <div className="mx-auto flex max-w-[1600px] items-center gap-2 overflow-x-auto px-4 py-1.5 sm:px-6">
            {totalEstFlowYi !== null && (
              <div
                title="全池盘中主动流 + 真IOPV 修正估算净流（估算口径，不单独推飞书，次日 08:45 以官方份额实锤对照）"
                className="flex shrink-0 items-center gap-1.5 rounded-md border border-border bg-surface px-2.5 py-1 text-xs tabular-nums"
              >
                <span className="text-muted">全池估流(估)</span>
                <span
                  className={`font-mono font-semibold ${ashareTextClass(totalEstFlowYi)}`}
                >
                  {fmtSigned(totalEstFlowYi, 2, "亿")}
                </span>
                {estFlowPartial && (
                  <span className="rounded bg-[#d97706]/15 px-1 py-0 text-[10px] text-[#b45309] dark:text-[#e5a93c]">
                    含缺口
                  </span>
                )}
              </div>
            )}
            {benchEntries.map(({ key, data }) => (
              <div
                key={key}
                className="flex shrink-0 items-center gap-1.5 rounded-md border border-border/80 bg-surface px-2.5 py-1 text-xs tabular-nums"
              >
                <span className="text-muted">{data.name}</span>
                <span className="font-mono font-medium text-foreground">
                  {Number(data.price || 0).toFixed(2)}
                </span>
                <span className={`font-mono font-medium ${ashareTextClass(data.pct_chg)}`}>
                  {fmtSigned(data.pct_chg, 2, "%")}
                </span>
              </div>
            ))}
            {futuresEntries.length > 0 && (
              <>
                {benchEntries.length > 0 && (
                  <span
                    aria-hidden="true"
                    className="mx-0.5 h-4 w-px shrink-0 bg-border"
                  />
                )}
                {futuresEntries.map(({ sym, data }) => (
                  <div
                    key={sym}
                    title={`${data.name} · 30s ${fmtSigned(data.pct_30s, 2, "%")} · 60s基差变化 ${fmtSigned(data.delta_basis_60s, 2, "%")}`}
                    className="flex shrink-0 items-center gap-1.5 rounded-md border border-border/80 bg-surface-secondary/70 px-2.5 py-1 text-xs tabular-nums"
                  >
                    <span className="font-mono font-semibold text-foreground">{sym}</span>
                    <span className="font-mono text-muted">
                      {Number(data.price || 0).toFixed(1)}
                    </span>
                    <span className={`font-mono font-medium ${ashareTextClass(data.pct_chg)}`}>
                      {fmtSigned(data.pct_chg, 2, "%")}
                    </span>
                    <span className="font-mono text-[11px] text-muted">
                      基差{" "}
                      <span className={ashareTextClass(data.basis_pct)}>
                        {fmtSigned(data.basis_pct, 2, "%")}
                      </span>
                    </span>
                  </div>
                ))}
              </>
            )}
          </div>
        </div>
      )}
    </header>
  );
}
