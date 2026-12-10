import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "@heroui/react";
import { sentinelApi } from "./api";

export function useTriggerReport() {
  const queryClient = useQueryClient();
  const [pushingKind, setPushingKind] = useState<"close" | "preopen" | null>(null);

  const triggerReport = async (kind: "close" | "preopen") => {
    setPushingKind(kind);
    try {
      const res = await sentinelApi.triggerReport(kind);
      if (res.pushed) {
        toast.success(
          kind === "close" ? "15:10 收盘量价快报已推送" : "08:45 官方份额实锤卡片已推送"
        );
      } else {
        toast.warning(kind === "close" ? "收盘快报未推送" : "盘前实锤未推送", {
          description: res.error || res.skipped || "请检查飞书凭证配置",
        });
      }
      if (kind === "preopen") {
        void queryClient.invalidateQueries({ queryKey: ["shares-history"] });
      }
    } catch (err) {
      toast.danger("触发卡片推送失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setPushingKind(null);
    }
  };

  return { pushingKind, triggerReport };
}
