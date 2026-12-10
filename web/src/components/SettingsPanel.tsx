import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Button,
  Card,
  Input,
  Label,
  ListBox,
  Select,
  Separator,
  Spinner,
  Switch,
  toast,
} from "@heroui/react";
import { Bot, FileText, Plus, RefreshCw, Save, Send, Sliders, Trash2 } from "lucide-react";
import { sentinelApi } from "../lib/api";
import type { WatchlistConfigItem } from "../types/api";

interface WatchlistRow extends WatchlistConfigItem {
  _rowId: string;
}

const NUMBER_FIELDS: Array<{ key: string; label: string; step?: string }> = [
  { key: "warn_vol_ratio_5m", label: "5m 单只异动量比 (x)", step: "0.1" },
  { key: "strong_vol_ratio_5m", label: "5m 强爆量量比 (x)", step: "0.1" },
  { key: "warn_vol_ratio_1m", label: "1m 瞬时异动量比 (x)", step: "0.1" },
  { key: "strong_vol_ratio_1m", label: "1m 瞬时强爆量 (x)", step: "0.1" },
  { key: "min_amount_5m_wan", label: "5m 最低成交门槛 (万)", step: "500" },
  { key: "strong_amount_5m_wan", label: "5m 强爆量门槛 (万)", step: "1000" },
  { key: "min_amount_1m_wan", label: "1m 最低成交门槛 (万)", step: "200" },
  { key: "premium_threshold_pct", label: "相对指数溢价门槛 (%)", step: "0.02" },
  { key: "big_flow_5m_wan", label: "5m 主力净流门槛 (万)", step: "500" },
  { key: "same_group_resonance_count", label: "同指数共振只数", step: "1" },
  { key: "cross_group_resonance_count", label: "跨指数共振只数", step: "1" },
  { key: "warn_cooldown_min", label: "普通告警冷却 (分钟)", step: "1" },
  { key: "strong_cooldown_min", label: "强共振冷却 (分钟)", step: "1" },
  { key: "open_guard_minutes", label: "开盘降敏时长 (分钟)", step: "1" },
  { key: "open_guard_multiplier", label: "开盘降敏倍数", step: "0.1" },
  { key: "baseline_days", label: "基线回看交易天数", step: "1" },
];

const SWITCH_FIELDS: Array<{ key: string; label: string }> = [
  { key: "enable_warn_push", label: "推送单只异动卡片" },
  { key: "enable_strong_push", label: "推送强共振卡片" },
  { key: "enable_close_report", label: "15:10 收盘量价快报" },
  { key: "enable_preopen_share_report", label: "08:45 官方份额实锤" },
];

const RECEIVE_ID_TYPES = [
  { id: "union_id", label: "union_id（跨应用单聊私信）" },
  { id: "open_id", label: "open_id（应用内单聊私信）" },
  { id: "chat_id", label: "chat_id（指定群聊）" },
] as const;

export function SettingsPanel() {
  const queryClient = useQueryClient();

  const { data: cfg, isLoading, isError, error } = useQuery({
    queryKey: ["config"],
    queryFn: sentinelApi.getConfig,
    staleTime: 30_000,
  });

  const [watchlist, setWatchlist] = useState<WatchlistRow[]>([]);
  const rowSeqRef = useRef(0);
  const nextRowId = () => {
    rowSeqRef.current += 1;
    return `wl-row-${rowSeqRef.current}`;
  };
  const [thresholds, setThresholds] = useState<Record<string, number | boolean>>({});
  const [groups, setGroups] = useState<string[]>([
    "HS300",
    "SSE50",
    "CSI500",
    "CSI1000",
    "CHINEXT",
    "STAR50",
    "A500",
  ]);

  const [appId, setAppId] = useState("");
  const [appSecret, setAppSecret] = useState("");
  const [secretHint, setSecretHint] = useState("");
  const [receiveId, setReceiveId] = useState("");
  const [receiveIdType, setReceiveIdType] = useState("open_id");
  const [triggeringKind, setTriggeringKind] = useState<"close" | "preopen" | null>(null);

  useEffect(() => {
    if (!cfg) return;
    setWatchlist(
      (cfg.watchlist || []).map((item) => ({
        ...item,
        _rowId: nextRowId(),
      }))
    );
    setThresholds(cfg.thresholds || {});
    if (cfg.benchmark_groups?.length) setGroups(cfg.benchmark_groups);

    setAppId(cfg.feishu.app_id || "");
    setAppSecret("");
    setSecretHint(
      cfg.feishu.has_secret
        ? `已配置 (${cfg.feishu.app_secret_masked})，留空则保留原密钥`
        : "尚未配置，请粘贴飞书开放平台 App Secret"
    );
    setReceiveId(cfg.feishu.receive_id || "");
    setReceiveIdType(cfg.feishu.receive_id_type || "open_id");
  }, [cfg]);

  const refreshAfterSave = () => {
    void queryClient.invalidateQueries({ queryKey: ["config"] });
    void queryClient.invalidateQueries({ queryKey: ["live"] });
    void queryClient.invalidateQueries({ queryKey: ["health"] });
    void queryClient.invalidateQueries({ queryKey: ["intraday-batch"] });
    void queryClient.invalidateQueries({ queryKey: ["klines-batch"] });
  };

  const saveFeishuMutation = useMutation({
    mutationFn: () =>
      sentinelApi.saveFeishu({
        app_id: appId,
        app_secret: appSecret.trim() ? appSecret.trim() : null,
        receive_id: receiveId,
        receive_id_type: receiveIdType,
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
      refreshAfterSave();
    },
    onError: (err) => {
      toast.danger("保存飞书配置失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    },
  });

  const testFeishuMutation = useMutation({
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

  const saveThresholdsMutation = useMutation({
    mutationFn: () => sentinelApi.saveThresholds(thresholds),
    onSuccess: () => {
      toast.success("监控阈值已保存", {
        description: "新阈值与推送开关已即时持久生效",
      });
      refreshAfterSave();
    },
    onError: (err) => {
      toast.danger("保存阈值失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    },
  });

  const saveWatchlistMutation = useMutation({
    mutationFn: (valid: WatchlistConfigItem[]) => sentinelApi.saveWatchlist(valid),
    onSuccess: (res) => {
      toast.success("监控标的池已保存", {
        description: `共 ${res.count} 只宽基 ETF 已生效，实时看盘缓存已刷新`,
      });
      refreshAfterSave();
    },
    onError: (err) => {
      toast.danger("保存标的池失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    },
  });

  const handleSaveWatchlist = () => {
    const valid: WatchlistConfigItem[] = watchlist
      .map(({ _rowId: _ignored, ...w }) => ({
        ...w,
        code: w.code.trim(),
        name: w.name.trim() || w.code.trim(),
      }))
      .filter((w) => /^\d{6}$/.test(w.code));

    if (!valid.length) {
      toast.warning("校验未通过", {
        description: "监控标的池不能为空，请至少保留一只 6 位数字代码的 ETF",
      });
      return;
    }
    saveWatchlistMutation.mutate(valid);
  };

  const handleTriggerReport = async (kind: "close" | "preopen") => {
    setTriggeringKind(kind);
    try {
      const res = await sentinelApi.triggerReport(kind);
      if (res.pushed) {
        toast.success(
          kind === "close" ? "15:10 收盘量价快报已推送" : "08:45 盘前官方份额实锤已推送"
        );
      } else {
        toast.warning(
          kind === "close" ? "收盘快报未推送" : "盘前实锤未推送",
          { description: res.error || res.skipped || "请检查飞书凭证配置" }
        );
      }
      if (kind === "preopen") {
        void queryClient.invalidateQueries({ queryKey: ["shares-history"] });
      }
    } catch (err) {
      toast.danger("触发报表失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setTriggeringKind(null);
    }
  };

  const updateRow = <K extends keyof WatchlistConfigItem>(
    rowId: string,
    key: K,
    val: WatchlistConfigItem[K]
  ) => {
    setWatchlist((prev) =>
      prev.map((it) => (it._rowId === rowId ? { ...it, [key]: val } : it))
    );
  };

  if (isLoading && !cfg) {
    return (
      <div className="flex min-h-[280px] items-center justify-center gap-3 text-sm text-muted">
        <Spinner size="sm" />
        <span>正在读取系统配置...</span>
      </div>
    );
  }

  if (isError && !cfg) {
    return (
      <Card className="border border-danger/30 bg-danger/5 p-5 text-sm text-danger shadow-none">
        读取配置失败：{error instanceof Error ? error.message : String(error)}
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        {/* Feishu Credentials + Manual Report Triggers */}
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
              isDisabled={testFeishuMutation.isPending}
              onPress={() => testFeishuMutation.mutate()}
            >
              <Send className="h-3.5 w-3.5 stroke-[1.5]" />
              <span>{testFeishuMutation.isPending ? "发送中..." : "发送测试卡片"}</span>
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
                  <span>
                    {triggeringKind === "close" ? "推送中..." : "手动触发 15:10 收盘快报"}
                  </span>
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
              isDisabled={saveFeishuMutation.isPending}
              onPress={() => saveFeishuMutation.mutate()}
            >
              <Save className="h-3.5 w-3.5 stroke-[1.5]" />
              <span>{saveFeishuMutation.isPending ? "保存中..." : "保存飞书配置"}</span>
            </Button>
          </Card.Footer>
        </Card>

        {/* Signal Thresholds + Switches Card */}
        <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
          <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
            <div className="flex items-center gap-2">
              <Sliders className="h-4 w-4 stroke-[1.75] text-foreground" />
              <span className="text-sm font-semibold text-foreground">
                盘中异动与共振检测阈值（热生效）
              </span>
            </div>
            <Button
              size="sm"
              variant="primary"
              className="h-8 rounded-lg px-3.5 text-xs font-medium"
              isDisabled={saveThresholdsMutation.isPending}
              onPress={() => saveThresholdsMutation.mutate()}
            >
              <Save className="h-3.5 w-3.5 stroke-[1.5]" />
              <span>{saveThresholdsMutation.isPending ? "保存中..." : "保存阈值"}</span>
            </Button>
          </Card.Header>

          <Card.Content className="space-y-4 p-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
              {NUMBER_FIELDS.map((f) => (
                <div key={f.key} className="space-y-1">
                  <Label htmlFor={`th-${f.key}`} className="text-[11px] text-muted">
                    {f.label}
                  </Label>
                  <Input
                    id={`th-${f.key}`}
                    type="number"
                    step={f.step || "0.1"}
                    variant="secondary"
                    fullWidth
                    className="h-8 font-mono text-xs tabular-nums"
                    value={String(thresholds[f.key] ?? "")}
                    onChange={(e) => {
                      const num = Number(e.target.value);
                      setThresholds((prev) => ({
                        ...prev,
                        [f.key]: Number.isFinite(num) ? num : 0,
                      }));
                    }}
                  />
                </div>
              ))}
            </div>

            <Separator />

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {SWITCH_FIELDS.map((sf) => (
                <Switch
                  key={sf.key}
                  size="sm"
                  className="flex flex-row items-center gap-2.5"
                  isSelected={Boolean(thresholds[sf.key])}
                  onChange={(checked) =>
                    setThresholds((prev) => ({ ...prev, [sf.key]: checked }))
                  }
                >
                  <Switch.Control>
                    <Switch.Thumb />
                  </Switch.Control>
                  <Switch.Content>
                    <Label className="text-xs font-normal text-foreground">{sf.label}</Label>
                  </Switch.Content>
                </Switch>
              ))}
            </div>
          </Card.Content>
        </Card>
      </div>

      {/* Watchlist Pool Management Table */}
      <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
        <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <div>
            <span className="text-sm font-semibold text-foreground">
              监控标的池管理（支持在线增删启停）
            </span>
            <p className="text-xs text-muted">
              当前共 {watchlist.length} 只标的 · 保存后立即失效旧基线并刷新实时看盘页
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              className="h-8 rounded-lg px-3 text-xs"
              onPress={() =>
                setWatchlist((prev) => [
                  ...prev,
                  {
                    _rowId: nextRowId(),
                    code: "",
                    name: "",
                    exchange: "SH",
                    index_group: groups[0] || "HS300",
                    enabled: true,
                    weight: 1.0,
                  },
                ])
              }
            >
              <Plus className="h-3.5 w-3.5 stroke-[1.5]" />
              <span>新增 ETF</span>
            </Button>
            <Button
              size="sm"
              variant="primary"
              className="h-8 rounded-lg px-3.5 text-xs font-medium"
              isDisabled={saveWatchlistMutation.isPending}
              onPress={handleSaveWatchlist}
            >
              <Save className="h-3.5 w-3.5 stroke-[1.5]" />
              <span>{saveWatchlistMutation.isPending ? "保存中..." : "保存标的池"}</span>
            </Button>
          </div>
        </Card.Header>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-border bg-surface-secondary/60 text-muted">
                <th className="px-4 py-2.5 font-medium">启用</th>
                <th className="px-3 py-2.5 font-medium">6位代码</th>
                <th className="px-3 py-2.5 font-medium">ETF 名称</th>
                <th className="px-3 py-2.5 font-medium">交易所</th>
                <th className="px-3 py-2.5 font-medium">共振指数分组</th>
                <th className="px-3 py-2.5 font-medium">权重</th>
                <th className="px-4 py-2.5 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {watchlist.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-muted">
                    标的池为空，请点击右上角「新增 ETF」（空池将被保存校验拦截）
                  </td>
                </tr>
              ) : (
                watchlist.map((w, idx) => (
                  <tr key={w._rowId}>
                    <td className="px-4 py-2">
                      <Switch
                        aria-label={`启用 ${w.code || idx}`}
                        size="sm"
                        isSelected={w.enabled}
                        onChange={(checked) => updateRow(w._rowId, "enabled", checked)}
                      >
                        <Switch.Control>
                          <Switch.Thumb />
                        </Switch.Control>
                      </Switch>
                    </td>
                    <td className="px-3 py-2">
                      <Input
                        aria-label="6位代码"
                        variant="secondary"
                        className="h-8 w-24 font-mono text-xs"
                        placeholder="510300"
                        value={w.code}
                        onChange={(e) => updateRow(w._rowId, "code", e.target.value.trim())}
                      />
                    </td>
                    <td className="px-3 py-2">
                      <Input
                        aria-label="ETF 名称"
                        variant="secondary"
                        className="h-8 w-44 text-xs"
                        placeholder="沪深300ETF"
                        value={w.name}
                        onChange={(e) => updateRow(w._rowId, "name", e.target.value)}
                      />
                    </td>
                    <td className="px-3 py-2">
                      <Select
                        aria-label="交易所"
                        className="w-32"
                        value={w.exchange}
                        onChange={(key) => {
                          if (key === "SH" || key === "SZ") updateRow(w._rowId, "exchange", key);
                        }}
                      >
                        <Select.Trigger className="h-8 min-h-8 rounded-lg border border-border bg-surface-secondary/50 px-2.5 text-xs">
                          <Select.Value className="text-xs" />
                          <Select.Indicator />
                        </Select.Trigger>
                        <Select.Popover>
                          <ListBox>
                            <ListBox.Item id="SH" textValue="SH (上交所)">
                              SH (上交所)
                            </ListBox.Item>
                            <ListBox.Item id="SZ" textValue="SZ (深交所)">
                              SZ (深交所)
                            </ListBox.Item>
                          </ListBox>
                        </Select.Popover>
                      </Select>
                    </td>
                    <td className="px-3 py-2">
                      <Select
                        aria-label="共振指数分组"
                        className="w-32"
                        value={w.index_group}
                        onChange={(key) => {
                          if (key) updateRow(w._rowId, "index_group", String(key));
                        }}
                      >
                        <Select.Trigger className="h-8 min-h-8 rounded-lg border border-border bg-surface-secondary/50 px-2.5 text-xs">
                          <Select.Value className="text-xs" />
                          <Select.Indicator />
                        </Select.Trigger>
                        <Select.Popover>
                          <ListBox>
                            {groups.map((g) => (
                              <ListBox.Item key={g} id={g} textValue={g}>
                                {g}
                              </ListBox.Item>
                            ))}
                          </ListBox>
                        </Select.Popover>
                      </Select>
                    </td>
                    <td className="px-3 py-2">
                      <Input
                        aria-label="权重"
                        type="number"
                        step="0.1"
                        variant="secondary"
                        className="h-8 w-20 font-mono text-xs tabular-nums"
                        value={String(w.weight)}
                        onChange={(e) => {
                          const num = Number(e.target.value);
                          updateRow(w._rowId, "weight", Number.isFinite(num) ? num : 1.0);
                        }}
                      />
                    </td>
                    <td className="px-4 py-2 text-right">
                      <Button
                        isIconOnly
                        size="sm"
                        variant="danger-soft"
                        className="h-8 w-8 rounded-lg"
                        aria-label={`删除 ${w.code || idx}`}
                        onPress={() =>
                          setWatchlist((prev) => prev.filter((item) => item._rowId !== w._rowId))
                        }
                      >
                        <Trash2 className="h-3.5 w-3.5 stroke-[1.5]" />
                      </Button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
