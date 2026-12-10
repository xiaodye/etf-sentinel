import { createFileRoute } from "@tanstack/react-router";
import { Card } from "@heroui/react";
import { Bell } from "lucide-react";

export const Route = createFileRoute("/alerts")({
  component: AlertsTimelinePage,
});

function AlertsTimelinePage() {
  return (
    <section className="space-y-4">
      <div className="flex items-center gap-2">
        <Bell className="h-5 w-5 stroke-[1.5] text-muted" />
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-foreground">
            告警历史回放
          </h1>
          <p className="text-xs text-muted">
            路由 `/alerts` 已就绪，将在分片 04 接入级别筛选时间线与官方净申赎交叉印证
          </p>
        </div>
      </div>
      <Card className="border border-border bg-surface p-6 text-sm text-muted shadow-none">
        直接刷新本页面可正常由后端 SPA History Fallback 托管渲染。
      </Card>
    </section>
  );
}
