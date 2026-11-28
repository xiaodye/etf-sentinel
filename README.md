# ETF Sentinel · A 股国家队宽基 ETF 流向与大单共振监控

面向 A 股投资者的零成本宽基 ETF 盘中实时异动监控与盘后交易所官方份额实锤系统。

## 技术栈

- **前端 (`web/`)**：Vite 6 + React 18 + TypeScript + HeroUI (`@heroui/react`) + Tailwind CSS + Apache ECharts + Lucide Icons
- **后端 (`app/`)**：Python 3.11 + FastAPI + APScheduler + httpx + SQLite (WAL 模式)
- **部署**：Docker 多阶段构建（单容器同时承载 FastAPI 接口、后台调度器与编译后的 SPA 前端）

## 核心特性

1. **多源免费行情融合与主备容错**
   - 盘中每 6 秒批量拉取 **东方财富**（含主力/超大单资金流 + 8 大基准指数）与 **腾讯**（五档委买/委卖挂单金额 + 内外盘主动成交），故障时自动切换 **新浪** 兜底；连续断流超 2 分钟推送健康告警。
2. **国家队指纹识别引擎（双向 + 共振分级）**
   - 自动沉淀每只 ETF 过去 10 个交易日**分分钟成交额基线**，计算动态分时量比，开盘前 5 分钟自动降敏过滤集合竞价杂音。
   - 综合短时量比、绝对成交额、主力流向、五档托压单与**相对跟踪指数溢价**，双向识别 **护盘扫货（红卡）** 与 **派发降温（绿卡）**。
   - 3 分钟窗口内同指数多只 ETF（如沪深 300 四大金刚 `510300`/`510310`/`510330`/`159919`）同步同向爆量时自动升级为 **强共振告警**。
3. **两段式盘后复盘与官方份额实锤**
   - `15:10` 收盘量价快报 + `20:30` 晚间预同步 + 次日 `08:45` 直连**上交所官方 JSON** 与**深交所官方全量表**计算真实净申赎金额（亿元）。
4. **工程化实时盯盘看板**
   - 同屏展示全部宽基 **实时分时走势网格墙**（含昨收基准线、≥3x 爆量红柱、10 日同时段基线虚线）、分组共振热力条、30 日官方份额叠加沪深 300 走势图、告警时间线与热生效参数/飞书配置中心。

## 快速部署（Docker Compose）

```bash
cp .env.example .env
# 可在 .env 预填飞书应用凭证，也可启动后直接在 Web 看板「阈值与飞书配置」页面配置
docker compose up -d --build
```

启动后访问：`http://127.0.0.1:8765`

## 本地前后端分离开发

```bash
# 1. 启动后端 (端口 8765)
uv run --python 3.11 --with-requirements requirements.txt uvicorn app.main:app --reload --port 8765

# 2. 启动前端 Vite 开发服务器 (端口 5173，已自动代理 /api -> 8765)
cd web
npm install
npm run dev

# 3. 运行单元测试
uv run --python 3.11 --with-requirements requirements.txt python -m pytest -v
```
