import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Button, Card, Input, Label, ListBox, Select, Separator, toast } from "@heroui/react";
import { Bot, FileText, RefreshCw, Save, Send } from "lucide-react";
import { sentinelApi } from "../../lib/api";
import { useTriggerReport } from "../../lib/useTriggerReport";
import type { FeishuConfigSummary } from "../../types/api";

const RECEIVE_ID_TYPES = [
  { id: "union_id", label: "union_id（跨应用单聊私信）" },
  { id: "open_id", label: "open_id（应用内单聊私信）" },
  { id: "chat_id", label: "chat_id（指定群聊）" },
] as const;

interface FeishuSettingsCardProps {
  feishu: FeishuConfigSummary;
  onSaved: () => void;
}

export function FeishuSettingsCard({ feishu, onSaved }: FeishuSettingsCardProps) {
  const [appId, setAppId] = useState(feishu.app_id || "");
  const [appSecret, setAppSecret] = useState("");
  const [receiveId, setReceiveId] = useState(feishu.receive_id || "");
  const [receiveIdType, setReceiveIdType] = useState(feishu.receive_id_type || "open_id");
  const [webBaseUrl, setWebBaseUrl] = useState(feishu.web_base_url ?? "");
  const { pushingKind: triggeringKind, triggerReport: handleTriggerReport } = useTriggerReport();

  useEffect(() => {
    setAppId(feishu.app_id || "");
    setAppSecret("");
    setReceiveId(feishu.receive_id || "");
    setReceiveIdType(feishu.receive_id_type || "open_id");
    setWebBaseUrl(feishu.web_base_url ?? "");
  }, [feishu]);

  const secretHint = feishu.has_secret
    ? `已配置 (${feishu.app_secret_masked})，留空则保留原密钥`
    : "尚未配置，请粘贴飞书开放平台 App Secret";

  const saveMutation = useMutation({
    mutationFn: () =>
      sentinelApi.saveFeishu({
        app_id: appId,
        app_secret: appSecret.trim() ? appSecret.trim() : null,
        receive_id: receiveId,
        receive_id_type: receiveIdType,
        web_base_url: webBaseUrl.trim(),
      }),
    onSuccess: (res) => {
      if (res.configured) {
        toast.success("飞书配置已保存", {
          description: "凭证完整，可点击「发送测试卡片」验证通道",
        });
      } else {
        toast.warning("飞书配置已保存", {
          description: "凭证尚未填写完整，请确认 App ID / App Secret / 接收人 ID",
        });
      }
      setAppSecret("");
      onSaved();
    },
    onError: (err) => {
      toast.danger("保存飞书配置失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    },
  });

  const testMutation = useMutation({
    mutationFn: () => sentinelApi.testFeishu(),
    onSuccess: (res) => {
      if (res.ok) {
        toast.success("飞书测试卡片发送成功", {
          description: "请打开手机或电脑飞书查看测试消息",
        });
      } else {
        toast.danger("飞书推送返回错误", {
          description: res.error || "未知错误",
        });
      }
    },
    onError: (err) => {
      toast.danger("测试请求失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    },
  });

  return (
    <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
      <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <div className="flex items-center gap-2">
          <Bot className="h-4 w-4 stroke-[1.75] text-foreground" />
          <span className="text-sm font-semibold text-foreground">
            飞书自建应用凭证与定时卡片调试
          </span>
        </div>
        <Button
          size="sm"
          variant="secondary"
          className="h-8 rounded-lg px-3 text-xs"
          isDisabled={testMutation.isPending}
          onPress={() => testMutation.mutate()}
        >
          <Send className="h-3.5 w-3.5 stroke-[1.5]" />
          <span>{testMutation.isPending ? "发送中..." : "发送测试卡片"}</span>
        </Button>
      </Card.Header>

      <Card.Content className="space-y-4 p-4">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="feishu-app-id" className="text-xs font-medium text-muted">
              App ID
            </Label>
            <Input
              id="feishu-app-id"
              variant="secondary"
              fullWidth
              placeholder="cli_xxxxxxxx"
              className="h-9 font-mono text-xs"
              value={appId}
              onChange={(e) => setAppId(e.target.value)}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="feishu-app-secret" className="text-xs font-medium text-muted">
              App Secret
            </Label>
            <Input
              id="feishu-app-secret"
              type="password"
              variant="secondary"
              fullWidth
              placeholder="留空则保持原值"
              className="h-9 font-mono text-xs"
              value={appSecret}
              onChange={(e) => setAppSecret(e.target.value)}
            />
            <p className="text-[11px] text-muted">{secretHint}</p>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="feishu-receive-id" className="text-xs font-medium text-muted">
              接收人 ID
            </Label>
            <Input
              id="feishu-receive-id"
              variant="secondary"
              fullWidth
              placeholder="on_xxx 或 ou_xxx"
              className="h-9 font-mono text-xs"
              value={receiveId}
              onChange={(e) => setReceiveId(e.target.value)}
            />
          </div>

          <div className="space-y-1.5">
            <Label className="text-xs font-medium text-muted">接收 ID 类型</Label>
            <Select
              aria-label="接收 ID 类型"
              fullWidth
              value={receiveIdType}
              onChange={(key) => {
                if (key) setReceiveIdType(String(key));
              }}
            >
              <Select.Trigger className="h-9 min-h-9 rounded-lg border border-border bg-surface-secondary/50 px-3 text-xs">
                <Select.Value className="text-xs" />
                <Select.Indicator />
              </Select.Trigger>
              <Select.Popover>
                <ListBox>
                  {RECEIVE_ID_TYPES.map((item) => (
                    <ListBox.Item key={item.id} id={item.id} textValue={item.label}>
                      {item.label}
                    </ListBox.Item>
                  ))}
                </ListBox>
              </Select.Popover>
            </Select>
          </div>
          <div className="space-y-1.5 sm:col-span-2">
            <Label htmlFor="feishu-web-base-url" className="text-xs font-medium text-muted">
              看板跳转地址（用于飞书卡片按钮）
            </Label>
            <Input
              id="feishu-web-base-url"
              variant="secondary"
              fullWidth
              placeholder="http://100.100.1.88:8765（留空则隐藏卡片跳转按钮）"
              className="h-9 font-mono text-xs"
              value={webBaseUrl}
              onChange={(e) => setWebBaseUrl(e.target.value)}
            />
            <p className="text-[11px] text-muted">
              配置后，飞书卡片底部将附带一键跳转看板大图按钮；留空保存则飞书卡片不显示跳转按钮。
            </p>
          </div>
        </div>

        <Separator />

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs text-muted">手动验证每日定时推送卡片：</div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              className="h-8 rounded-lg px-3 text-xs"
              isDisabled={triggeringKind !== null}
              onPress={() => {
                void handleTriggerReport("close");
              }}
            >
              <FileText className="h-3.5 w-3.5 stroke-[1.5]" />
              <span>{triggeringKind === "close" ? "推送中..." : "手动触发 15:10 收盘快报"}</span>
            </Button>
            <Button
              size="sm"
              variant="outline"
              className="h-8 rounded-lg px-3 text-xs"
              isDisabled={triggeringKind !== null}
              onPress={() => {
                void handleTriggerReport("preopen");
              }}
            >
              <RefreshCw
                className={`h-3.5 w-3.5 stroke-[1.5] ${triggeringKind === "preopen" ? "animate-spin" : ""}`}
              />
              <span>
                {triggeringKind === "preopen" ? "推送中..." : "手动触发 08:45 盘前实锤"}
              </span>
            </Button>
          </div>
        </div>
      </Card.Content>

      <Card.Footer className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-surface-secondary/40 px-4 py-2.5">
        <span className="text-xs text-muted">
          需开通 <code>im:message:send_as_bot</code> 权限并启用机器人能力后发布版本。
        </span>
        <Button
          size="sm"
          variant="primary"
          className="h-8 rounded-lg px-3.5 text-xs font-medium"
          isDisabled={saveMutation.isPending}
          onPress={() => saveMutation.mutate()}
        >
          <Save className="h-3.5 w-3.5 stroke-[1.5]" />
          <span>{saveMutation.isPending ? "保存中..." : "保存飞书配置"}</span>
        </Button>
      </Card.Footer>
    </Card>
  );
}
