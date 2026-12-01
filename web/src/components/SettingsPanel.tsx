import React, { useEffect, useState } from "react";
import {
  addToast,
  Button,
  Card,
  CardBody,
  CardFooter,
  CardHeader,
  Divider,
  Input,
  Select,
  SelectItem,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableColumn,
  TableHeader,
  TableRow,
} from "@heroui/react";
import { Plus, Save, Send, Trash2 } from "lucide-react";
import { sentinelApi } from "../lib/api";
import type { WatchlistConfigItem } from "../types/api";

interface SettingsPanelProps {
  onConfigSaved: () => void;
}

const NUMBER_FIELDS: Array<{ key: string; label: string; step?: string }> = [
  { key: "warn_vol_ratio_5m", label: "5m 单只异动量比 (x)", step: "0.1" },
  { key: "strong_vol_ratio_5m", label: "5m 强爆量量比 (x)", step: "0.1" },
  { key: "warn_vol_ratio_1m", label: "1m 瞬时异动量比 (x)", step: "0.1" },
  { key: "strong_vol_ratio_1m", label: "1m 瞬时强爆量 (x)", step: "0.1" },
  { key: "min_amount_5m_wan", label: "5m 最低成交门槛 (万)", step: "500" },
  { key: "strong_amount_5m_wan", label: "5m 强爆量门槛 (万)", step: "1000" },
  { key: "premium_threshold_pct", label: "相对指数溢价门槛 (%)", step: "0.02" },
  { key: "big_flow_5m_wan", label: "5m 主力净流门槛 (万)", step: "500" },
  { key: "same_group_resonance_count", label: "同指数共振只数", step: "1" },
  { key: "cross_group_resonance_count", label: "跨指数共振只数", step: "1" },
  { key: "warn_cooldown_min", label: "普通告警冷却 (分钟)", step: "1" },
  { key: "strong_cooldown_min", label: "强共振冷却 (分钟)", step: "1" },
  { key: "open_guard_minutes", label: "开盘降敏时长 (分钟)", step: "1" },
  { key: "open_guard_multiplier", label: "开盘降敏倍数", step: "0.1" },
];

const SWITCH_FIELDS: Array<{ key: string; label: string }> = [
  { key: "enable_warn_push", label: "推送单只异动卡片" },
  { key: "enable_strong_push", label: "推送强共振卡片" },
  { key: "enable_close_report", label: "15:10 收盘量价快报" },
  { key: "enable_preopen_share_report", label: "08:45 官方份额实锤" },
];

export const SettingsPanel: React.FC<SettingsPanelProps> = ({ onConfigSaved }) => {
  const [watchlist, setWatchlist] = useState<WatchlistConfigItem[]>([]);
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
  const [receiveIdType, setReceiveIdType] = useState("union_id");
  const [testingFeishu, setTestingFeishu] = useState(false);

  const loadAll = async () => {
    try {
      const cfg = await sentinelApi.getConfig();
      setWatchlist(cfg.watchlist || []);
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
      setReceiveIdType(cfg.feishu.receive_id_type || "union_id");
    } catch (e: unknown) {
      addToast({
        title: "读取配置失败",
        description: e instanceof Error ? e.message : String(e),
        color: "danger",
      });
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const handleSaveFeishu = async () => {
    try {
      const res = await sentinelApi.saveFeishu({
        app_id: appId,
        app_secret: appSecret || null,
        receive_id: receiveId,
        receive_id_type: receiveIdType,
      });
      addToast({
        title: "飞书配置已保存",
        description: res.configured ? "凭证完整，可点击发送测试卡片" : "请确认 App Secret 已填写",
        color: res.configured ? "success" : "warning",
      });
      await loadAll();
      onConfigSaved();
    } catch (e: unknown) {
      addToast({
        title: "保存失败",
        description: e instanceof Error ? e.message : String(e),
        color: "danger",
      });
    }
  };

  const handleTestFeishu = async () => {
    setTestingFeishu(true);
    try {
      const res = await sentinelApi.testFeishu();
      if (res.ok) {
        addToast({
          title: "测试卡片发送成功",
          description: "请打开手机或电脑飞书查看单聊消息",
          color: "success",
        });
      } else {
        addToast({
          title: "飞书推送返回错误",
          description: res.error,
          color: "danger",
        });
      }
    } catch (e: unknown) {
      addToast({
        title: "测试请求失败",
        description: e instanceof Error ? e.message : String(e),
        color: "danger",
      });
    } finally {
      setTestingFeishu(false);
    }
  };

  const handleSaveThresholds = async () => {
    try {
      await sentinelApi.saveThresholds(thresholds);
      addToast({
        title: "监控阈值已更新",
        description: "新阈值已在下一轮盘中快照生效",
        color: "success",
      });
      onConfigSaved();
    } catch (e: unknown) {
      addToast({
        title: "保存阈值失败",
        description: e instanceof Error ? e.message : String(e),
        color: "danger",
      });
    }
  };

  const handleSaveWatchlist = async () => {
    const valid = watchlist.filter((w) => /^\d{6}$/.test(w.code.trim()));
    if (!valid.length) {
      addToast({
        title: "校验未通过",
        description: "请至少保留一只 6 位数字代码的 ETF",
        color: "warning",
      });
      return;
    }
    try {
      const res = await sentinelApi.saveWatchlist(valid);
      addToast({
        title: "监控标的池已保存",
        description: `共 ${res.count} 只宽基 ETF 已生效`,
        color: "success",
      });
      onConfigSaved();
    } catch (e: unknown) {
      addToast({
        title: "保存标的池失败",
        description: e instanceof Error ? e.message : String(e),
        color: "danger",
      });
    }
  };

  const updateRow = <K extends keyof WatchlistConfigItem>(
    idx: number,
    key: K,
    val: WatchlistConfigItem[K]
  ) => {
    setWatchlist((prev) => prev.map((it, i) => (i === idx ? { ...it, [key]: val } : it)));
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        {/* Feishu Card */}
        <Card className="rounded-xl border border-divider bg-content1" shadow="none">
          <CardHeader className="flex items-center justify-between border-b border-divider px-6 py-4">
            <span className="text-sm font-medium text-foreground">飞书自建应用单聊配置</span>
            <Button
              size="sm"
              variant="bordered"
              className="h-8 rounded-lg border-divider text-xs"
              isLoading={testingFeishu}
              startContent={
                !testingFeishu ? (
                  <Send className="h-4 w-4 stroke-[1.5] text-default-500" />
                ) : undefined
              }
              onPress={handleTestFeishu}
            >
              发送测试卡片
            </Button>
          </CardHeader>

          <CardBody className="grid grid-cols-1 gap-4 p-4 sm:grid-cols-2">
            <Input
              label="App ID"
              labelPlacement="outside"
              placeholder="cli_xxxxxxxx"
              size="sm"
              variant="bordered"
              classNames={{ inputWrapper: "border-divider shadow-none" }}
              value={appId}
              onValueChange={setAppId}
            />
            <Input
              label="App Secret"
              labelPlacement="outside"
              placeholder="留空则保持原值"
              description={secretHint}
              type="password"
              size="sm"
              variant="bordered"
              classNames={{ inputWrapper: "border-divider shadow-none" }}
              value={appSecret}
              onValueChange={setAppSecret}
            />
            <Input
              label="接收人 ID"
              labelPlacement="outside"
              placeholder="on_xxx 或 ou_xxx"
              size="sm"
              variant="bordered"
              classNames={{ inputWrapper: "border-divider shadow-none" }}
              value={receiveId}
              onValueChange={setReceiveId}
            />
            <Select
              label="接收 ID 类型"
              labelPlacement="outside"
              size="sm"
              variant="bordered"
              classNames={{ trigger: "border-divider shadow-none" }}
              selectedKeys={[receiveIdType]}
              onSelectionChange={(keys) => {
                const v = Array.from(keys)[0] as string;
                if (v) setReceiveIdType(v);
              }}
            >
              <SelectItem key="union_id">union_id（跨应用单聊私信）</SelectItem>
              <SelectItem key="open_id">open_id（应用内单聊私信）</SelectItem>
              <SelectItem key="chat_id">chat_id（指定群聊）</SelectItem>
            </Select>
          </CardBody>

          <CardFooter className="flex flex-wrap items-center justify-between gap-2 border-t border-divider px-6 py-3">
            <span className="text-xs text-default-400">
              需开通 <code>im:message:send_as_bot</code> 权限并启用机器人能力后发布版本
            </span>
            <Button
              size="sm"
              color="primary"
              variant="solid"
              className="h-8 rounded-lg text-xs font-medium shadow-none"
              startContent={<Save className="h-4 w-4 stroke-[1.5]" />}
              onPress={handleSaveFeishu}
            >
              保存飞书配置
            </Button>
          </CardFooter>
        </Card>

        {/* Thresholds Card */}
        <Card className="rounded-xl border border-divider bg-content1" shadow="none">
          <CardHeader className="flex items-center justify-between border-b border-divider px-6 py-4">
            <span className="text-sm font-medium text-foreground">
              盘中异动与共振检测阈值（热生效）
            </span>
            <Button
              size="sm"
              color="primary"
              variant="solid"
              className="h-8 rounded-lg text-xs font-medium shadow-none"
              startContent={<Save className="h-4 w-4 stroke-[1.5]" />}
              onPress={handleSaveThresholds}
            >
              保存阈值
            </Button>
          </CardHeader>

          <CardBody className="space-y-4 p-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              {NUMBER_FIELDS.map((f) => (
                <Input
                  key={f.key}
                  label={f.label}
                  labelPlacement="outside"
                  type="number"
                  step={f.step || "0.1"}
                  size="sm"
                  variant="bordered"
                  classNames={{ inputWrapper: "border-divider shadow-none" }}
                  value={String(thresholds[f.key] ?? "")}
                  onValueChange={(v) =>
                    setThresholds((prev) => ({ ...prev, [f.key]: Number(v) }))
                  }
                />
              ))}
            </div>

            <Divider />

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {SWITCH_FIELDS.map((s) => (
                <Switch
                  key={s.key}
                  size="sm"
                  isSelected={Boolean(thresholds[s.key])}
                  onValueChange={(checked) =>
                    setThresholds((prev) => ({ ...prev, [s.key]: checked }))
                  }
                >
                  <span className="text-xs text-default-500">{s.label}</span>
                </Switch>
              ))}
            </div>
          </CardBody>
        </Card>
      </div>

      {/* Watchlist CRUD Card */}
      <Card className="rounded-xl border border-divider bg-content1" shadow="none">
        <CardHeader className="flex flex-wrap items-center justify-between gap-2 border-b border-divider px-6 py-4">
          <span className="text-sm font-medium text-foreground">核心宽基 ETF 监控标的池管理</span>
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant="bordered"
              className="h-8 rounded-lg border-divider text-xs"
              startContent={<Plus className="h-4 w-4 stroke-[1.5] text-default-500" />}
              onPress={() =>
                setWatchlist((prev) => [
                  ...prev,
                  {
                    code: "",
                    name: "",
                    exchange: "SH",
                    index_group: "HS300",
                    enabled: true,
                    weight: 1.0,
                  },
                ])
              }
            >
              新增 ETF
            </Button>
            <Button
              size="sm"
              color="primary"
              variant="solid"
              className="h-8 rounded-lg text-xs font-medium shadow-none"
              startContent={<Save className="h-4 w-4 stroke-[1.5]" />}
              onPress={handleSaveWatchlist}
            >
              保存标的池
            </Button>
          </div>
        </CardHeader>

        <CardBody className="overflow-x-auto p-0">
          <Table
            aria-label="标的池编辑表"
            removeWrapper
            classNames={{
              th: "bg-content2/60 text-default-400 text-xs font-medium",
              td: "py-2 text-xs",
            }}
          >
            <TableHeader>
              <TableColumn>启用</TableColumn>
              <TableColumn>6位代码</TableColumn>
              <TableColumn>ETF 名称</TableColumn>
              <TableColumn>交易所</TableColumn>
              <TableColumn>共振指数分组</TableColumn>
              <TableColumn>权重</TableColumn>
              <TableColumn align="end">操作</TableColumn>
            </TableHeader>
            <TableBody>
              {watchlist.map((w, idx) => (
                <TableRow key={`${w.code}-${idx}`}>
                  <TableCell>
                    <Switch
                      size="sm"
                      isSelected={w.enabled}
                      onValueChange={(v) => updateRow(idx, "enabled", v)}
                    />
                  </TableCell>
                  <TableCell>
                    <Input
                      aria-label="代码"
                      size="sm"
                      variant="bordered"
                      className="w-28 font-mono"
                      classNames={{ inputWrapper: "border-divider shadow-none" }}
                      value={w.code}
                      onValueChange={(v) => updateRow(idx, "code", v.trim())}
                    />
                  </TableCell>
                  <TableCell>
                    <Input
                      aria-label="名称"
                      size="sm"
                      variant="bordered"
                      className="w-44"
                      classNames={{ inputWrapper: "border-divider shadow-none" }}
                      value={w.name}
                      onValueChange={(v) => updateRow(idx, "name", v)}
                    />
                  </TableCell>
                  <TableCell>
                    <Select
                      aria-label="交易所"
                      size="sm"
                      variant="bordered"
                      className="w-32"
                      classNames={{ trigger: "border-divider shadow-none" }}
                      selectedKeys={[w.exchange]}
                      onSelectionChange={(keys) => {
                        const v = Array.from(keys)[0] as "SH" | "SZ";
                        if (v) updateRow(idx, "exchange", v);
                      }}
                    >
                      <SelectItem key="SH">SH (上交所)</SelectItem>
                      <SelectItem key="SZ">SZ (深交所)</SelectItem>
                    </Select>
                  </TableCell>
                  <TableCell>
                    <Select
                      aria-label="指数分组"
                      size="sm"
                      variant="bordered"
                      className="w-32"
                      classNames={{ trigger: "border-divider shadow-none" }}
                      selectedKeys={[w.index_group]}
                      onSelectionChange={(keys) => {
                        const v = Array.from(keys)[0] as string;
                        if (v) updateRow(idx, "index_group", v);
                      }}
                    >
                      {groups.map((g) => (
                        <SelectItem key={g}>{g}</SelectItem>
                      ))}
                    </Select>
                  </TableCell>
                  <TableCell>
                    <Input
                      aria-label="权重"
                      size="sm"
                      type="number"
                      step="0.1"
                      variant="bordered"
                      className="w-20 font-mono"
                      classNames={{ inputWrapper: "border-divider shadow-none" }}
                      value={String(w.weight)}
                      onValueChange={(v) => updateRow(idx, "weight", Number(v))}
                    />
                  </TableCell>
                  <TableCell>
                    <Button
                      isIconOnly
                      size="sm"
                      color="danger"
                      variant="light"
                      className="h-8 w-8"
                      aria-label="删除"
                      onPress={() =>
                        setWatchlist((prev) => prev.filter((_, i) => i !== idx))
                      }
                    >
                      <Trash2 className="h-4 w-4 stroke-[1.5]" />
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardBody>
      </Card>
    </div>
  );
};
