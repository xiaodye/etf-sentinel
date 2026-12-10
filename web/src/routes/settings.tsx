import { createFileRoute } from "@tanstack/react-router";
import { Card } from "@heroui/react";
import { Settings } from "lucide-react";

export const Route = createFileRoute("/settings")({
  component: SettingsPage,
});

function SettingsPage() {
  return (
    <section className="space-y-4">
      <div className="flex items-center gap-2">
        <Settings className="h-5 w-5 stroke-[1.5] text-muted" />
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-foreground">
            阈值与飞书配置
          </h1>
          <p className="text-xs text-muted">
            路由 `/settings` 已就绪，将在分片 04 接入信号阈值、监控池与飞书凭证在线管理
          </p>
        </div>
      </div>
      <Card className="border border-border bg-surface p-6 text-sm text-muted shadow-none">
        直接刷新本页面可正常由后端 SPA History Fallback 托管渲染。
      </Card>
    </section>
  );
}
