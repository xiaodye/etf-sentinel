import React, { useEffect, useState } from "react";
import {
  addToast,
  Button,
  ButtonGroup,
  Card,
  CardBody,
  CardHeader,
  Spinner,
} from "@heroui/react";
import { RefreshCw, ShieldAlert } from "lucide-react";
import { sentinelApi } from "../lib/api";
import type { AlertItem } from "../types/api";
import { ashareTextClass, fmtSigned, formatAlertBadge } from "../lib/format";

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
    <Card className="rounded-xl border border-divider bg-content1" shadow="none">
      <CardHeader className="flex flex-wrap items-center justify-between gap-3 border-b border-divider px-6 py-4">
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium text-foreground">盘中异动与共振告警时间线</span>
          {loading && <Spinner size="sm" color="default" />}
        </div>

        <div className="flex items-center gap-2">
          <ButtonGroup size="sm" variant="bordered">
            {[
              { k: "", label: "全部" },
              { k: "STRONG", label: "强共振" },
              { k: "WARN", label: "单只异动" },
              { k: "HEALTH", label: "系统健康" },
            ].map((it) => (
              <Button
                key={it.k}
                color={level === it.k ? "primary" : "default"}
                variant={level === it.k ? "solid" : "bordered"}
                className="h-8 border-divider px-3 text-xs font-medium shadow-none"
                onPress={() => setLevel(it.k)}
              >
                {it.label}
              </Button>
            ))}
          </ButtonGroup>

          <Button
            size="sm"
            variant="bordered"
            isIconOnly
            className="h-8 w-8 rounded-lg border-divider text-default-500"
            aria-label="刷新告警"
            onPress={() => loadAlerts(level)}
          >
            <RefreshCw className="h-4 w-4 stroke-[1.5]" />
          </Button>
        </div>
      </CardHeader>

      <CardBody className="p-4">
        {alerts.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 text-center text-default-400">
            <ShieldAlert className="mb-3 h-6 w-6 stroke-[1.5] text-default-400" />
            <p className="text-sm font-medium text-foreground">当前筛选条件下暂无告警记录</p>
            <p className="mt-1 text-xs text-default-400">
              交易时段触发短时爆量、大单流向或同指数共振时，将自动落库并同步推送至飞书单聊
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {alerts.map((a) => {
              let leftAccent = "border-l-default-400";
              let statusTextColor = "text-default-400";
              if (a.level === "STRONG") {
                if (a.direction === "SELL") {
                  leftAccent = "border-l-[#16a34a] dark:border-l-[#4cc38a]";
                  statusTextColor = "text-[#16a34a] dark:text-[#4cc38a]";
                } else {
                  leftAccent = "border-l-[#dc2626] dark:border-l-[#e5484d]";
                  statusTextColor = "text-[#dc2626] dark:text-[#e5484d]";
                }
              } else if (a.level === "WARN") {
                leftAccent = "border-l-[#d97706] dark:border-l-[#e5a93c]";
                statusTextColor = "text-[#d97706] dark:text-[#e5a93c]";
              }

              return (
                <div
                  key={a.id}
                  className={`rounded-xl border border-divider border-l-2 bg-content2/40 p-4 ${leftAccent}`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-3">
                      <span className={`font-mono text-xs font-medium ${statusTextColor}`}>
                        {formatAlertBadge(a.level, a.direction)}
                      </span>
                      <span className="text-sm font-medium text-foreground">{a.title}</span>
                    </div>

                    <div className="flex items-center gap-3 font-mono text-xs text-default-400">
                      <span className={a.pushed ? "text-default-500" : "text-default-400"}>
                        {a.pushed ? "飞书已送达" : `未推送 (${a.push_error || "静默"})`}
                      </span>
                      <span>{a.ts}</span>
                    </div>
                  </div>

                  <p className="mt-2 text-xs leading-relaxed text-default-500">{a.summary}</p>

                  <div className="mt-2 flex flex-wrap items-center gap-4 text-xs text-default-400 tabular-nums">
                    <span className="font-mono">
                      标的：{(a.codes || []).join(", ") || "--"}
                    </span>
                    {a.official_day_flow_yi !== null && a.official_day_flow_yi !== undefined ? (
                      <span>
                        当日官方份额实锤：
                        <span
                          className={`font-mono font-medium ${ashareTextClass(
                            a.official_day_flow_yi
                          )}`}
                        >
                          {fmtSigned(a.official_day_flow_yi, 2, " 亿元")}
                        </span>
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
