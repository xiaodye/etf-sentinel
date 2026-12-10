import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { Card, Chip } from "@heroui/react";
import { Activity, Database, Radio, ShieldCheck } from "lucide-react";
import { sentinelApi } from "../lib/api";

export const Route = createFileRoute("/")({
  component: LiveDashboardPage,
});

function LiveDashboardPage() {
  const { data: health, isLoading, isError, error } = useQuery({
    queryKey: ["health"],
    queryFn: sentinelApi.getHealth,
    refetchInterval: 15_000,
  });

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-foreground">
            多周期行情与共振墙
          </h1>
          <p className="text-xs text-muted">
            TanStack Start SPA + HeroUI v3 骨架已连通后端健康检查接口，实时分时墙与 SSE 推送将在下一分片接入
          </p>
        </div>
        <Chip size="sm" variant="soft" color={isError ? "danger" : "success"}>
          {isLoading ? "连接后端中..." : isError ? "后端异常" : "后端已连接"}
        </Chip>
      </div>

      {isError && (
        <Card className="border border-danger/30 bg-danger/5 p-4 text-sm text-danger">
          无法获取后端健康状态：{error instanceof Error ? error.message : String(error)}
        </Card>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="border border-border bg-surface p-4 shadow-none">
          <div className="flex items-center justify-between text-xs text-muted">
            <span>市场状态</span>
            <Activity className="h-4 w-4 stroke-[1.5]" />
          </div>
          <p className="mt-2 text-lg font-medium text-foreground">
            {health?.market_status || "--"}
          </p>
          <p className="mt-1 text-xs text-muted tabular-nums">
            服务器时间：{health?.now || "--"}
          </p>
        </Card>

        <Card className="border border-border bg-surface p-4 shadow-none">
          <div className="flex items-center justify-between text-xs text-muted">
            <span>活跃数据源</span>
            <Radio className="h-4 w-4 stroke-[1.5]" />
          </div>
          <p className="mt-2 font-mono text-lg font-medium text-foreground">
            {health?.source || "--"}
          </p>
          <p className="mt-1 text-xs text-muted tabular-nums">
            最后轮询：{health?.last_poll_at || "尚未轮询"}
          </p>
        </Card>

        <Card className="border border-border bg-surface p-4 shadow-none">
          <div className="flex items-center justify-between text-xs text-muted">
            <span>历史基线回填</span>
            <Database className="h-4 w-4 stroke-[1.5]" />
          </div>
          <p className="mt-2 font-mono text-lg font-medium text-foreground">
            {health?.backfill_status || "--"}
          </p>
          <p className="mt-1 text-xs text-muted tabular-nums">
            连续错误：{health?.consecutive_errors ?? 0}
          </p>
        </Card>

        <Card className="border border-border bg-surface p-4 shadow-none">
          <div className="flex items-center justify-between text-xs text-muted">
            <span>飞书通知与静音</span>
            <ShieldCheck className="h-4 w-4 stroke-[1.5]" />
          </div>
          <p className="mt-2 text-lg font-medium text-foreground">
            {health?.feishu_configured ? "飞书已配置" : "待配置飞书"}
          </p>
          <p className="mt-1 text-xs text-muted">
            推送状态：{health?.muted ? "静音中" : "正常开启"}
          </p>
        </Card>
      </div>
    </section>
  );
}
