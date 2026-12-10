import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { Card, Spinner } from "@heroui/react";
import { ChartDetailModal } from "../components/ChartDetailModal";
import { EtfGridWall } from "../components/EtfGridWall";
import { ResonanceStrip } from "../components/ResonanceStrip";
import { sentinelApi } from "../lib/api";
import { useSseStatus } from "../lib/sse";
import { useTheme } from "../lib/theme";
import type { RealtimeQuote } from "../types/api";

export interface LiveSearchParams {
  group?: string;
  code?: string;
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
    return {
      ...(group ? { group } : {}),
      ...(code ? { code } : {}),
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
    refetchInterval: isFallbackPolling ? 12_000 : 20_000,
  });

  const intradayMap = intradayBatch?.items || {};

  const handleSelectGroup = (grp: string) => {
    void navigate({
      search: (prev) => ({
        ...prev,
        group: grp === "ALL" ? undefined : grp,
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
        intradayMap={intradayMap}
        selectedGroup={selectedGroup}
        onSelectGroup={handleSelectGroup}
        onOpenDetail={(code) => handleOpenDetail(code)}
        isDark={isDark}
      />

      <ChartDetailModal
        isOpen={Boolean(detailCode && detailQuote)}
        quote={detailQuote}
        intradayData={detailCode ? intradayMap[detailCode] : undefined}
        isDark={isDark}
        onClose={() => handleOpenDetail(null)}
      />
    </section>
  );
}
