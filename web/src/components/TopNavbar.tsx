import { useEffect, useState } from "react";
import { Button, Chip, Dropdown, Tooltip } from "@heroui/react";
import { Link, useRouterState } from "@tanstack/react-router";
import {
  Activity,
  BarChart3,
  Bell,
  Database,
  Monitor,
  Moon,
  RefreshCw,
  Settings,
  ShieldCheck,
  Sun,
} from "lucide-react";
import type { HealthResponse } from "../types/api";
import { useTheme, type ThemeMode } from "../lib/theme";

interface TopNavbarProps {
  health?: HealthResponse;
  isFetching?: boolean;
  onRefresh?: () => void;
}

const NAV_ITEMS = [
  { to: "/", label: "实时看盘", icon: Activity },
  { to: "/shares", label: "官方份额", icon: BarChart3 },
  { to: "/alerts", label: "异动回放", icon: Bell },
  { to: "/settings", label: "系统配置", icon: Settings },
] as const;

export function TopNavbar({ health, isFetching = false, onRefresh }: TopNavbarProps) {
  const { themeMode, isDark, setThemeMode } = useTheme();
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const marketStatus = health?.market_status || "连接中...";
  const source = health?.source || "--";
  const lastPollAt = health?.last_poll_at || health?.now || "";
  const backfillStatus = health?.backfill_status || "";
  const feishuConfigured = Boolean(health?.feishu_configured);
  const isTrading = marketStatus.includes("交易中") || marketStatus.includes("竞价");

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

        {/* Right Status & Theme Controls */}
        <div className="flex items-center gap-2">
          {backfillStatus && (
            <Chip
              size="sm"
              variant="soft"
              color={backfillStatus === "running" ? "warning" : "default"}
              className="hidden lg:inline-flex h-7 gap-1.5 px-2.5 text-xs font-mono"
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
              当前活跃数据源: {source || "检测中"} · 后端状态: {health?.status || "连接中"}
            </Tooltip.Content>
          </Tooltip>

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
    </header>
  );
}
