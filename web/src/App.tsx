import React, { useCallback, useEffect, useState } from "react";
import { addToast, Tab, Tabs } from "@heroui/react";
import { Activity, BarChart3, Bell, Settings } from "lucide-react";
import { sentinelApi } from "./lib/api";
import type {
  ChartPeriod,
  DailySubPane,
  IntradaySeries,
  KlineSeries,
  LiveResponse,
  RealtimeQuote,
} from "./types/api";
import { TopNavbar, type ThemeMode } from "./components/TopNavbar";
import { ResonanceStrip } from "./components/ResonanceStrip";
import { EtfGridWall } from "./components/EtfGridWall";
import { ChartDetailModal } from "./components/ChartDetailModal";
import { ShareFlowPanel } from "./components/ShareFlowPanel";
import { AlertTimeline } from "./components/AlertTimeline";
import { SettingsPanel } from "./components/SettingsPanel";

export const App: React.FC = () => {
  const [activeTab, setActiveTab] = useState<string>("live");
  const [themeMode, setThemeMode] = useState<ThemeMode>(() => {
    const saved = localStorage.getItem("etf_theme_mode");
    return saved === "light" || saved === "dark" || saved === "system" ? saved : "system";
  });
  const [systemDark, setSystemDark] = useState<boolean>(() =>
    typeof window !== "undefined" && window.matchMedia
      ? window.matchMedia("(prefers-color-scheme: dark)").matches
      : true
  );
  const isDark = themeMode === "system" ? systemDark : themeMode === "dark";

  const [period, setPeriod] = useState<ChartPeriod>(
    () => (localStorage.getItem("etf_chart_period") as ChartPeriod) || "intraday"
  );
  const [dailySubPane, setDailySubPane] = useState<DailySubPane>(
    () => (localStorage.getItem("etf_daily_subpane") as DailySubPane) || "volume"
  );

  const [live, setLive] = useState<LiveResponse | null>(null);
  const [intradayMap, setIntradayMap] = useState<Record<string, IntradaySeries>>({});
  const [klineByPeriod, setKlineByPeriod] = useState<
    Record<string, Record<string, KlineSeries>>
  >({});
  const [klineLoading, setKlineLoading] = useState<boolean>(false);

  const [selectedGroup, setSelectedGroup] = useState<string>("ALL");
  const [detailCode, setDetailCode] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(false);

  useEffect(() => {
    if (!window.matchMedia) return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = (e: MediaQueryListEvent) => setSystemDark(e.matches);
    setSystemDark(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    const html = document.documentElement;
    html.classList.toggle("dark", isDark);
    html.style.colorScheme = isDark ? "dark" : "light";
    localStorage.setItem("etf_theme_mode", themeMode);
  }, [isDark, themeMode]);

  const handleChangePeriod = (p: ChartPeriod) => {
    setPeriod(p);
    localStorage.setItem("etf_chart_period", p);
  };

  const handleChangeDailySubPane = (s: DailySubPane) => {
    setDailySubPane(s);
    localStorage.setItem("etf_daily_subpane", s);
  };

  const fetchLiveAndSeries = useCallback(
    async (forceRefresh = false, activePeriod: ChartPeriod = period) => {
      if (forceRefresh) setLoading(true);
      try {
        if (activePeriod === "intraday") {
          const [liveRes, batchRes] = await Promise.all([
            sentinelApi.getLive(forceRefresh),
            sentinelApi.getIntradayBatch(),
          ]);
          setLive(liveRes);
          setIntradayMap(batchRes.items || {});
        } else {
          setKlineLoading((prev) => prev || !klineByPeriod[activePeriod]);
          const [liveRes, kRes] = await Promise.all([
            sentinelApi.getLive(forceRefresh),
            sentinelApi.getKlinesBatch(activePeriod, 160),
          ]);
          setLive(liveRes);
          setKlineByPeriod((prev) => ({ ...prev, [activePeriod]: kRes.items || {} }));
        }
      } catch (e: unknown) {
        if (forceRefresh) {
          addToast({
            title: "刷新行情数据失败",
            description: e instanceof Error ? e.message : String(e),
            color: "danger",
          });
        }
      } finally {
        setKlineLoading(false);
        if (forceRefresh) setLoading(false);
      }
    },
    [period, klineByPeriod]
  );

  // 切换周期或回到实时页时立即拉取对应周期数据
  useEffect(() => {
    if (activeTab !== "live") return;
    fetchLiveAndSeries(false, period);
    const intervalMs = period === "intraday" ? 8000 : period === "5m" || period === "15m" ? 15000 : 30000;
    const timer = window.setInterval(() => {
      fetchLiveAndSeries(false, period);
    }, intervalMs);
    return () => window.clearInterval(timer);
  }, [activeTab, period]);

  const handleToggleMute = async () => {
    try {
      const nextMins = live?.muted ? 0 : 30;
      const res = await sentinelApi.setMute(nextMins);
      addToast({
        title: res.muted ? "已开启盘中静音 30 分钟" : "已恢复盘中飞书推送",
        color: res.muted ? "warning" : "success",
      });
      fetchLiveAndSeries(false, period);
    } catch (e: unknown) {
      addToast({
        title: "操作失败",
        description: e instanceof Error ? e.message : String(e),
        color: "danger",
      });
    }
  };

  const currentKlineMap = period !== "intraday" ? klineByPeriod[period] || {} : {};
  const detailQuote: RealtimeQuote | null =
    (detailCode && live?.quotes?.find((q) => q.code === detailCode)) || null;

  return (
    <div className="min-h-screen bg-background text-foreground">
      <TopNavbar
        marketStatus={live?.market_status || "连接中..."}
        source={live?.source || "--"}
        lastPollAt={live?.last_poll_at || live?.now || ""}
        muted={Boolean(live?.muted)}
        feishuConfigured={Boolean(live?.feishu_configured)}
        backfillStatus={live?.backfill_status || ""}
        benchmarks={live?.benchmarks || {}}
        themeMode={themeMode}
        isDark={isDark}
        loading={loading}
        onChangeThemeMode={setThemeMode}
        onToggleMute={handleToggleMute}
        onRefresh={() => fetchLiveAndSeries(true, period)}
      />

      <main className="mx-auto max-w-[1600px] px-6 py-4">
        <Tabs
          aria-label="主导航标签"
          selectedKey={activeTab}
          onSelectionChange={(k) => setActiveTab(String(k))}
          color="primary"
          variant="underlined"
          classNames={{
            tabList: "gap-6 border-b border-divider w-full p-0",
            cursor: "w-full bg-foreground",
            tab: "max-w-fit px-1 h-11 text-sm font-medium",
          }}
        >
          <Tab
            key="live"
            title={
              <div className="flex items-center gap-2">
                <Activity className="h-4 w-4 stroke-[1.5]" />
                <span>多周期行情与共振墙</span>
              </div>
            }
          >
            <div className="mt-4 space-y-4">
              <ResonanceStrip
                groups={live?.groups || []}
                selectedGroup={selectedGroup}
                onSelectGroup={setSelectedGroup}
              />
              <EtfGridWall
                quotes={live?.quotes || []}
                period={period}
                onChangePeriod={handleChangePeriod}
                dailySubPane={dailySubPane}
                onChangeDailySubPane={handleChangeDailySubPane}
                klineLoading={klineLoading}
                intradayMap={intradayMap}
                klineMap={currentKlineMap}
                selectedGroup={selectedGroup}
                onSelectGroup={setSelectedGroup}
                onOpenDetail={(code) => setDetailCode(code)}
                isDark={isDark}
              />
            </div>
          </Tab>

          <Tab
            key="shares"
            title={
              <div className="flex items-center gap-2">
                <BarChart3 className="h-4 w-4 stroke-[1.5]" />
                <span>盘后官方份额复盘</span>
              </div>
            }
          >
            <div className="mt-4">
              <ShareFlowPanel isDark={isDark} />
            </div>
          </Tab>

          <Tab
            key="alerts"
            title={
              <div className="flex items-center gap-2">
                <Bell className="h-4 w-4 stroke-[1.5]" />
                <span>告警历史回放</span>
              </div>
            }
          >
            <div className="mt-4">
              <AlertTimeline />
            </div>
          </Tab>

          <Tab
            key="settings"
            title={
              <div className="flex items-center gap-2">
                <Settings className="h-4 w-4 stroke-[1.5]" />
                <span>阈值与飞书配置</span>
              </div>
            }
          >
            <div className="mt-4">
              <SettingsPanel onConfigSaved={() => fetchLiveAndSeries(true, period)} />
            </div>
          </Tab>
        </Tabs>
      </main>

      <ChartDetailModal
        isOpen={Boolean(detailCode)}
        quote={detailQuote}
        initialPeriod={period}
        initialSubPane={dailySubPane}
        intradayData={detailCode ? intradayMap[detailCode] : undefined}
        cachedKline={detailCode && period !== "intraday" ? currentKlineMap[detailCode] : undefined}
        isDark={isDark}
        onClose={() => setDetailCode(null)}
      />
    </div>
  );
};

export default App;
