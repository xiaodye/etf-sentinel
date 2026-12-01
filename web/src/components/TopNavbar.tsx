import React from "react";
import {
  Button,
  Chip,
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
  Radio,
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
    <header className="sticky top-0 z-40 w-full border-b border-divider bg-background/80 backdrop-blur-xl">
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        {/* Brand */}
        <div className="flex items-center gap-3">
          <div className="relative flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-rose-500 to-amber-500 text-white shadow-md shadow-rose-500/20">
            <Radio className="h-5 w-5" />
            {isTrading && (
              <span className="absolute -right-0.5 -top-0.5 flex h-2.5 w-2.5">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-rose-400 opacity-75" />
                <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-rose-500" />
              </span>
            )}
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-base font-bold tracking-tight">ETF Sentinel</span>
              <Chip
                size="sm"
                variant="flat"
                color={isTrading ? "danger" : "default"}
                className="h-5 text-[11px] font-medium"
              >
                {marketStatus || "连接中"}
              </Chip>
            </div>
            <p className="text-xs text-default-500">
              A股国家队宽基流向 &amp; 大单共振监控 · 更新于 {lastPollAt ? lastPollAt.slice(11) : "--"}
            </p>
          </div>
        </div>

        {/* Benchmark Ticker Strip */}
        <div className="hidden xl:flex items-center gap-2 flex-wrap">
          {BENCH_ORDER.map((key) => {
            const b = benchmarks?.[key];
            if (!b) return null;
            return (
              <div
                key={key}
                className="flex items-center gap-1.5 rounded-lg border border-default-200/70 bg-content1/70 px-2.5 py-1 text-xs tabular-nums"
              >
                <span className="text-default-500 font-medium">{b.name}</span>
                <span className="font-semibold">{Number(b.price || 0).toFixed(2)}</span>
                <span className={`font-semibold ${ashareTextClass(b.pct_chg)}`}>
                  {fmtSigned(b.pct_chg, 2, "%")}
                </span>
              </div>
            );
          })}
        </div>

        {/* Right Controls */}
        <div className="flex items-center gap-2">
          {backfillStatus === "running" && (
            <Chip size="sm" color="warning" variant="dot" className="text-xs">
              历史回填中
            </Chip>
          )}
          <Tooltip content={`当前活跃数据源: ${source || "检测中"}`}>
            <Chip
              size="sm"
              variant="flat"
              color={feishuConfigured ? "primary" : "warning"}
              startContent={<ShieldCheck className="ml-1 h-3.5 w-3.5" />}
              className="hidden sm:inline-flex"
            >
              {feishuConfigured ? "飞书单聊已连通" : "飞书待配密钥"}
            </Chip>
          </Tooltip>

          <Tooltip content={muted ? "点击恢复盘中飞书推送" : "盘中临时静音 30 分钟"}>
            <Button
              size="sm"
              variant={muted ? "flat" : "bordered"}
              color={muted ? "danger" : "default"}
              startContent={muted ? <BellOff className="h-4 w-4" /> : <BellRing className="h-4 w-4" />}
              onPress={onToggleMute}
            >
              {muted ? "静音中" : "静音30分"}
            </Button>
          </Tooltip>

          <Dropdown placement="bottom-end">
            <DropdownTrigger>
              <Button
                isIconOnly
                size="sm"
                variant="bordered"
                aria-label="切换外观主题"
                title={
                  themeMode === "system"
                    ? `跟随系统（当前：${isDark ? "深色" : "浅色"}）`
                    : themeMode === "dark"
                    ? "深色模式"
                    : "浅色模式"
                }
              >
                {themeMode === "system" ? (
                  <Monitor className="h-4 w-4 text-primary" />
                ) : themeMode === "dark" ? (
                  <Moon className="h-4 w-4 text-indigo-400" />
                ) : (
                  <Sun className="h-4 w-4 text-amber-500" />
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
                startContent={<Monitor className="h-4 w-4 text-primary" />}
                description={`自动匹配系统（当前${isDark ? "深色" : "浅色"}）`}
              >
                跟随系统
              </DropdownItem>
              <DropdownItem
                key="light"
                startContent={<Sun className="h-4 w-4 text-amber-500" />}
              >
                白天模式
              </DropdownItem>
              <DropdownItem
                key="dark"
                startContent={<Moon className="h-4 w-4 text-indigo-400" />}
              >
                夜间模式
              </DropdownItem>
            </DropdownMenu>
          </Dropdown>

          <Button
            size="sm"
            color="primary"
            variant="shadow"
            isLoading={loading}
            startContent={!loading ? <RefreshCw className="h-3.5 w-3.5" /> : undefined}
            onPress={onRefresh}
          >
            刷新
          </Button>
        </div>
      </div>
    </header>
  );
};
