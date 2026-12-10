import { createFileRoute } from "@tanstack/react-router";
import { Card } from "@heroui/react";
import { BarChart3 } from "lucide-react";

export const Route = createFileRoute("/shares")({
  component: SharesReviewPage,
});

function SharesReviewPage() {
  return (
    <section className="space-y-4">
      <div className="flex items-center gap-2">
        <BarChart3 className="h-5 w-5 stroke-[1.5] text-muted" />
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-foreground">
            盘后官方份额复盘
          </h1>
          <p className="text-xs text-muted">
            路由 `/shares` 已就绪，将在分片 03 接入近 30 日官方净申赎双轴叠加图与明细表
          </p>
        </div>
      </div>
      <Card className="border border-border bg-surface p-6 text-sm text-muted shadow-none">
        直接刷新本页面可正常由后端 SPA History Fallback 托管渲染。
      </Card>
    </section>
  );
}
