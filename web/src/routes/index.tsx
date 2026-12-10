import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { Card, Spinner } from "@heroui/react";
import { ChartDetailModal } from "../components/ChartDetailModal";
import { EtfGridWall } from "../components/EtfGridWall";
import { ResonanceStrip } from "../components/ResonanceStrip";
import { sentinelApi } from "../lib/api";
import { useSseStatus } from "../lib/sse";
import { useTheme } from "../lib/theme";
import type { ChartPeriod, DailySubPane, RealtimeQuote } from "../types/api";

const VALID_PERIODS: ReadonlySet<string> = new Set([
  "intraday",
  "5m",
  "15m",
  "60m",
  "1d",
  "1w",
]);

const VALID_SUB_PANES: ReadonlySet<string> = new Set(["volume", "net_flow"]);

export interface LiveSearchParams {
  group?: string;
  code?: string;
  period?: ChartPeriod;
  subPane?: DailySubPane;
}

export const Route = createFileRoute("/")({
  validateSearch: (search: Record<string, unknown>): LiveSearchParams => {
    const group =
      typeof search.group === "string" && search.group.trim() && search.group !== "ALL"
        ? search.group.trim()
        : undefined;
    const rawCode = search.code;
    const code =
      (typeof rawCode === "string" || typeof rawCode === "number") &&
      String(rawCode).trim()
        ? String(rawCode).trim()
        : undefined;
    const period =
      typeof search.period === "string" &&
      VALID_PERIODS.has(search.period) &&
      search.period !== "intraday"
        ? (search.period as ChartPeriod)
        : undefined;
    const subPane =
      typeof search.subPane === "string" &&
      VALID_SUB_PANES.has(search.subPane) &&
      search.subPane !== "volume"
        ? (search.subPane as DailySubPane)
        : undefined;

    return {
      ...(group ? { group } : {}),
      ...(code ? { code } : {}),
      ...(period ? { period } : {}),
      ...(subPane ? { subPane } : {}),
    };
  },
  component: LiveDashboardPage,
});

function LiveDashboardPage() {
  const { isDark } = useTheme();
  const { isFallbackPolling } = useSseStatus();
  const search = Route.useSearch();
  const navigate = Route.useNavigate();

  const selectedGroup = search.group || "ALL";
  const detailCode = search.code || null;
  const period: ChartPeriod = search.period || "intraday";
  const dailySubPane: DailySubPane = search.subPane || "volume";

  const {
    data: live,
    isLoading: liveLoading,
    isError: liveError,
    error,
  } = useQuery({
    queryKey: ["live"],
    queryFn: () => sentinelApi.getLive(false),
    refetchInterval: isFallbackPolling ? 8_000 : false,
  });

  const { data: intradayBatch } = useQuery({
    queryKey: ["intraday-batch"],
    queryFn: sentinelApi.getIntradayBatch,
    enabled: period === "intraday" || Boolean(detailCode),
    refetchInterval: isFallbackPolling ? 12_000 : 20_000,
  });

  const klineRefetchMs =
    period === "5m" || period === "15m" ? 15_000 : period === "60m" ? 30_000 : 60_000;

  const { data: klineBatch, isFetching: klineLoading } = useQuery({
    queryKey: ["klines-batch", period],
    queryFn: () =>
      sentinelApi.getKlinesBatch(period as Exclude<ChartPeriod, "intraday">, 160),
    enabled: period !== "intraday",
    staleTime: period === "5m" || period === "15m" ? 12_000 : 45_000,
    refetchInterval: klineRefetchMs,
  });

  const intradayMap = intradayBatch?.items || {};
  const currentKlineMap = period !== "intraday" ? klineBatch?.items || {} : {};

  const handleSelectGroup = (grp: string) => {
    void navigate({
      search: (prev) => ({
        ...prev,
        group: grp === "ALL" ? undefined : grp,
      }),
      replace: true,
    });
  };

  const handleChangePeriod = (nextPeriod: ChartPeriod) => {
    void navigate({
      search: (prev) => ({
        ...prev,
        period: nextPeriod === "intraday" ? undefined : nextPeriod,
        subPane: nextPeriod === "1d" ? prev.subPane : undefined,
      }),
      replace: true,
    });
  };

  const handleChangeDailySubPane = (nextSubPane: DailySubPane) => {
    void navigate({
      search: (prev) => ({
        ...prev,
        subPane: nextSubPane === "volume" ? undefined : nextSubPane,
      }),
      replace: true,
    });
  };

  const handleOpenDetail = (code: string | null) => {
    void navigate({
      search: (prev) => ({
        ...prev,
        code: code || undefined,
      }),
      replace: true,
    });
  };

  const detailQuote: RealtimeQuote | null =
    (detailCode && live?.quotes?.find((q) => q.code === detailCode)) || null;

  if (liveLoading && !live) {
    return (
      <div className="flex min-h-[320px] items-center justify-center gap-3 text-sm text-muted">
        <Spinner size="sm" />
        <span>正在拉取国家队宽基实时行情...</span>
      </div>
    );
  }

  if (liveError && !live) {
    return (
      <Card className="border border-danger/30 bg-danger/5 p-5 text-sm text-danger shadow-none">
        加载实时行情失败：{error instanceof Error ? error.message : String(error)}
      </Card>
    );
  }

  return (
    <section className="space-y-4">
      <ResonanceStrip
        groups={live?.groups || []}
        selectedGroup={selectedGroup}
        onSelectGroup={handleSelectGroup}
      />

      <EtfGridWall
        quotes={live?.quotes || []}
        period={period}
        onChangePeriod={handleChangePeriod}
        dailySubPane={dailySubPane}
        onChangeDailySubPane={handleChangeDailySubPane}
        klineLoading={period !== "intraday" && klineLoading}
        intradayMap={intradayMap}
        klineMap={currentKlineMap}
        selectedGroup={selectedGroup}
        onSelectGroup={handleSelectGroup}
        onOpenDetail={(code) => handleOpenDetail(code)}
        isDark={isDark}
      />

      <ChartDetailModal
        isOpen={Boolean(detailCode && detailQuote)}
        quote={detailQuote}
        initialPeriod={period}
        initialSubPane={dailySubPane}
        intradayData={detailCode ? intradayMap[detailCode] : undefined}
        cachedKline={
          detailCode && period !== "intraday" ? currentKlineMap[detailCode] : undefined
        }
        isDark={isDark}
        onClose={() => handleOpenDetail(null)}
      />
    </section>
  );
}
