# ETF Sentinel 监控逻辑审查报告

> **复核修订附注（2026-12-28）**：对照源码、单元测试与 A 股微结构逐条复核后，已确认以下结论与修复落点（详见 `.scratch/monitoring-logic-hardening/spec.md`）：
> - **已采纳并落地修复**：P1-1（`NEUTRAL` 单只封顶 `WARN` + 禁止进共振池 + 共振新增 `nt_strong_score` 门槛）、P1-2（分钟封口增量持久化 + 同日重启回载 + `first_hhmm` 与 ≥5 分钟缺口标 `partial`，注意 `minute_bars` 不存内外盘故不可用于重建估流）、P1-4（解析层保留 `None` + `09:31` 后连续竞价累计全零内外盘兜底，避开 `09:30` 集合竞价）、P1-5（`09:35` 分时段有效行情判据与切新浪/降级覆盖检查）、P2-1（明确保留全源 2 分钟断连/恢复穿透静音，修复恢复通知漏查飞书配置）、P2-5（受控后台异步任务派发飞书推送 + 停机排空，彻底解除对 `poll_once` 阻塞）、P3-1（文档及飞书测试卡片同步为 2 秒）。
> - **额外补查并同步修复 2 处漏网缺陷**：① 单只 `NEUTRAL / DIVERGENCE` 高分时也可突破 78 分直推 `STRONG`；② `09:25–09:29` 与 `12:59` 休市等待期静态帧混入滚动样本队列，导致早午盘开盘首分钟 `elapsed_sec` 虚高、量比被压低。
> - **明确否决的 2 项误判（不修改）**：
>   1. **P1-3（`13:00` 不在基线标签中）**：A 股午盘无集合竞价，腾讯 242 根分时中的 `13:00` 为成交额恒为 `0` 的静态锚点，保持 241 个活跃标签、跳过 `13:00` 是正确设计（若纳入反而会把 `13:01–13:04` 5 分钟基线拉低 20%）。
>   2. **P1-6（12–20s 对比 30s/60s 阈值）**：原报告数学方向说反——在更短时间内达到完整窗口涨跌幅门槛意味着瞬时斜率更剧烈（更严格而非缩小 3 倍），按时间等比缩小价格阈值反而会制造大量假极速告警，因此维持现有预热起算口径。
> - **暂缓项**：P2-2、P2-3、P2-4、C1、C2 属口径/数据源约束与表达偏好，本轮暂不动。

> 审查日期：2026-12-26  
> 审查基线：`main` @ `b7fde83`（已包含 PR #33 `feat/tier1-realtime-latency-opt`）  
> 审查范围：[README.md](../README.md)、[monitoring-rules.md](./monitoring-rules.md)、`app/` 监控代码、`.scratch/` 中的 V2 与数据完整性规格。仓库中未找到名为 `doc 10` 的独立文件，因此未纳入。  
> 验证方式：静态代码阅读 + 本地临时 SQLite / 合成行情复现。`uv run pytest -q`：**94 passed**。

## 结论

监控主链路可以跑，但存在多处会直接造成**错误信号、估流少算或复盘结论失真**的逻辑问题。这些问题不在于网络重试或前端展示，而集中在边界语义、口径与状态恢复上。现有测试全部通过，但以下问题均未被测试覆盖。

优先级定义：

- **P1**：会产生错误告警/推送，或直接破坏估流与复盘的数据正确性。
- **P2**：降级、口径、性能或可校准性问题，影响可信度但不一定立刻误报。
- **P3**：文档/测试缺口等低风险问题。

| 编号 | 优先级 | 问题 | 直接后果 |
| :--- | :---: | :--- | :--- |
| P1-1 | P1 | `NEUTRAL`“巨量分歧”可升级为 `STRONG` 强共振并推送 | 未定方向也能被推送成“国家队强共振” |
| P1-2 | P1 | 进程中途重启后全天估流被清空，且仍标记为完整 | 盘中估流少算，次日对账失真 |
| P1-3 | P1 | `13:00` 分钟线不在基线标签中 | 午后开盘 5 分钟量比基线错位 |
| P1-4 | P1 | 缺失内外盘被解析为 0，`est_flow_partial` 为 False | 缺失被当作可信的零估值 |
| P1-5 | P1 | 行情“有返回”不等于“有效” | 全池零价/零额可导致静默失明 |
| P1-6 | P1 | “30s/60s”指标可能只基于 12–20s 样本 | 重启或切源后假极速告警增多 |
| P2-1 | P2 | 静音未覆盖全源断连及恢复的系统健康告警 | 静音期间仍可能收到飞书 |
| P2-2 | P2 | “方向一致”会把正负相反的估算与实际判为一致 | 次日复盘方向吻合率偏高 |
| P2-3 | P2 | “15 日中位数基线”冷启动实际只有约 5 天 | 基线抗极值能力被高估 |
| P2-4 | P2 | 次龙头占比飙升的分母下限为 `0.05` | 小基数占比变化被压低 |
| P2-5 | P2 | 飞书推送仍在轮询协程内被 `await` | 推送慢时拖住下一轮行情轮询 |
| P3-1 | P3 | 最新分支默认轮询 2 秒，文档仍写 3 秒 | 文档与实际运行参数不一致 |

---

## P1：会产生错误信号或错误复盘

### P1-1 `NEUTRAL` 方向可升级为 `STRONG`“国家队强共振”并推送

**位置**：

- [detector.py:1485](../app/engine/detector.py#L1485) 把 `NEUTRAL` 候选也加入 `gated_candidates`
- [detector.py:1652](../app/engine/detector.py#L1652) 按 `(index_group, direction)` 聚合 180 秒共振，不排除 `NEUTRAL`
- [detector.py:956](../app/engine/detector.py#L956) 共振告警固定为 `level="STRONG"`
- [scheduler.py:769](../app/scheduler.py#L769) 任意非 FAST 的 `STRONG` 告警在 `enable_nt_strong_push` 开启时都会推送

**问题**：

`classify_microstructure` 对无法分出多空方向的放量返回 `("NEUTRAL", "DIVERGENCE")`。这类候选仍会进入 180 秒活跃触发池，而共振阶段只按方向字符串分组。两条 `NEUTRAL` 线索的 `direction` 相同，于是被当成“同向共振”。共振分数也没有最低门槛，两条刚过 `nt_warn_score`（默认 55）的 WARN 就足以生成 `STRONG` 推送。

**复现**：

用临时 SQLite 构造基线和两组合成行情（价格不变、成交额放大、OFI 中性、IOPV 不偏离）：两只 ETF 均为 `NEUTRAL / DIVERGENCE`、信度 59 的 WARN，随后聚合为一条：

- `category=GROUP_RESONANCE`
- `level=STRONG`
- `direction=NEUTRAL`
- 置信度 69
- 标题为“HS300 2只同步巨量分歧”

**建议**：

1. 只有 `BUY` / `SELL` 才能进入同向共振池；`NEUTRAL` 最多保留为单只 WARN 线索。
2. 为共振综合置信度设置强推送门槛；两条 WARN 不能无条件升级为 `STRONG`。
3. 增加 `NEUTRAL`、跨组共振和低分共振的回归测试。

### P1-2 进程中途重启后，全天估流会少算，却被当成完整数据

**位置**：

- [detector.py:300](../app/engine/detector.py#L300) 跨日时清空 `_flow_trackers` 与分钟累加器
- [detector.py:381](../app/engine/detector.py#L381) 只把当前内存状态写入 `daily_intraday_flow_estimates`
- [detector.py:138](../app/engine/detector.py#L138) `partial` 只在内外盘缺失时置位
- [scheduler.py:825](../app/scheduler.py#L825) 15:10 收盘任务直接持久化当前内存估流

**问题**：

估流只在进程内按分钟累加。启动时不会从数据库已保存的分钟线或当日已有估算恢复。如果 10:30 发生部署、崩溃重启或容器重建，15:10 写入数据库的是 10:30–15:00 的估流，但 `partial` 仍为 `False`。次日 08:45 拿这段半天估流与官方全天份额变动对账，会得到错误的“方向偏离”或“方向一致”。

`partial` 目前只表达“内外盘字段缺失”，没有表达“估算开始晚/缺少早盘/覆盖分钟不足”。

**建议**：

- 记录当日估流的开始时间、已覆盖分钟数与期望分钟数，缺失任何时段时把 `partial` 置为 `True`，或单独增加 `coverage_ratio`。
- 启动时用当日已入库的分钟线重建估流，或直接把最终估流按分钟增量写入 SQLite 以便恢复。
- 将“有当日估算但覆盖不足”明确展示在看板和次日对账卡片中。

### P1-3 `13:00` 分钟线被记录，却永远不在基线标签中

**位置**：

- [calendar_cn.py:117](../app/calendar_cn.py#L117) `ACTIVE_TRADING_MINUTE_LABELS` 的构造
- [calendar_cn.py:160](../app/calendar_cn.py#L160) 12:59–13:00 被归类为 `13:00`
- [calendar_cn.py:183](../app/calendar_cn.py#L183) 基线标签回溯只从该标签表取数
- [detector.py:640](../app/engine/detector.py#L640) `_estimate_baseline_window` 按标签汇总历史中位数

**证据**：

- `len(ACTIVE_TRADING_MINUTE_LABELS) == 241`，而腾讯分时及自录分钟线是 242 根，缺的正是 `13:00`。
- 实测 `recent_trading_minute_labels(13:00:30, 5)` 返回：

  `['11:27', '11:28', '11:29', '11:30', '13:01']`

也就是说，下午开盘后的 13:01–13:04，5 分钟基线会拼上午盘最后几分钟和 13:01，完全漏掉刚从午休切回来的 13:00。量比会系统性偏大或偏小，午后开盘天然放量又容易触发误报或漏报。

**建议**：

把 `13:00` 加入活跃分钟标签表（上午段和下午段联合成 242 个标签），并补一条“标签数 242、13:00 可查询、13:01 回看包含 13:00”的测试。

### P1-4 缺失内外盘被解析成 0，`est_flow_partial` 为 False

**位置**：

- [_sources.py:28](../app/fetchers/_sources.py#L28) `safe_float` 把空串、`"-"` 等返回 `0.0`
- [realtime.py:77](../app/fetchers/realtime.py#L77) 解析腾讯字段直接调用 `safe_float`
- [detector.py:416](../app/engine/detector.py#L416) `has_oi` 只判断 `is not None`

**问题与复现**：

用 `AnomalyDetector.process_quotes` 直接喂入 `outer_vol=0、inner_vol=0` 且成交额正常的行情，下一分钟封口后：

- `est_flow_partial == False`
- `valid_minutes == 0`
- 分钟估流记为 0

把相同数据改成 `outer_vol=None、inner_vol=None`，`est_flow_partial` 才为 `True`。这违反了 [AGENTS.md](../AGENTS.md) 中“缺失内外盘记 0 且标记不完整”的约束。解析层把“缺失”压成 0 后，下游已经无法区分“没有成交所以内外盘真的为 0”和“字段缺失”。

**建议**：

解析层对缺失值保留 `None`；只有明确返回数字 0 时才是真实的 0。对成交额 > 0 但当分钟外盘+内盘 = 0 的异常组合，也应把该分钟视为数据不完整。方向投票虽会因 OFI 为 `None` 而弃权，但估流的完整性标记不能因此缺失。

### P1-5 “有行情返回”被当成“行情有效”

**位置**：

- [scheduler.py:206](../app/scheduler.py#L206) `_quote_degraded_status` 只检查代码是否出现在返回列表中
- [realtime.py:222](../app/fetchers/realtime.py#L222) 返回列表不对 `price > 0`、`amount > 0` 做过滤
- [detector.py:1336](../app/engine/detector.py#L1336) `has_valid_quote = q.price > 0 and q.amount > 0`

**问题**：

如果腾讯返回了 24 只代码齐全、但价格或成交额全为 0 的数据：

1. `tx_etfs` 非空，不会切到新浪备用源；
2. `_quote_degraded_status` 认为标的齐全，不会提示 `quote_degraded`；
3. 检测器在 `has_valid_quote` 处静默跳过全部信号。

监控看起来仍在轮询、状态也正常，实际上已经失明。缺失部分标的时也只在持续 5 分钟后才发迟到告警。

**建议**：

以“至少有一只启用标的具有有效价格和成交额”为源可用判据；把零价或零额的行当作无效并计入缺失。若有效标的数少于启用池，应立即标记降级，而不是只看代码是否出现。

### P1-6 标成“30s / 60s”的指标，实际可能只用了 12–20 秒

**位置**：

- [detector.py:1383](../app/engine/detector.py#L1383) `pct_30s` 在 `elapsed_sec >= 12` 时就赋值
- [detector.py:1384](../app/engine/detector.py#L1384) `pct_60s` 在 `elapsed_sec >= 20` 时就赋值
- [detector.py:1387](../app/engine/detector.py#L1387) `delta_prem_60s`、`ofi_60s` 同样以 20 秒为下限
- [detector.py:682](../app/engine/detector.py#L682) 极速雷达阈值直接与完整 30s/60s 阈值比较
- [detector.py:1374](../app/engine/detector.py#L1374) 只有成交量基线按实际秒数折算

**问题**：

成交量基线的 `eff_base_*` 会按 `elapsed_sec` 折算，但价格涨跌幅阈值、折溢价跃迁和 OFI 阈值没有折算。服务重启、腾讯与新浪之间切换数据源、采样变稀后的前 20–59 秒，一个 20 秒的 0.30% 波动会被拿去和“30 秒 0.30%”的阈值比较，等价于把阈值缩小了 3 倍；字段名却仍显示“60 秒跃迁”。

**建议**：

1. 在 `elapsed >= window` 前，不计算或 `return None` 该窗口指标，而非用不完整样本兜底成 0；
2. 或者按实际 `elapsed / window` 对阈值做等比缩放，并在 UI/卡片中标注实际窗口；
3. 增加“启动后第 12 秒不得触发 30 秒阈值”“切源后 20 秒不得产出 60 秒指标”的测试。

---

## P2：降级、口径与可靠性

### P2-1 静音没有覆盖全源断连与恢复的健康告警

**位置**：

- [monitoring-rules.md:199](./monitoring-rules.md#L199) 承诺静音期间暂停盘中飞书推送
- [scheduler.py:745](../app/scheduler.py#L745) 新的 `CoreHealthMonitor` 路径会把 `muted` 传给 `_dispatch_health_alert`
- [scheduler.py:726](../app/scheduler.py#L726) 数据源恢复通知直接调用 `notifier.send_alert`
- [scheduler.py:796](../app/scheduler.py#L796) “全行情源连续拉取异常”健康告警同样直接发送

**问题**：

`muted = self.detector.is_muted(now)` 只覆盖了新的健康监控分支。全源断连超过约 2 分钟的告警、以及数据源恢复通知，都绕过 `_dispatch_health_alert` 直接发飞书，静音期间仍会打扰用户。两条路径也没有统一的静音兜底。

**建议**：所有 HEALTH 告警和恢复通知统一走 `_dispatch_health_alert(record, muted)`，并在测试中覆盖“静音状态下全源断连不发飞书但仍落库”。

### P2-2 “方向一致”会把正负相反的估算与官方值判为一致

**位置**：[scoring.py:438](../app/engine/scoring.py#L438)

当前函数 `compute_flow_reconciliation` 的判定为：

```python
(est > 0 and official > 0)
or (est < 0 and official < 0)
or (abs(est) <= 5.0 and abs(official) <= 5.0)
```

因此 `est = +4.9 亿`、`official = -4.9 亿` 也会被标成“方向一致”。在次日 08:45 卡片里，这是核心结论之一，容易高估模型准确率。

**建议**：方向一致只要求同号且越过一个最小绝对值；零附近区间单独命名为“均处于平稳区间”。不要把“都小”混同于“方向相同”。

### P2-3 “15 日中位数基线”冷启动实际只有约 5 天

**位置**：

- [monitoring-rules.md:42](./monitoring-rules.md#L42) 文档写默认回看 15 个交易日
- [history.py:198](../app/fetchers/history.py#L198) 每次只向腾讯 5 日分时接口回填 `ndays=5`
- [scheduler.py:531](../app/scheduler.py#L531) 启动回填与 15:10 回填都调用这个 5 日窗口
- [db.py:251](../app/db.py#L251) 基线按“有任意数据的交易日”为天数，未检查每个分钟槽位的覆盖

**问题**：

新数据库冷启动时只有 5 日数据（若在盘中启动，当日被排除后只有 4 日），之后靠每天自录积累到 15 天才真正达到文档口径。健康检查只要求 ≥3 个交易日，且只要某天有任意分钟数据就算“1 天”，并不保证 09:30–15:00 每个分钟都有样本。早期所谓“中位数抗极值”并不成立。

**建议**：在文档和 UI 标明“冷启动仅 5 日”；健康项增加每只 ETF、每个分钟槽位的覆盖比例；在条件允许时补齐更长的历史分时，或通过累计多个交易日逐步预热而非宣称已使用 15 日基线。

### P2-4 次龙头占比飙升的分母下限为 0.05

**位置**：[detector.py:1058](../app/engine/detector.py#L1058)

```python
round(cur_share / max(base_share, 0.05), 2)
```

当次龙头常态成交占比低于 5% 时，分母被强行抬高到 0.05：常态 1% → 当前 3%（真实 3 倍）只会算出 0.6 倍，无法触发“占比飙升”。反过来，分母被钳制后，只有当前的绝对占比大幅上升才可能得分。

**建议**：明确这是“带先验平滑的占比变化”还是“相对常态的倍数”。若需要防小分母爆炸，可加入平滑项并同步修改文档公式和评分档位，避免使用“相对常态飙升 ≥2.2x”这样的描述。

### P2-5 飞书推送仍在轮询协程内被 `await`，慢推送会拖住行情轮询

**位置**：[scheduler.py:786](../app/scheduler.py#L786)

最新分支已经先落库并通过 SSE 广播，再并发推送飞书并回写状态。但推送仍通过 `await asyncio.gather(...)` 等待完成后才执行 `finally: self._poll_running = False`（[scheduler.py:811](../app/scheduler.py#L811)），期间新的 `poll_once` 会在 `_poll_running` 检查处直接返回（[scheduler.py:719](../app/scheduler.py#L719)）。

飞书 token 获取和消息发送都有 10 秒级超时。一旦飞书网关变慢，本应在 2 秒轮询间隔运行的行情处理会被跳过若干轮，盘中监控延迟升高。

**建议**：把飞书发送放入独立的任务队列/后台任务，不阻塞 `poll_once` 释放；并给队列做单条超时、重试和告警状态回写。

---

## P3：文档与一致性

### P3-1 默认轮询已改为 2 秒，文档仍写 3 秒

- 实际默认值：[config.py:25](../app/config.py#L25) 为 `poll_interval_seconds: float = 2.0`；`.env.example` 也已改为 2 秒。
- 文档仍写 3 秒：[README.md:5](../README.md#L5)、[README.md:51](../README.md#L51)、[monitoring-rules.md:3](./monitoring-rules.md#L3)。

请同步修订文案和截图/说明；这不会导致错误信号，但会让调参和排查基于错误的心跳假设。

---

## 概念与口径风险（不列为代码缺陷）

### C1. “国家队”实时识别只是线索推断

Level-1 内外盘、五档挂单、IOPV 折溢价无法区分中央汇金、套利盘、做市商和其他机构；`role=secondary` 也只是静态持仓标记，不是当日资金身份。“国家队强指纹”更适合表达为“宽基 ETF 放量/折溢价异动线索”。现有 README 已有免责声明，但推送标题、卡片结论仍偏强。

### C2. “官方实锤净申赎金额”本身是估算

[models.py:32](../app/models.py#L32) 的 `estimate_net_flow_yi` 使用 `Δ份额 × 当日收盘价`。一级市场 ETF 申赎按 NAV 结算，且份额变化还可能包含份额折算、合并等非申赎事件。交易所份额数据是可靠的“份额变动”，但换算成金额应明确标注为“按收盘价估算”，不能等同于实际净申赎现金流。建议用 NAV/IOPV 或官方净值替代收盘价，并把文案从“官方实锤金额”改为“官方份额变动推算”。

---

## 现有测试的缺口

`uv run pytest -q` 当前为 **94 passed, 1 warning**。以下场景没有测试：

1. `NEUTRAL / DIVERGENCE` 参与同组/跨组共振与强推送的路径。
2. 盘中重启后估流覆盖不完整但 `partial=False` 的行为。
3. `ACTIVE_TRADING_MINUTE_LABELS` 与 242 根分钟线、`13:00` 标签的一致性。
4. 腾讯字段为 `"-"` / 空串时，`outer_vol`、`inner_vol` 是否保留 `None` 语义并置位 `est_flow_partial`。
5. 价格或成交额为 0 的“有返回但无效”行情是否触发降级。
6. 启动/切源后 12–20 秒内，是否错误地按完整 30s/60s 阈值触发告警。
7. 静音状态下是否覆盖全源断连与恢复通知。
8. 次日对账中估算与实际符号相反但绝对值都小于 5 亿元的情况。
9. 飞书推送慢/超时时，是否会阻塞下一轮轮询。

上述复现均在临时 SQLite 和直接调用检测器/日历函数的独立脚本中完成，未修改生产数据库，也未依赖实盘网络。本文档仅记录审查结论，没有修改任何运行代码。

## 建议修复顺序

1. **P1-1**：排除 `NEUTRAL` 共振和低分强推。
2. **P1-2**、**P1-3**：修复估流覆盖与 13:00 基线标签，这两项直接影响盘中估流及次日复盘。
3. **P1-4**、**P1-5**：统一缺失/无效行情语义，避免静默失明。
4. **P1-6**：窗口指标按实际 elapsed 约束或缩放。
5. **P2-1 ~ P2-5**：静音、对账口径、基线与推送阻塞。
6. **P3-1**：同步文档与默认参数。
