import React, { useCallback, useEffect, useState } from "react";
import { addToast, Tab, Tabs } from "@heroui/react";
import { Activity, BarChart3, Bell, Settings } from "lucide-react";
import { sentinelApi } from "./lib/api";
import type { IntradaySeries, LiveResponse, RealtimeQuote } from "./types/api";
import { TopNavbar } from "./components/TopNavbar";
import { ResonanceStrip } from "./components/ResonanceStrip";
import { EtfGridWall } from "./components/EtfGridWall";
import { ChartDetailModal } from "./components/ChartDetailModal";
import { ShareFlowPanel } from "./components/ShareFlowPanel";
import { AlertTimeline } from "./components/AlertTimeline";
import { SettingsPanel } from "./components/SettingsPanel";

export const App: React.FC = () => {
  const [activeTab, setActiveTab] = useState<string>("live");
  const [isDark, setIsDark] = useState<boolean>(() => {
    const saved = localStorage.getItem("etf_theme");
    return saved ? saved === "dark" : true;
  });

  const [live, setLive] = useState<LiveResponse | null>(null);
  const [intradayMap, setIntradayMap] = useState<Record<string, IntradaySeries>>({});
  const [selectedGroup, setSelectedGroup] = useState<string>("ALL");
  const [detailCode, setDetailCode] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(false);

  useEffect(() => {
    const html = document.documentElement;
    if (isDark) {
      html.classList.add("dark");
    } else {
      html.classList.remove("dark");
    }
    localStorage.setItem("etf_theme", isDark ? "dark" : "light");
  }, [isDark]);

  const fetchLiveAll = useCallback(async (forceRefresh = false) => {
    if (forceRefresh) setLoading(true);
    try {
      const [liveRes, batchRes] = await Promise.all([
        sentinelApi.getLive(forceRefresh),
        sentinelApi.getIntradayBatch(),
      ]);
      setLive(liveRes);
      setIntradayMap(batchRes.items || {});
    } catch (e: unknown) {
      if (forceRefresh) {
        addToast({
          title: "刷新实时行情失败",
          description: e instanceof Error ? e.message : String(e),
          color: "danger",
        });
      }
    } finally {
      if (forceRefresh) setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchLiveAll(false);
    const timer = window.setInterval(() => {
      if (activeTab === "live") {
        fetchLiveAll(false);
      }
    }, 8000);
    return () => window.clearInterval(timer);
  }, [activeTab, fetchLiveAll]);

  const handleToggleMute = async () => {
    try {
      const nextMins = live?.muted ? 0 : 30;
      const res = await sentinelApi.setMute(nextMins);
      addToast({
        title: res.muted ? "已开启盘中静音 30 分钟" : "已恢复盘中飞书推送",
        color: res.muted ? "warning" : "success",
      });
      fetchLiveAll(false);
    } catch (e: unknown) {
      addToast({
        title: "操作失败",
        description: e instanceof Error ? e.message : String(e),
        color: "danger",
      });
    }
  };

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
        isDark={isDark}
        loading={loading}
        onToggleTheme={() => setIsDark((d) => !d)}
        onToggleMute={handleToggleMute}
        onRefresh={() => fetchLiveAll(true)}
      />

      <main className="mx-auto max-w-[1600px] px-4 py-4 sm:px-6">
        <Tabs
          aria-label="主导航标签"
          selectedKey={activeTab}
          onSelectionChange={(k) => setActiveTab(String(k))}
          color="primary"
          variant="underlined"
          classNames={{
            tabList: "gap-6 border-b border-divider w-full p-0",
            cursor: "w-full bg-primary",
            tab: "max-w-fit px-1 h-11 text-sm font-medium",
          }}
        >
          <Tab
            key="live"
            title={
              <div className="flex items-center gap-2">
                <Activity className="h-4 w-4" />
                <span>盘中实时分时墙</span>
              </div>
            }
          >
            <div className="mt-3 space-y-4">
              <ResonanceStrip
                groups={live?.groups || []}
                selectedGroup={selectedGroup}
                onSelectGroup={setSelectedGroup}
              />
              <EtfGridWall
                quotes={live?.quotes || []}
                intradayMap={intradayMap}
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
                <BarChart3 className="h-4 w-4" />
                <span>盘后官方份额复盘</span>
              </div>
            }
          >
            <div className="mt-3">
              <ShareFlowPanel isDark={isDark} />
            </div>
          </Tab>

          <Tab
            key="alerts"
            title={
              <div className="flex items-center gap-2">
                <Bell className="h-4 w-4" />
                <span>告警历史回放</span>
              </div>
            }
          >
            <div className="mt-3">
              <AlertTimeline />
            </div>
          </Tab>

          <Tab
            key="settings"
            title={
              <div className="flex items-center gap-2">
                <Settings className="h-4 w-4" />
                <span>阈值与飞书配置</span>
              </div>
            }
          >
            <div className="mt-3">
              <SettingsPanel onConfigSaved={() => fetchLiveAll(true)} />
            </div>
          </Tab>
        </Tabs>
      </main>

      <ChartDetailModal
        isOpen={Boolean(detailCode)}
        quote={detailQuote}
        seriesData={detailCode ? intradayMap[detailCode] : undefined}
        isDark={isDark}
        onClose={() => setDetailCode(null)}
      />
    </div>
  );
};

export default App;
