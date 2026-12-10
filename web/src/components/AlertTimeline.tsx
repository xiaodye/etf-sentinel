import { useQuery } from "@tanstack/react-query";
import { Button, ButtonGroup, Card, Chip, Spinner } from "@heroui/react";
import { Bell, CheckCircle2, RefreshCw, ShieldAlert } from "lucide-react";
import { sentinelApi } from "../lib/api";
import { ashareTextClass, fmtSigned } from "../lib/format";

export type AlertLevelFilter = "" | "STRONG" | "WARN" | "HEALTH";

interface AlertTimelineProps {
  level: AlertLevelFilter;
  onChangeLevel: (lvl: AlertLevelFilter) => void;
}

const FILTER_OPTIONS: Array<{ key: AlertLevelFilter; label: string }> = [
  { key: "", label: "全部" },
  { key: "STRONG", label: "强信号 (STRONG)" },
  { key: "WARN", label: "单只异动 (WARN)" },
  { key: "HEALTH", label: "系统健康" },
];

export function AlertTimeline({ level, onChangeLevel }: AlertTimelineProps) {
  const {
    data,
    isLoading,
    isFetching,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ["alerts", level],
    queryFn: () => sentinelApi.getAlerts(level, 100),
    staleTime: 15_000,
  });

  const alerts = data?.alerts || [];

  return (
    <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
      <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
        <div className="flex items-center gap-2">
          <Bell className="h-4 w-4 stroke-[1.75] text-foreground" />
          <span className="text-sm font-semibold text-foreground">
            盘中异动与共振告警时间线
          </span>
          {(isLoading || isFetching) && <Spinner size="sm" />}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <ButtonGroup size="sm" variant="outline">
            {FILTER_OPTIONS.map((opt) => (
              <Button
                key={opt.key || "ALL"}
                size="sm"
                variant={level === opt.key ? "primary" : "outline"}
                className="h-8 px-3 text-xs font-medium"
                onPress={() => onChangeLevel(opt.key)}
              >
                {opt.label}
              </Button>
            ))}
          </ButtonGroup>

          <Button
            isIconOnly
            size="sm"
            variant="outline"
            className="h-8 w-8 rounded-lg"
            aria-label="刷新告警"
            isDisabled={isFetching}
            onPress={() => {
              void refetch();
            }}
          >
            <RefreshCw className={`h-3.5 w-3.5 stroke-[1.5] ${isFetching ? "animate-spin" : ""}`} />
          </Button>
        </div>
      </Card.Header>

      <Card.Content className="p-4">
        {isError ? (
          <div className="rounded-lg border border-danger/30 bg-danger/5 p-4 text-sm text-danger">
            加载告警记录失败：{error instanceof Error ? error.message : String(error)}
          </div>
        ) : alerts.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 text-center text-muted">
            <ShieldAlert className="mb-3 h-10 w-10 stroke-[1.25] opacity-40" />
            <p className="text-sm font-medium text-foreground">当前筛选条件下暂无告警记录</p>
            <p className="mt-1 max-w-md text-xs text-muted">
              交易时段触发短时爆量、大单流向或同指数共振时，将自动落库并通过 SSE 实时弹窗、同步推送至飞书。
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {alerts.map((a) => {
              let leftAccent = "border-l-border";
              let chipColor: "danger" | "success" | "warning" | "default" = "default";
              if (a.level === "STRONG") {
                if (a.direction === "SELL") {
                  leftAccent = "border-l-[#16a34a] dark:border-l-[#4cc38a]";
                  chipColor = "success";
                } else {
                  leftAccent = "border-l-[#dc2626] dark:border-l-[#e5484d]";
                  chipColor = "danger";
                }
              } else if (a.level === "WARN") {
                leftAccent = "border-l-[#d97706] dark:border-l-[#e5a93c]";
                chipColor = "warning";
              } else {
                leftAccent = "border-l-foreground/40";
                chipColor = "default";
              }

              return (
                <div
                  key={a.id}
                  className={`rounded-xl border border-border border-l-4 bg-surface-secondary/40 p-3.5 ${leftAccent}`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <Chip
                        size="sm"
                        color={chipColor}
                        variant="soft"
                        className="h-5 px-2 font-mono text-[11px] font-semibold"
                      >
                        {a.level} · {a.direction}
                      </Chip>
                      <span className="text-sm font-semibold text-foreground">{a.title}</span>
                    </div>

                    <div className="flex items-center gap-2">
                      {a.pushed ? (
                        <Chip
                          size="sm"
                          color="accent"
                          variant="soft"
                          className="h-5 gap-1 px-2 text-[11px]"
                        >
                          <CheckCircle2 className="h-3 w-3 stroke-[1.75]" />
                          <span>飞书已送达</span>
                        </Chip>
                      ) : (
                        <Chip size="sm" variant="soft" className="h-5 px-2 text-[11px] text-muted">
                          未推送 ({a.push_error || "静默"})
                        </Chip>
                      )}
                      <span className="font-mono text-xs text-muted tabular-nums">{a.ts}</span>
                    </div>
                  </div>

                  <p className="mt-2 whitespace-pre-line text-xs leading-relaxed text-foreground/85">
                    {a.summary}
                  </p>

                  <div className="mt-2.5 flex flex-wrap items-center gap-4 text-xs text-muted tabular-nums">
                    <span>
                      涉及标的：
                      <span className="font-mono text-foreground">
                        {(a.codes || []).join(", ") || "--"}
                      </span>
                    </span>
                    {a.index_group && (
                      <span>
                        指数分组：<span className="font-mono text-foreground">{a.index_group}</span>
                      </span>
                    )}
                    {a.official_day_flow_yi !== null && a.official_day_flow_yi !== undefined ? (
                      <span>
                        当日官方净申赎实锤：
                        <strong className={`font-mono ${ashareTextClass(a.official_day_flow_yi)}`}>
                          {fmtSigned(a.official_day_flow_yi, 2, " 亿元")}
                        </strong>
                      </span>
                    ) : (
                      <span>当日官方净申赎：待盘后披露核对</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card.Content>
    </Card>
  );
}
