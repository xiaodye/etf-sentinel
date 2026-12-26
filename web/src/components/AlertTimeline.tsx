import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button, ButtonGroup, Card, Chip, ListBox, Select, Spinner } from "@heroui/react";
import { Bell, CheckCircle2, RefreshCw, ShieldAlert, Zap } from "lucide-react";
import { sentinelApi } from "../lib/api";
import type { ActionPattern } from "../types/api";
import {
  ACTION_PATTERN_LABELS,
  actionPatternChipColor,
  ashareTextClass,
  attributionChipColor,
  describeAlertCategory,
  extractAlertShortMetrics,
  fmtSigned,
  formatActionPattern,
  formatAttribution,
  getSignalVisualStyle,
} from "../lib/format";

export type AlertLevelFilter = "" | "STRONG" | "WARN" | "HEALTH";
type TrackFilter = "ALL" | "nt" | "radar";
type PatternFilter = "ALL" | ActionPattern;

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

const TRACK_FILTER_OPTIONS: Array<{ key: TrackFilter; label: string }> = [
  { key: "ALL", label: "全部轨道" },
  { key: "nt", label: "国家队指纹" },
  { key: "radar", label: "极速行情雷达" },
];

const PATTERN_FILTER_OPTIONS: Array<{ id: PatternFilter; label: string }> = [
  { id: "ALL", label: "全部行为形态" },
  ...(Object.entries(ACTION_PATTERN_LABELS) as Array<[ActionPattern, string]>).map(
    ([id, label]) => ({ id, label })
  ),
];

export function AlertTimeline({ level, onChangeLevel }: AlertTimelineProps) {
  const [trackFilter, setTrackFilter] = useState<TrackFilter>("ALL");
  const [patternFilter, setPatternFilter] = useState<PatternFilter>("ALL");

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

  const alerts = useMemo(() => {
    let list = data?.alerts || [];
    if (trackFilter === "nt") {
      list = list.filter(
        (a) =>
          a.category === "SINGLE" ||
          a.category === "GROUP_RESONANCE" ||
          a.category === "CROSS_RESONANCE"
      );
    } else if (trackFilter === "radar") {
      list = list.filter(
        (a) => a.category === "FAST_SINGLE" || a.category === "FAST_RESONANCE"
      );
    }
    if (patternFilter !== "ALL") {
      list = list.filter((a) => String(a.metrics?.action_pattern || "") === patternFilter);
    }
    return list;
  }, [data?.alerts, trackFilter, patternFilter]);

  return (
    <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
      <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
        <div className="flex items-center gap-2">
          <Bell className="h-4 w-4 stroke-[1.75] text-foreground" />
          <span className="text-sm font-semibold text-foreground">
            盘中双轨异动与共振告警时间线
          </span>
          {(isLoading || isFetching) && <Spinner size="sm" />}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <ButtonGroup size="sm" variant="outline">
            {TRACK_FILTER_OPTIONS.map((opt) => (
              <Button
                key={opt.key}
                size="sm"
                variant={trackFilter === opt.key ? "primary" : "outline"}
                className="h-8 px-2.5 text-xs font-medium"
                onPress={() => setTrackFilter(opt.key)}
              >
                {opt.label}
              </Button>
            ))}
          </ButtonGroup>

          <Select
            aria-label="行为形态筛选"
            className="w-36"
            value={patternFilter}
            onChange={(key) => {
              if (key) setPatternFilter(String(key) as PatternFilter);
            }}
          >
            <Select.Trigger className="h-8 min-h-8 rounded-lg border border-border bg-surface px-2.5 text-xs">
              <Select.Value className="text-xs" />
              <Select.Indicator />
            </Select.Trigger>
            <Select.Popover>
              <ListBox>
                {PATTERN_FILTER_OPTIONS.map((opt) => (
                  <ListBox.Item key={opt.id} id={opt.id} textValue={opt.label}>
                    {opt.label}
                  </ListBox.Item>
                ))}
              </ListBox>
            </Select.Popover>
          </Select>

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
              交易时段触发极速急拉/急跌、短时放量或同指数共振时，将自动落库并通过 SSE 实时弹窗、同步推送至飞书。
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {alerts.map((a) => {
              const style = getSignalVisualStyle(a.level, a.direction);
              const cat = describeAlertCategory(a.category, a.direction, a.metrics);
              const shortM = extractAlertShortMetrics(a.metrics);
              const actionPattern =
                typeof a.metrics?.action_pattern === "string" ? a.metrics.action_pattern : "";
              const attribution =
                typeof a.metrics?.attribution === "string" ? a.metrics.attribution : "";
              const futuresRef =
                a.metrics?.futures_ref && typeof a.metrics.futures_ref === "object"
                  ? (a.metrics.futures_ref as Record<string, unknown>)
                  : null;
              const confidenceScore =
                typeof a.metrics?.confidence_score === "number"
                  ? a.metrics.confidence_score
                  : null;
              const ofiVal =
                typeof a.metrics?.ofi_60s === "number"
                  ? a.metrics.ofi_60s
                  : typeof a.metrics?.ofi_300s === "number"
                    ? a.metrics.ofi_300s
                    : null;
              const evidence = Array.isArray(a.metrics?.evidence)
                ? (a.metrics.evidence as unknown[]).filter(
                    (x): x is string => typeof x === "string" && x.length > 0
                  )
                : [];
              const hasShortMetrics =
                a.level !== "HEALTH" &&
                (shortM.pct30s !== null ||
                  shortM.pct60s !== null ||
                  shortM.volRatio !== null ||
                  ofiVal !== null ||
                  Boolean(futuresRef?.symbol));

              return (
                <div
                  key={a.id}
                  className={`rounded-xl border border-border border-l-4 bg-surface-secondary/40 p-3.5 ${style.leftAccentCls}`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <Chip
                        size="sm"
                        color={cat.chipColor}
                        variant="soft"
                        className="h-5 gap-1 px-2 text-[11px] font-semibold"
                      >
                        {cat.track === "fast" && <Zap className="h-3 w-3 stroke-[2]" />}
                        <span>{cat.label}</span>
                      </Chip>
                      {attribution && (
                        <Chip
                          size="sm"
                          color={attributionChipColor(attribution)}
                          variant="soft"
                          className="h-5 px-2 text-[11px] font-medium"
                        >
                          {formatAttribution(attribution)}
                        </Chip>
                      )}
                      {actionPattern && (
                        <Chip
                          size="sm"
                          color={actionPatternChipColor(actionPattern)}
                          variant="soft"
                          className="h-5 px-2 text-[11px] font-medium"
                        >
                          {formatActionPattern(actionPattern)}
                        </Chip>
                      )}
                      {confidenceScore !== null && confidenceScore > 0 && (
                        <Chip
                          size="sm"
                          color="accent"
                          variant="soft"
                          className="h-5 px-2 font-mono text-[11px] font-semibold"
                        >
                          置信度 {confidenceScore}/100
                        </Chip>
                      )}
                      <Chip
                        size="sm"
                        color={style.chipColor}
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

                  {hasShortMetrics && (
                    <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] tabular-nums">
                      {shortM.pct30s !== null && (
                        <span className="rounded-md border border-border bg-surface px-2 py-0.5 text-muted">
                          30s涨跌{" "}
                          <strong className={`font-mono ${ashareTextClass(shortM.pct30s)}`}>
                            {fmtSigned(shortM.pct30s, 2, "%")}
                          </strong>
                        </span>
                      )}
                      {shortM.pct60s !== null && (
                        <span className="rounded-md border border-border bg-surface px-2 py-0.5 text-muted">
                          60s涨跌{" "}
                          <strong className={`font-mono ${ashareTextClass(shortM.pct60s)}`}>
                            {fmtSigned(shortM.pct60s, 2, "%")}
                          </strong>
                        </span>
                      )}
                      {shortM.volRatio !== null && (
                        <span className="rounded-md border border-border bg-surface px-2 py-0.5 text-muted">
                          {shortM.volRatioLabel}{" "}
                          <strong className="font-mono text-foreground">
                            {shortM.volRatio.toFixed(2)}x
                          </strong>
                        </span>
                      )}
                      {ofiVal !== null && (
                        <span className="rounded-md border border-border bg-surface px-2 py-0.5 text-muted">
                          主动 OFI{" "}
                          <strong className={`font-mono ${ashareTextClass(ofiVal)}`}>
                            {fmtSigned(ofiVal, 2)}
                          </strong>
                        </span>
                      )}
                      {futuresRef && typeof futuresRef.symbol === "string" && (
                        <span className="rounded-md border border-border bg-surface px-2 py-0.5 text-muted">
                          期指 {futuresRef.symbol}{" "}
                          <strong
                            className={`font-mono ${ashareTextClass(Number(futuresRef.pct_60s || 0))}`}
                          >
                            60s {fmtSigned(Number(futuresRef.pct_60s || 0), 2, "%")}
                          </strong>{" "}
                          (基差Δ{" "}
                          {fmtSigned(Number(futuresRef.delta_basis_60s || 0), 2, "%")})
                        </span>
                      )}
                    </div>
                  )}

                  {evidence.length > 0 && (
                    <ul className="mt-2 space-y-0.5 rounded-lg border border-border/70 bg-surface/60 px-3 py-2 text-[11px] text-muted">
                      {evidence.map((ev, i) => (
                        <li key={i} className="leading-relaxed">
                          • {ev}
                        </li>
                      ))}
                    </ul>
                  )}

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
                        {a.official_day_flow_partial ? "（部分标的未更新/缺口）" : ""}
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
