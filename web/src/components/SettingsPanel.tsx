import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Card, Spinner } from "@heroui/react";
import { sentinelApi } from "../lib/api";
import { FeishuSettingsCard } from "./settings/FeishuSettingsCard";
import { ThresholdsSettingsCard } from "./settings/ThresholdsSettingsCard";
import { WatchlistSettingsCard } from "./settings/WatchlistSettingsCard";

const DEFAULT_GROUPS = [
  "HS300",
  "SSE50",
  "CSI500",
  "CSI1000",
  "CHINEXT",
  "STAR50",
  "SZ100",
  "SSE180",
  "SSE180FIN",
  "CSI800",
  "MSCIA50",
];

export function SettingsPanel() {
  const queryClient = useQueryClient();

  const { data: cfg, isLoading, isError, error } = useQuery({
    queryKey: ["config"],
    queryFn: sentinelApi.getConfig,
    staleTime: 30_000,
  });

  const refreshAfterSave = (forceRefreshLive = false) => {
    void queryClient.invalidateQueries({ queryKey: ["config"] });
    void queryClient.invalidateQueries({ queryKey: ["health"] });
    void queryClient.invalidateQueries({ queryKey: ["intraday-batch"] });
    void queryClient.invalidateQueries({ queryKey: ["klines-batch"] });
    if (forceRefreshLive) {
      void sentinelApi
        .getLive(true)
        .then((fresh) => {
          queryClient.setQueryData(["live"], fresh);
        })
        .catch(() => {
          void queryClient.invalidateQueries({ queryKey: ["live"] });
        });
    } else {
      void queryClient.invalidateQueries({ queryKey: ["live"] });
    }
  };

  if (isLoading && !cfg) {
    return (
      <div className="flex min-h-[280px] items-center justify-center gap-3 text-sm text-muted">
        <Spinner size="sm" />
        <span>正在读取系统配置...</span>
      </div>
    );
  }

  if (isError && !cfg) {
    return (
      <Card className="border border-danger/30 bg-danger/5 p-5 text-sm text-danger shadow-none">
        读取配置失败：{error instanceof Error ? error.message : String(error)}
      </Card>
    );
  }

  if (!cfg) return null;

  const groups = cfg.benchmark_groups?.length ? cfg.benchmark_groups : DEFAULT_GROUPS;

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <FeishuSettingsCard feishu={cfg.feishu} onSaved={() => refreshAfterSave(false)} />
        <ThresholdsSettingsCard
          initialThresholds={cfg.thresholds}
          onSaved={() => refreshAfterSave(false)}
        />
      </div>

      <WatchlistSettingsCard
        initialWatchlist={cfg.watchlist || []}
        groups={groups}
        onSaved={() => refreshAfterSave(true)}
      />
    </div>
  );
}
