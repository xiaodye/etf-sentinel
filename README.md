# ETF Sentinel · A 股国家队宽基 ETF 流向与大单共振监控

面向 A 股投资者的零成本宽基 ETF 盘中实时异动监控与盘后交易所官方份额实锤系统。

## 技术栈

- **前端 (`web/`)**：TanStack Start（SPA 静态模式）+ TanStack Router + TanStack Query + React 19 + TypeScript + Tailwind CSS v4 + HeroUI v3（纯 CSS 动画、无 Framer Motion）+ Apache ECharts 5 + Lucide Icons
- **后端 (`app/`)**：Python 3.11 + `uv` + FastAPI + SSE (`GET /api/stream`) + APScheduler + httpx + SQLite (WAL 模式)
- **部署**：Docker 两阶段构建（Node 22 编译 TanStack Start 静态 SPA → Python 3.11 + `uv` 精简运行时单容器托管 API、SSE、调度器与 SPA History Fallback）

## 核心特性

1. **一主一备极简行情采集与 SSE 实时推送**
   - 盘中每 3 秒默认仅请求**腾讯主源**（量价、五档委买/委卖挂单金额、内外盘主动成交与全部基准指数），零并发、零熔断状态机；仅当腾讯故障或返回空时当轮自动降级至**新浪冷备**（含全部基准指数与五档），下轮自动恢复尝试腾讯；多周期 K 线与不复权日线同样统一为「腾讯主源 → 新浪冷备」。
   - 后端内置轻量内存发布订阅广播器（`app/sse.py`）与 `GET /api/stream`（25s 心跳 + 慢客户端非阻塞丢弃旧快照保护），每轮采集完成后主动推送 `snapshot`，产生新告警即时推送 `alert` 触发前端 Toast；断连超阈值自动降级 TanStack Query 轮询并在恢复后重新接管。
2. **国家队指纹识别引擎（双向 + 共振分级）**
   - 自动沉淀每只 ETF 过去 10 个交易日**分分钟成交额基线**，计算动态分时量比，开盘前 5 分钟自动降敏过滤集合竞价杂音。
   - 综合短窗价格动量、短时量比、绝对成交额、内外盘主动买卖差、五档托压单与**相对跟踪指数溢价**，双向识别 **护盘扫货（红卡）** 与 **派发降温（绿卡）**。
   - 3 分钟窗口内同指数多只 ETF（如沪深 300 四大金刚 `510300`/`510310`/`510330`/`159919`）同步同向爆量时自动升级为 **强共振告警**。
3. **两段式盘后复盘与官方份额实锤**
   - `15:10` 收盘量价快报 + `20:30` 晚间预同步 + 次日 `08:45` 直连**上交所官方 JSON** 与**深交所官方全量表**计算真实净申赎金额（亿元）。
4. **独立路由看盘看板与多周期前复权 K 线**
   - 四个独立顶层路由（`/` 实时看盘、`/shares` 官方份额复盘、`/alerts` 异动回放、`/settings` 系统配置），支持直达刷新无 404，实时页分组筛选、图表周期、日K副图模式与大图弹窗标的同步体现在 URL 查询参数中。
   - **独立双窗格分时墙**：上窗格呈现价格线 + 日内均价黄线（VWAP）+ 昨收基准线，下窗格独立展示红绿成交额柱（≥3x 金色爆量高亮）+ 10 日同时段基线虚线，十字准星上下联动。
   - **多周期前复权 K 线**：支持全墙与大图弹窗一键联动切换 **`分时 / 5分 / 15分 / 60分 / 日K / 周K`**（含 `MA5/10/20/60` 均线）；`日K` 模式下支持将下方副图一键切换为 **「交易所官方每日净申赎资金柱（亿元）」**；大图弹窗支持鼠标滚轮与底部滑块自由缩放区间。

## 详细设计文档

完整产品方案、架构设计与使用手册见仓库 [`docs/`](./docs/00-项目总览与目录导航.md) 目录：
- [00 · 项目总览与目录导航](./docs/00-项目总览与目录导航.md)
- [01 · 产品设计方案](./docs/01-产品设计方案.md)
- [02 · 技术架构设计方案](./docs/02-技术架构设计方案.md)
- [03 · 部署与使用运维手册](./docs/03-部署与使用运维手册.md)

## 快速部署（Docker Compose）

```bash
cp .env.example .env
# 可在 .env 预填飞书应用凭证，也可启动后直接在 Web 看板「系统配置」页面配置
docker compose up -d --build
```

启动后访问：`http://127.0.0.1:8765`（升级构建自动保留现有 `etf_sentinel_data` SQLite 数据卷，零迁移、零历史数据丢失）。

## 本地开发与测试

```bash
# 1. 同步 Python 依赖（由 pyproject.toml 与 uv.lock 锁定）
uv sync

# 2. 启动后端 (端口 8765)
uv run uvicorn app.main:app --reload --port 8765

# 3. 启动前端 TanStack Start 开发服 (端口 5173，已自动代理 /api -> 8765)
cd web
pnpm install
pnpm run dev

# 4. 生产构建前端并同步至后端静态目录 (app/static_dist)
cd web && pnpm run build:sync

# 5. 运行后端全量测试
uv run pytest -v
```

## 后续扩展 A 股另类数据（`akshare` 入口）

后端已完成 `uv` 标准化依赖管理与锁文件治理，后续扩展龙虎榜、概念热榜、涨停梯队、可转债等另类数据时可直接按需引入：

```bash
# 1. 添加数据生态依赖并自动更新 pyproject.toml / uv.lock
uv add akshare

# 2. 在 app/fetchers/ 新增采集模块并在 app/main.py 注册 API 端点
# 3. 在 web/src/routes/ 新增独立文件路由，TanStack Router 自动生成路由树并接入导航
```
