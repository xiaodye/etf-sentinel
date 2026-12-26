# 01: 可插拔行情源抽象、真 IOPV/VWAP、标的池角色与 15 日中位数基线

**What to build:** 完成行情采集层的前置可插拔抽象（定义 `QuoteProvider` 与 `FuturesProvider` 标准接口，并在实时快照模型预留可选 L2 扩展字段），在不增加任何额外网络请求的前提下从腾讯主源补齐实时参考净值（IOPV）、真折溢价率、60 秒折溢价边际跃迁（`delta_prem_60s`）与当日成交均价（VWAP），新浪冷备或 IOPV 缺失时自动回退至相对基准指数代理口径并明确标出；将历史同时段分时成交基线升级为近 15 个交易日统计中位数（Median）并同步计算多标的分组的次龙头常态成交占比基准；为 24 只默认汇金宽基补充 `leader / secondary` 角色元数据（旧库读取时按默认映射自动补全）；同时端到端升级 API/SSE 契约与 Web 看板（ETF 卡片/弹窗/分组条改用真 IOPV 折溢价并标注来源，配置页支持在线编辑标的角色与基线天数），让系统立即摆脱假溢价与单日天量基线致盲问题。

**Blocked by:** None (can start immediately)

**Status:** done

- [x] 行情采集层抽象出 `QuoteProvider` 与 `FuturesProvider` 协议，实时行情领域模型保留可选 L2 扩展位（`l2_large_buy_ratio`、`l2_cancel_rate`、`l2_iceberg_score`，默认 `None`），免费源运行保持「腾讯主源 → 新浪冷备」且正常情况零额外外部请求。
- [x] 腾讯批量行情正确解析并填充 `iopv`（索引 78，>0 有效）、`vwap`（索引 51，>0 有效）与 `iopv_premium_pct = (price - iopv) / iopv × 100`，标注 `premium_source = "iopv"`；当单只 IOPV 缺失/为 0 或当轮降级至新浪冷备时，自动回退相对基准涨跌幅差并标注 `premium_source = "index_proxy"`；同源连续有效窗口内正确产出 60 秒折溢价跃迁 `delta_prem_60s`。
- [x] 默认 24 只宽基监控池全部具备 `role` 字段（6 只主龙头 `510300`、`510050`、`510500`、`512100`、`159915`、`588000` 标为 `leader`，其余 18 只汇金次龙头及单标战略宽基标为 `secondary`）；读取升级前旧 SQLite 库的 `watchlist` 时自动按默认映射补全 `role`，用户自定义新增标的默认 `leader` 且可通过配置 API 热更新持久化。
- [x] 历史同时段（`HH:MM`）分时成交基线默认回看天数提升至 `baseline_days = 15`（可配置范围 5–30），基线计算由算术平均改为严格统计中位数（冷启动不足天数按实际可用天数平滑计算，兼容既有 `<3 日` 健康诊断）；并基于中位数基线为多标的指数分组产出常态 5 分钟次龙头成交占比基准。
- [x] `/api/live`、`/api/stream`（SSE `snapshot`）与 `/api/config` 完整透传 `iopv`、`iopv_premium_pct`、`vwap`、`premium_source`、`delta_prem_60s`、`role` 与新 `baseline_days`；Web 看板分组条、ETF 卡片与详情弹窗展示真 IOPV 与折溢价率（区分 `IOPV` / `代理` 标识），设置页开放标的角色（主龙头 / 汇金次龙头）切换与基线天数调整，且旧库升级零报错。
- [x] 自动化测试覆盖：单日 20x 异常天量不再污染中位数基线（T01）、昨日收盘折价次日平盘回归不再制造假正溢价（T02）、腾讯主源 IOPV/VWAP 解析与新浪冷备代理回退、旧版 SQLite 数据库无痛升级（T14）以及前端 `pnpm run typecheck && pnpm run build` 零错误通过。

## Comments

- 已通过 PR #23 合并至 `main`。
