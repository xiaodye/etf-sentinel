# 05: 多阶段 Docker 适配、端到端验收与文档同步

**What to build:** 收口发布与运维链路，确保本地开发与 Mac Mini Docker 容器两种运行方式开箱即用。更新多阶段容器构建定义（Node 构建 TanStack Start 静态产物 → Python + `uv` 精简运行时托管 SPA）与 Compose 编排，完成全量后端 pytest、前端零 TypeScript 错误构建与容器实测验证，并同步更新项目 README 与架构运维文档，明确后续按需接入 `akshare` 的扩展方式。

**Blocked by:** 03: 多周期前复权 K 线联动与官方份额复盘页; 04: 异动回放页与在线系统配置中心

**Status:** ready-for-agent

- [ ] 多阶段容器构建升级为使用 `uv` 安装锁定依赖并打包 TanStack Start SPA 静态产物至后端静态目录，保持端口 `8765`、环境变量与 `./data` 卷挂载完全兼容旧版。
- [ ] 全量后端 pytest（含既有 4 组检测/均线单测、并发采集与降级测试、SSE 推送测试及 SPA 回退测试）全部通过，前端 TypeScript 严格检查与生产静态构建零错误通过。
- [ ] 实测 `docker compose up -d --build` 启动后，浏览器验证全部 4 个路由直达刷新、SSE 实时更新与断线降级、多周期图表与官方净申赎副图、静音控制及配置保存均工作正常，且挂载已有 `data/sentinel.db` 历史数据零丢失。
- [ ] 同步更新项目 README 与架构/运维文档，准确反映 `uv` 开发与运行命令、并发采集与 SSE 架构、TanStack Start + HeroUI v3 前端栈以及后续按需引入 `akshare` 扩展另类数据的规范入口。
