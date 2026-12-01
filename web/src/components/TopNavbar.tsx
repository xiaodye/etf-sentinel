import React from "react";
import {
  Button,
  Dropdown,
  DropdownItem,
  DropdownMenu,
  DropdownTrigger,
  Tooltip,
} from "@heroui/react";
import {
  BellOff,
  BellRing,
  Monitor,
  Moon,
  RefreshCw,
  ShieldCheck,
  Sun,
} from "lucide-react";
import type { BenchmarkQuote } from "../types/api";
import { ashareTextClass, fmtSigned } from "../lib/format";

export type ThemeMode = "system" | "light" | "dark";

interface TopNavbarProps {
  marketStatus: string;
  source: string;
  lastPollAt: string;
  muted: boolean;
  feishuConfigured: boolean;
  backfillStatus: string;
  benchmarks: Record<string, BenchmarkQuote>;
  themeMode: ThemeMode;
  isDark: boolean;
  loading: boolean;
  onChangeThemeMode: (mode: ThemeMode) => void;
  onToggleMute: () => void;
  onRefresh: () => void;
}

const BENCH_ORDER = ["SSE", "HS300", "CSI500", "CSI1000", "CHINEXT", "STAR50"];

export const TopNavbar: React.FC<TopNavbarProps> = ({
  marketStatus,
  source,
  lastPollAt,
  muted,
  feishuConfigured,
  backfillStatus,
  benchmarks,
  themeMode,
  isDark,
  loading,
  onChangeThemeMode,
  onToggleMute,
  onRefresh,
}) => {
  const isTrading = marketStatus.includes("交易中") || marketStatus.includes("竞价");

  return (
    <header className="sticky top-0 z-40 w-full border-b border-divider bg-background/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-6 py-3">
        {/* Flat Monochrome Brand + Live Dot */}
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-foreground text-background">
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
          <div>
            <div className="flex items-center gap-2">
              <span className="text-base font-medium tracking-tight">ETF Sentinel</span>
              <span className="inline-flex items-center gap-1.5 text-xs text-default-500">
                <span className="relative flex h-1.5 w-1.5">
                  {isTrading && (
                    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#e5484d] opacity-75" />
                  )}
                  <span
                    className={`relative inline-flex h-1.5 w-1.5 rounded-full ${
                      isTrading ? "bg-[#e5484d]" : "bg-default-400"
                    }`}
                  />
                </span>
                <span>{marketStatus || "连接中"}</span>
              </span>
            </div>
            <p className="text-xs text-default-400 tabular-nums">
              国家队宽基资金与共振监控 · 更新于 {lastPollAt ? lastPollAt.slice(11) : "--"}
            </p>
          </div>
        </div>

        {/* Benchmark Ticker Strip */}
        <div className="hidden xl:flex flex-wrap items-center gap-2">
          {BENCH_ORDER.map((key) => {
            const b = benchmarks?.[key];
            if (!b) return null;
            return (
              <div
                key={key}
                className="flex items-center gap-2 rounded-lg border border-divider bg-content1 px-3 py-1.5 text-xs tabular-nums"
              >
                <span className="text-default-400">{b.name}</span>
                <span className="font-mono font-medium text-foreground">
                  {Number(b.price || 0).toFixed(2)}
                </span>
                <span className={`font-mono font-medium ${ashareTextClass(b.pct_chg)}`}>
                  {fmtSigned(b.pct_chg, 2, "%")}
                </span>
              </div>
            );
          })}
        </div>

        {/* Right Controls (uniform h-8, stroke-1.5, quiet chrome) */}
        <div className="flex items-center gap-2">
          {backfillStatus === "running" && (
            <span className="text-xs font-mono text-[#d97706] dark:text-[#e5a93c]">
              历史回填中
            </span>
          )}

          <Tooltip content={`当前活跃数据源: ${source || "检测中"}`}>
            <div className="hidden sm:flex items-center gap-2 px-2 text-xs text-default-500">
              <ShieldCheck className="h-4 w-4 stroke-[1.5] text-default-400" />
              <span>{feishuConfigured ? "飞书已连通" : "待配飞书密钥"}</span>
            </div>
          </Tooltip>

          <Tooltip content={muted ? "点击恢复盘中飞书推送" : "盘中临时静音 30 分钟"}>
            <Button
              size="sm"
              variant="bordered"
              color={muted ? "danger" : "default"}
              className="h-8 rounded-lg border-divider text-xs font-normal"
              startContent={
                muted ? (
                  <BellOff className="h-4 w-4 stroke-[1.5]" />
                ) : (
                  <BellRing className="h-4 w-4 stroke-[1.5] text-default-500" />
                )
              }
              onPress={onToggleMute}
            >
              {muted ? "静音中" : "静音 30 分"}
            </Button>
          </Tooltip>

          <Dropdown placement="bottom-end">
            <DropdownTrigger>
              <Button
                isIconOnly
                size="sm"
                variant="bordered"
                className="h-8 w-8 rounded-lg border-divider text-default-500"
                aria-label="切换外观主题"
                title={
                  themeMode === "system"
                    ? `跟随系统（当前：${isDark ? "深色" : "浅色"}）`
                    : themeMode === "dark"
                    ? "夜间模式"
                    : "白天模式"
                }
              >
                {themeMode === "system" ? (
                  <Monitor className="h-4 w-4 stroke-[1.5]" />
                ) : themeMode === "dark" ? (
                  <Moon className="h-4 w-4 stroke-[1.5]" />
                ) : (
                  <Sun className="h-4 w-4 stroke-[1.5]" />
                )}
              </Button>
            </DropdownTrigger>
            <DropdownMenu
              aria-label="主题外观模式"
              selectionMode="single"
              disallowEmptySelection
              selectedKeys={new Set([themeMode])}
              onSelectionChange={(keys) => {
                const selected = Array.from(keys)[0] as ThemeMode;
                if (selected) onChangeThemeMode(selected);
              }}
            >
              <DropdownItem
                key="system"
                startContent={<Monitor className="h-4 w-4 stroke-[1.5] text-default-500" />}
                description={`自动匹配系统（当前${isDark ? "深色" : "浅色"}）`}
              >
                跟随系统
              </DropdownItem>
              <DropdownItem
                key="light"
                startContent={<Sun className="h-4 w-4 stroke-[1.5] text-default-500" />}
              >
                白天模式
              </DropdownItem>
              <DropdownItem
                key="dark"
                startContent={<Moon className="h-4 w-4 stroke-[1.5] text-default-500" />}
              >
                夜间模式
              </DropdownItem>
            </DropdownMenu>
          </Dropdown>

          <Button
            size="sm"
            color="primary"
            variant="solid"
            className="h-8 rounded-lg px-4 text-xs font-medium shadow-none"
            isLoading={loading}
            startContent={
              !loading ? <RefreshCw className="h-4 w-4 stroke-[1.5]" /> : undefined
            }
            onPress={onRefresh}
          >
            刷新
          </Button>
        </div>
      </div>
    </header>
  );
};
