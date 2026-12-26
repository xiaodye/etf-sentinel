# 05: 盘中实时资金净流估算（亿元）与次日 08:45 官方实锤偏差对照闭环

**What to build:** 构建盘中实时资金净流入/流出估算（亿元）与次日官方份额实锤偏差复盘闭环：在每个交易分钟基于归一化主动订单流（OFI）× 分钟成交额并结合真 IOPV 折溢价方向及托底/压盘形态进行权重修正，实时累加单只 ETF、各指数分组与全池的「盘中估算净流（亿元）」（新浪冷备内外盘缺失时不猜方向，计 0 并标 `est_flow_partial = True`）；新增 SQLite 持久化表 `daily_intraday_flow_estimates` 在收盘时落库当日估算值；将盘中估算净流（明确标注“估算口径”，不单独触发推送）融入实时 API/SSE、盘中告警卡、15:10 收盘快报 Card 2.0 与 Web 实时看板；并在次日 08:45 盘前官方份额实锤卡及 `/shares` 份额复盘页中自动关联前日盘中估算与交易所官方真实净申赎，展示金额偏差与方向吻合结论。

**Blocked by:** 03: 轨道 1 国家队指纹五维评分引擎、五类微结构行为形态与端到端呈现

**Status:** done

- [x] 检测引擎按分钟累加单只 ETF 的盘中估算净流 `est_intraday_net_flow_yi`（含已封口分钟与当前实时分钟）：具备腾讯内外盘时按 `bar_amount_yi × signed_effective_ofi × prem_weight` 计算（同向显著折溢价 `|prem| ≥ 0.05%` 权重 `1.0`、平价区间 `0.5`、明确托底/压盘按承接/压盘方向计 `0.4`、普通反向背离衰减为 `0.2`）；新浪冷备导致内外盘为 `None` 时该分钟计 `0` 并置 `est_flow_partial = True`。
- [x] 数据库新增 `daily_intraday_flow_estimates` 表（主键 `(trade_date, code)`，含估算净流、有效分钟数、总分钟数、缺口标记与更新时间），无需破坏既有表结构；盘中收盘封口与 15:10 收盘快报任务自动将当日各标的最终盘中估算净流持久化落库。
- [x] `/api/live` 与 SSE `snapshot` 透传单只 `est_intraday_net_flow_yi`、分组 `GroupSummary.est_intraday_net_flow_yi`、全池 `total_est_intraday_net_flow_yi` 与 `est_flow_partial`；`/api/shares/history` 为每个交易日关联并计算 `intraday_est_flow_yi`、`flow_est_diff_yi = official - intraday_est` 与 `flow_direction_match`（同正、同负或均在 ±5 亿平稳区间内为吻合）。
- [x] 飞书 Card 2.0 全面融入盘中估算净流与次日复盘对照：轨道 1 盘中告警卡 KPI 栏展示盘中估算净流（估）；15:10 收盘快报 KPI 分栏新增「全池盘中估算净流（估算口径）」且明细表格补充真 IOPV 折溢价与估算净流；08:45 盘前官方份额实锤卡新增「昨日盘中估算 vs 官方实锤对照」提示/折叠区块（展示估算值、官方值、差值与方向吻合度，无估算历史日优雅省略）；盘中估算净流本身不单独触发实时告警推送。
- [x] Web 看板顶部大盘栏新增全池「盘中估算净流（估）」红绿读数（缺口时带提示标记），分组共振条、ETF 卡片与详情弹窗展示对应估算净流；`/shares` 官方份额复盘页新增逐日「盘中估算 vs 官方实锤」偏差与方向吻合对照列/卡片。
- [x] 自动化测试覆盖：腾讯正常分钟累加与托底/压盘折溢价修正计算、新浪冷备降级不硬猜且准确标记 `est_flow_partial = True`（T09）、T 日收盘估算落库与 T+1 日官方份额入库后的差值与方向吻合计算（T12）、15:10 收盘报与 08:45 盘前实锤 Card 2.0 JSON 结构校验，以及前端构建全绿。

## Comments

- 已通过 PR #27 合并至 `main`（全量测试 `89 passed`，前端 `pnpm run typecheck && pnpm run build` 通过）。
