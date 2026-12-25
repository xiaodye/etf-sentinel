import { useEffect, useRef, useState } from "react";
import { Button, Chip, Dropdown, Popover, Tooltip } from "@heroui/react";
import { Link, useRouterState } from "@tanstack/react-router";
import {
  Activity,
  AlertTriangle,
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
import type { BenchmarkQuote, DegradedItem, HealthResponse, LiveResponse } from "../types/api";
import { ashareTextClass, fmtSigned } from "../lib/format";
import type { SseConnectionState } from "../lib/sse";
import { useTheme, type ThemeMode } from "../lib/theme";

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
  "A500",
] as const;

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
  const [degradedOpen, setDegradedOpen] = useState(false);
  const degradedPinnedRef = useRef(false);
  const closeTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setMounted(true);
    return () => {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
      }
    };
  }, []);

  const marketStatus = live?.market_status || health?.market_status || "连接中...";
  const source = live?.source || health?.source || "--";
  const lastPollAt = live?.last_poll_at || health?.last_poll_at || live?.now || health?.now || "";
  const backfillStatus = live?.backfill_status || health?.backfill_status || "";
  const feishuConfigured = Boolean(live?.feishu_configured ?? health?.feishu_configured);
  const muted = Boolean(live?.muted ?? health?.muted);
  const degradedItems: DegradedItem[] = live?.degraded_items ?? health?.degraded_items ?? [];
  const benchmarks: Record<string, BenchmarkQuote> = live?.benchmarks || {};
  const isTrading = marketStatus.includes("交易中") || marketStatus.includes("竞价");

  useEffect(() => {
    if (degradedItems.length === 0) {
      degradedPinnedRef.current = false;
      setDegradedOpen(false);
    }
  }, [degradedItems.length]);

  const cancelDegradedClose = () => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  };

  const handleDegradedMouseEnter = () => {
    cancelDegradedClose();
    setDegradedOpen(true);
  };

  const handleDegradedMouseLeave = () => {
    if (degradedPinnedRef.current) return;
    cancelDegradedClose();
    closeTimerRef.current = window.setTimeout(() => {
      setDegradedOpen(false);
    }, 180);
  };

  const benchEntries = BENCH_ORDER.map((key) => ({ key, data: benchmarks[key] })).filter(
    (entry): entry is { key: (typeof BENCH_ORDER)[number]; data: BenchmarkQuote } =>
      Boolean(entry.data)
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
          {degradedItems.length > 0 && (
            <Popover
              isOpen={degradedOpen}
              onOpenChange={(open) => {
                cancelDegradedClose();
                if (!open) degradedPinnedRef.current = false;
                setDegradedOpen(open);
              }}
            >
              <Popover.Trigger
                onMouseEnter={handleDegradedMouseEnter}
                onMouseLeave={handleDegradedMouseLeave}
              >
                <Button
                  size="sm"
                  variant="outline"
                  aria-label={`系统降级提示：当前 ${degradedItems.length} 项`}
                  className="h-8 gap-1.5 rounded-lg border-[#d97706]/40 bg-[#d97706]/10 px-2.5 text-xs font-medium text-[#b45309] hover:bg-[#d97706]/15 dark:border-[#e5a93c]/40 dark:bg-[#e5a93c]/12 dark:text-[#e5a93c] dark:hover:bg-[#e5a93c]/20"
                  onPress={() => {
                    cancelDegradedClose();
                    const next = !degradedPinnedRef.current;
                    degradedPinnedRef.current = next;
                    setDegradedOpen(next);
                  }}
                >
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0 stroke-[1.75]" />
                  <span>
                    {degradedItems.length === 1
                      ? degradedItems[0].label
                      : `降级 ${degradedItems.length} 项`}
                  </span>
                  {degradedItems.length > 1 && (
                    <span className="hidden 2xl:inline font-normal opacity-85">
                      · {degradedItems[0].label}
                    </span>
                  )}
                </Button>
              </Popover.Trigger>
              <Popover.Content
                placement="bottom end"
                onMouseEnter={handleDegradedMouseEnter}
                onMouseLeave={handleDegradedMouseLeave}
                className="w-80 sm:w-96 rounded-xl border border-border bg-surface p-0 shadow-lg"
              >
                <Popover.Dialog className="p-0 outline-none">
                  <div className="flex items-center justify-between border-b border-border px-4 py-3">
                    <div className="flex items-center gap-2">
                      <AlertTriangle className="h-4 w-4 shrink-0 text-[#d97706] dark:text-[#e5a93c]" />
                      <Popover.Heading className="text-sm font-semibold text-foreground">
                        系统降级诊断 ({degradedItems.length})
                      </Popover.Heading>
                    </div>
                    <span className="font-mono text-[11px] text-muted">仅看板常驻提示</span>
                  </div>
                  <div className="max-h-80 divide-y divide-border overflow-y-auto">
                    {degradedItems.map((item) => {
                      const isWarn = item.severity === "warning";
                      return (
                        <div key={item.code} className="space-y-1 px-4 py-3">
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-1.5">
                              <span
                                className={`h-2 w-2 shrink-0 rounded-full ${
                                  isWarn
                                    ? "bg-[#d97706] dark:bg-[#e5a93c]"
                                    : "bg-sky-500 dark:bg-sky-400"
                                }`}
                              />
                              <span className="text-xs font-semibold text-foreground">
                                {item.label}
                              </span>
                            </div>
                            <span className="rounded bg-surface-secondary px-1.5 py-0.5 font-mono text-[10px] text-muted">
                              {item.code}
                            </span>
                          </div>
                          <p className="pl-3.5 text-xs leading-relaxed text-muted">
                            {item.detail}
                          </p>
                        </div>
                      );
                    })}
                  </div>
                  <div className="border-t border-border bg-surface-secondary/40 px-4 py-2 text-[11px] text-muted">
                    非致命降级不打扰飞书；仅东财主力流在交易时段连续不可用满 30 分钟时推送每日一次健康提醒。
                  </div>
                </Popover.Dialog>
              </Popover.Content>
            </Popover>
          )}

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

      {/* 8 Benchmark Indices Ticker Strip */}
      {benchEntries.length > 0 && (
        <div className="border-t border-border/70 bg-surface/60">
          <div className="mx-auto flex max-w-[1600px] items-center gap-2 overflow-x-auto px-4 py-1.5 sm:px-6">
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
          </div>
        </div>
      )}
    </header>
  );
}
