import React, { useEffect, useState } from "react";
import {
  addToast,
  Button,
  ButtonGroup,
  Card,
  CardBody,
  CardHeader,
  Chip,
  Spinner,
} from "@heroui/react";
import { Bell, CheckCircle2, RefreshCw, ShieldAlert } from "lucide-react";
import { sentinelApi } from "../lib/api";
import type { AlertItem } from "../types/api";
import { ashareTextClass, fmtSigned } from "../lib/format";

export const AlertTimeline: React.FC = () => {
  const [level, setLevel] = useState<string>("");
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [loading, setLoading] = useState(false);

  const loadAlerts = async (lvl = level) => {
    setLoading(true);
    try {
      const res = await sentinelApi.getAlerts(lvl, 100);
      setAlerts(res.alerts || []);
    } catch (e: unknown) {
      addToast({
        title: "加载告警记录失败",
        description: e instanceof Error ? e.message : String(e),
        color: "danger",
      });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAlerts(level);
  }, [level]);

  return (
    <Card className="border border-default-200/80" shadow="sm">
      <CardHeader className="flex flex-wrap items-center justify-between gap-3 border-b border-divider px-4 py-3">
        <div className="flex items-center gap-2">
          <Bell className="h-4 w-4 text-primary" />
          <span className="text-sm font-bold">盘中异动与共振告警时间线</span>
          {loading && <Spinner size="sm" />}
        </div>

        <div className="flex items-center gap-2">
          <ButtonGroup size="sm" variant="bordered">
            {[
              { k: "", label: "全部" },
              { k: "STRONG", label: "强共振 (STRONG)" },
              { k: "WARN", label: "单只异动 (WARN)" },
              { k: "HEALTH", label: "健康监控" },
            ].map((it) => (
              <Button
                key={it.k}
                color={level === it.k ? "primary" : "default"}
                variant={level === it.k ? "flat" : "bordered"}
                onPress={() => setLevel(it.k)}
              >
                {it.label}
              </Button>
            ))}
          </ButtonGroup>

          <Button
            size="sm"
            variant="light"
            isIconOnly
            aria-label="刷新告警"
            onPress={() => loadAlerts(level)}
          >
            <RefreshCw className="h-4 w-4" />
          </Button>
        </div>
      </CardHeader>

      <CardBody className="p-4">
        {alerts.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 text-center text-default-400">
            <ShieldAlert className="mb-3 h-10 w-10 opacity-40" />
            <p className="text-sm font-medium">当前筛选条件下暂无告警记录</p>
            <p className="mt-1 text-xs">
              交易时段触发短时爆量、大单流向或同指数共振时，将自动落库并同步推送到你的飞书单聊。
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {alerts.map((a) => {
              let leftAccent = "border-l-default-400";
              if (a.level === "STRONG") {
                leftAccent = a.direction === "SELL" ? "border-l-emerald-500" : "border-l-rose-500";
              } else if (a.level === "WARN") {
                leftAccent = "border-l-amber-500";
              }

              return (
                <div
                  key={a.id}
                  className={`rounded-xl border border-default-200/80 border-l-4 bg-default-50/40 p-3.5 ${leftAccent}`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Chip
                        size="sm"
                        color={
                          a.level === "STRONG"
                            ? a.direction === "SELL"
                              ? "success"
                              : "danger"
                            : "warning"
                        }
                        variant="flat"
                        className="h-5 text-[11px] font-semibold"
                      >
                        {a.level} · {a.direction}
                      </Chip>
                      <span className="text-sm font-bold">{a.title}</span>
                    </div>

                    <div className="flex items-center gap-2">
                      {a.pushed ? (
                        <Chip
                          size="sm"
                          color="primary"
                          variant="flat"
                          startContent={<CheckCircle2 className="ml-1 h-3 w-3" />}
                          className="h-5 text-[11px]"
                        >
                          飞书已送达
                        </Chip>
                      ) : (
                        <Chip size="sm" variant="flat" className="h-5 text-[11px] text-default-400">
                          未推送 ({a.push_error || "静默"})
                        </Chip>
                      )}
                      <span className="font-mono text-xs text-default-400">{a.ts}</span>
                    </div>
                  </div>

                  <p className="mt-2 text-xs leading-relaxed text-default-600">{a.summary}</p>

                  <div className="mt-2.5 flex flex-wrap items-center gap-3 text-xs text-default-400 tabular-nums">
                    <span>涉及标的：{(a.codes || []).join(", ") || "--"}</span>
                    {a.official_day_flow_yi !== null && a.official_day_flow_yi !== undefined ? (
                      <span>
                        当日官方份额实锤：
                        <b className={ashareTextClass(a.official_day_flow_yi)}>
                          {fmtSigned(a.official_day_flow_yi, 2, " 亿元")}
                        </b>
                      </span>
                    ) : (
                      <span>当日官方份额：待盘后披露核对</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </CardBody>
    </Card>
  );
};
