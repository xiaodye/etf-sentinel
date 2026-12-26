# 03: Nginx + Docker Compose 双容器前后端分离与纯 API 后端清理

**What to build:** 将生产部署架构从 Python 单容器直出重构为 Docker Compose 双容器分离架构——`web` 容器基于 Node 构建前端 SPA 并由 Nginx 托管静态资源（gzip 压缩、带哈希静态资源不可变长缓存、首页防缓存与 SPA 路由回退）及反向代理 `/api/` 与无缓冲长连接 SSE `/api/stream`，对外保持映射 `${WEB_PORT:-8765}:80`；`api` 容器精简为纯 Python/uv 单进程内网服务，继续挂载既有生产数据卷 `etf_sentinel_data:/app/data` 确保 SQLite 无损延续；彻底清理 FastAPI 侧静态托管与 SPA 兜底路由及本地静态同步脚本，补齐纯 API 契约测试、更新 Mac Mini 自动部署健康检查脚本与项目文档，并完成双容器端到端验证。

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] 后端容器镜像精简为纯 Python + `uv` 单进程运行时（不含 Node 构建阶段及前端静态产物），仅向 Compose 内网暴露服务端口，不向宿主机直接暴露端口；Compose 编排继续挂载原有 `etf_sentinel_data:/app/data` 命名卷，确保生产 SQLite 数据无损保留。
- [ ] 新增前端多阶段 Nginx 镜像与定制 Nginx 配置，对外映射 `${WEB_PORT:-8765}:80`：启用 gzip、为哈希静态资源目录设置长期不可变缓存且缺失资源返回 404、为 SPA 路由回退首页并设置 `no-cache` 响应头。
- [ ] Nginx 正确反向代理 `/api/` 至后端容器，并为 `/api/stream` 单独关闭代理缓冲与缓存、启用 HTTP/1.1 长连接与长读取超时，确保 SSE 实时快照与告警推送无缓冲低延迟抵达浏览器。
- [ ] FastAPI 应用入口彻底移除静态文件挂载、静态缓存中间件、根路径与图标静态路由及 SPA 回退路由，成为纯粹的 `/api/*` 服务；前端包脚本移除过时的本地静态同步命令；后端测试替换旧 SPA 回退单测为纯 API 契约测试（验证 `/api/health` 完好且非 `/api/*` 路径返回 404），`uv run pytest -q` 全量通过。
- [ ] Mac Mini 部署脚本升级为 `docker compose up -d --build --remove-orphans`，通过 Nginx 入口同时验证 `/`（返回 200 HTML）与 `/api/health`（返回健康 JSON），失败时输出双容器状态与日志；仓库文档同步更新为双容器架构与前端代理开发说明。
- [ ] 通过本地 `docker compose up -d --build` 完成端到端集成验收：SPA 刷新、静态资源缓存与 404、`/api/health`、`/api/stream` 实时流以及容器重建后数据卷持久化全部验证通过。
