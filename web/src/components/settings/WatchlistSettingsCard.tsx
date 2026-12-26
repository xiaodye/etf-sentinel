import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Button, Card, Input, ListBox, Select, Switch, Tooltip, toast } from "@heroui/react";
import {
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Plus,
  Save,
  Trash2,
} from "lucide-react";
import { sentinelApi } from "../../lib/api";
import {
  getDefaultIndexGroupForDisplayGroup,
  groupByDisplayGroup,
  resolveDisplayGroup,
  type DisplayGroupKey,
} from "../../lib/groups";
import type { WatchlistConfigItem } from "../../types/api";

interface WatchlistRow extends WatchlistConfigItem {
  _rowId: string;
}

interface WatchlistSettingsCardProps {
  initialWatchlist: WatchlistConfigItem[];
  groups: string[];
  onSaved: () => void;
}

export function WatchlistSettingsCard({
  initialWatchlist,
  groups,
  onSaved,
}: WatchlistSettingsCardProps) {
  const rowSeqRef = useRef(0);
  const nextRowId = () => {
    rowSeqRef.current += 1;
    return `wl-row-${rowSeqRef.current}`;
  };

  const [watchlist, setWatchlist] = useState<WatchlistRow[]>(() =>
    initialWatchlist.map((item) => ({ ...item, _rowId: nextRowId() }))
  );
  const [collapsedGroups, setCollapsedGroups] = useState<Set<DisplayGroupKey>>(() => new Set());

  useEffect(() => {
    setWatchlist(initialWatchlist.map((item) => ({ ...item, _rowId: nextRowId() })));
  }, [initialWatchlist]);

  const groupedWatchlist = useMemo(
    () => groupByDisplayGroup(watchlist, (row) => row.index_group),
    [watchlist]
  );

  const enabledCount = useMemo(
    () => watchlist.filter((item) => item.enabled).length,
    [watchlist]
  );

  const allCollapsed =
    groupedWatchlist.length > 0 &&
    groupedWatchlist.every((bucket) => collapsedGroups.has(bucket.meta.key));

  const expandGroup = (groupKey: DisplayGroupKey) => {
    setCollapsedGroups((prev) => {
      if (!prev.has(groupKey)) return prev;
      const next = new Set(prev);
      next.delete(groupKey);
      return next;
    });
  };

  const toggleGroup = (groupKey: DisplayGroupKey) => {
    setCollapsedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(groupKey)) {
        next.delete(groupKey);
      } else {
        next.add(groupKey);
      }
      return next;
    });
  };

  const toggleAllGroups = () => {
    if (allCollapsed) {
      setCollapsedGroups(new Set());
    } else {
      setCollapsedGroups(new Set(groupedWatchlist.map((bucket) => bucket.meta.key)));
    }
  };

  const addRowForIndexGroup = (indexGroup: string) => {
    const targetDisplayGroup = resolveDisplayGroup(indexGroup);
    expandGroup(targetDisplayGroup);
    setWatchlist((prev) => [
      ...prev,
      {
        _rowId: nextRowId(),
        code: "",
        name: "",
        exchange: "SH",
        index_group: indexGroup,
        role: "leader",
        enabled: true,
        weight: 1.0,
      },
    ]);
  };

  const saveMutation = useMutation({
    mutationFn: (valid: WatchlistConfigItem[]) => sentinelApi.saveWatchlist(valid),
    onSuccess: (res) => {
      toast.success("监控标的池已保存", {
        description: `共 ${res.count} 只宽基 ETF 已生效，实时看盘缓存已刷新`,
      });
      onSaved();
    },
    onError: (err) => {
      toast.danger("保存标的池失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    },
  });

  const handleSave = () => {
    const orderedRows = groupedWatchlist.flatMap((bucket) => bucket.items);
    const valid: WatchlistConfigItem[] = orderedRows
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
    saveMutation.mutate(valid);
  };

  const updateRow = <K extends keyof WatchlistConfigItem>(
    rowId: string,
    key: K,
    val: WatchlistConfigItem[K]
  ) => {
    if (key === "index_group" && typeof val === "string") {
      expandGroup(resolveDisplayGroup(val));
    }
    setWatchlist((prev) =>
      prev.map((it) => (it._rowId === rowId ? { ...it, [key]: val } : it))
    );
  };

  return (
    <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
      <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <div>
          <span className="text-sm font-semibold text-foreground">
            监控标的池管理（支持在线增删启停）
          </span>
          <p className="text-xs text-muted">
            当前共 {watchlist.length} 只标的（已启用 {enabledCount} 只 · {groupedWatchlist.length} 个宽基组）·
            保存后立即失效旧基线并刷新实时看盘页
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {groupedWatchlist.length > 0 && (
            <Button
              size="sm"
              variant="outline"
              className="h-8 rounded-lg px-3 text-xs text-muted hover:text-foreground"
              onPress={toggleAllGroups}
            >
              {allCollapsed ? (
                <ChevronsUpDown className="h-3.5 w-3.5 stroke-[1.5]" />
              ) : (
                <ChevronsDownUp className="h-3.5 w-3.5 stroke-[1.5]" />
              )}
              <span>{allCollapsed ? "全部展开" : "全部收起"}</span>
            </Button>
          )}
          <Button
            size="sm"
            variant="outline"
            className="h-8 rounded-lg px-3 text-xs"
            onPress={() => addRowForIndexGroup(groups[0] || "HS300")}
          >
            <Plus className="h-3.5 w-3.5 stroke-[1.5]" />
            <span>新增 ETF</span>
          </Button>
          <Button
            size="sm"
            variant="primary"
            className="h-8 rounded-lg px-3.5 text-xs font-medium"
            isDisabled={saveMutation.isPending}
            onPress={handleSave}
          >
            <Save className="h-3.5 w-3.5 stroke-[1.5]" />
            <span>{saveMutation.isPending ? "保存中..." : "保存标的池"}</span>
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
              <th className="px-3 py-2.5 font-medium">标的角色</th>
              <th className="px-3 py-2.5 font-medium">权重</th>
              <th className="px-4 py-2.5 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {watchlist.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-8 text-center text-muted">
                  标的池为空，请点击右上角「新增 ETF」（空池将被保存校验拦截）
                </td>
              </tr>
            ) : (
              groupedWatchlist.map((bucket) => {
                const isCollapsed = collapsedGroups.has(bucket.meta.key);
                const groupEnabled = bucket.items.filter((it) => it.enabled).length;
                const defaultGroupForAdd = getDefaultIndexGroupForDisplayGroup(
                  bucket.meta.key,
                  groups
                );

                return (
                  <Fragment key={bucket.meta.key}>
                    <tr className="bg-surface-secondary/50 transition-colors hover:bg-surface-secondary/80">
                      <td colSpan={8} className="px-4 py-2">
                        <div className="flex items-center justify-between gap-2">
                          <button
                            type="button"
                            aria-expanded={!isCollapsed}
                            onClick={() => toggleGroup(bucket.meta.key)}
                            className="flex flex-1 cursor-pointer items-center gap-2 text-left"
                          >
                            {isCollapsed ? (
                              <ChevronRight className="h-3.5 w-3.5 shrink-0 stroke-[1.75] text-muted" />
                            ) : (
                              <ChevronDown className="h-3.5 w-3.5 shrink-0 stroke-[1.75] text-muted" />
                            )}
                            <span className="text-xs font-semibold text-foreground">
                              {bucket.meta.label}
                            </span>
                            <span className="rounded bg-surface px-1.5 py-0.5 font-mono text-[11px] text-muted">
                              {bucket.meta.key}
                            </span>
                            <span className="font-mono text-[11px] text-muted tabular-nums">
                              {groupEnabled}/{bucket.items.length} 启用
                            </span>
                          </button>

                          <Button
                            size="sm"
                            variant="ghost"
                            className="h-7 rounded-md px-2 text-[11px] text-muted hover:text-foreground"
                            onPress={() => addRowForIndexGroup(defaultGroupForAdd)}
                          >
                            <Plus className="h-3 w-3 stroke-[1.75]" />
                            <span>本组新增</span>
                          </Button>
                        </div>
                      </td>
                    </tr>

                    {!isCollapsed &&
                      bucket.items.map((w, idx) => (
                        <tr key={w._rowId} className="transition-colors hover:bg-surface-secondary/25">
                          <td className="px-4 py-2">
                            <Switch
                              aria-label={`启用 ${w.code || idx}`}
                              size="sm"
                              isSelected={w.enabled}
                              onChange={(checked) => updateRow(w._rowId, "enabled", checked)}
                            >
                              <Switch.Content>
                                <Switch.Control>
                                  <Switch.Thumb />
                                </Switch.Control>
                              </Switch.Content>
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
                            <Select
                              aria-label="标的角色"
                              className="w-32"
                              value={w.role || "leader"}
                              onChange={(key) => {
                                if (key === "leader" || key === "secondary") {
                                  updateRow(w._rowId, "role", key);
                                }
                              }}
                            >
                              <Select.Trigger className="h-8 min-h-8 rounded-lg border border-border bg-surface-secondary/50 px-2.5 text-xs">
                                <Select.Value className="text-xs" />
                                <Select.Indicator />
                              </Select.Trigger>
                              <Select.Popover>
                                <ListBox>
                                  <ListBox.Item id="leader" textValue="主龙头">
                                    主龙头
                                  </ListBox.Item>
                                  <ListBox.Item id="secondary" textValue="汇金次龙头">
                                    汇金次龙头
                                  </ListBox.Item>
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
                            <Tooltip delay={200}>
                              <Tooltip.Trigger className="inline-flex">
                                <Button
                                  isIconOnly
                                  isDisabled
                                  size="sm"
                                  variant="danger-soft"
                                  className="h-8 w-8 rounded-lg"
                                  aria-label={`删除 ${w.code || idx}（已禁用）`}
                                >
                                  <Trash2 className="h-3.5 w-3.5 stroke-[1.5]" />
                                </Button>
                              </Tooltip.Trigger>
                              <Tooltip.Content>
                                核心宽基标的已锁定，暂不支持删除，可通过左侧开关停用
                              </Tooltip.Content>
                            </Tooltip>
                          </td>
                        </tr>
                      ))}
                  </Fragment>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
