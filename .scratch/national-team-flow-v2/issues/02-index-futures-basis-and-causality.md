# 02: 股指期货（IF0/IH0/IC0/IM0）实时采集与期现基差/因果状态

**What to build:** 实现新浪免费股指期货实时辅助 Provider，盘中同步采集四大股指期货主力连续合约（`IF0` 沪深 300、`IH0` 上证 50、`IC0` 中证 500、`IM0` 中证 1000）的实时价格、昨结算价、涨跌幅、成交量与持仓量，结合现货基准指数计算实时期现基差率（`basis_pct`）及 30 秒/60 秒期货动量与基差边际变化（`delta_basis_60s`）；在检测引擎中为每个有映射期货的指数分组产出期现因果状态（`ETF_LED` 现货主导 / `FUTURES_LED` 期指主导 / `SYNC` 期现同步 / `UNAVAILABLE` 无对照），且期货采集严格实行独立短超时与故障隔离（绝不阻塞或拖垮 ETF 主轮询）；端到端通过 `/api/live`、SSE 与 Web 看板顶部期指微条直观展示四大股指期货与基差动态。

**Blocked by:** 01: 可插拔行情源抽象、真 IOPV/VWAP、标的池角色与 15 日中位数基线

**Status:** done

- [x] 实现基于 `FuturesProvider` 协议的新浪股指期货采集器，映射 `HS300 → IF0`、`SSE50 → IH0`、`CSI500 → IC0`、`CSI1000 → IM0`，准确解析最新价、昨结算价、期货涨跌幅、成交量与持仓量，并结合对应现货指数计算实时基差率 `basis_pct = (futures_price - index_price) / index_price × 100`。
- [x] 股指期货采集执行独立短超时（默认 2.0 秒）与严格故障隔离：当新浪期货接口超时、报错或返回空数据时，仅记录警告并将本轮期货快照置空，绝不导致 ETF 主行情降级、不计入轮询连续错误、不触发飞书失明健康告警，仅在看板降级诊断浮层中以 `info` 级别提示“期指辅助暂不可用”。
- [x] 检测引擎维护四大期指的同源连续有效短窗采样，计算 `pct_30s`、`pct_60s` 与 `delta_basis_60s`，并结合 ETF 放量倍数与真 IOPV 60 秒跃迁（`delta_prem_60s`）为每个指数分组产出清晰的期现因果状态：`ETF_LED`、`FUTURES_LED`、`SYNC` 或 `UNAVAILABLE`（无对应期指分组如 `CHINEXT`/`STAR50` 或接口异常时固定为 `UNAVAILABLE`）。
- [x] `/api/live` 与 SSE `snapshot` 载荷新增顶层 `futures` 字典及 `GroupSummary.futures_causality` 字段；Web 看板顶部大盘栏新增 `IF0 / IH0 / IC0 / IM0` 四大期指实时涨跌与基差微条（不可用时优雅降级隐藏或标 `--`，不影响主栏布局）。
- [x] 自动化测试覆盖：通过 `httpx.MockTransport` 验证四大期指报文解析与基差计算、期货接口超时/失败时的完全非阻塞隔离（T10）、期指率先急动+基差扩张判为 `FUTURES_LED` 与 ETF 爆量+IOPV 跃迁领先判为 `ETF_LED` 的时序判定，以及 API 契约与前端构建零回归。

## Comments

- 已通过 PR #24 合并至 `main`。
