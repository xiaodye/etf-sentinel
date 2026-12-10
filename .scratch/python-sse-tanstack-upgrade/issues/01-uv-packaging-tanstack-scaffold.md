# 01: `uv` 工程化底座与 TanStack Start + HeroUI v3 骨架（Tracer Bullet）

**What to build:** 将现有 Python 后端迁移至 `uv` 标准依赖与锁文件管理（100% 兼容现有 SQLite 数据库与既有单元测试），同时将前端切换为 TanStack Start（SPA 静态模式）+ TanStack Query + React 19 + Tailwind CSS v4 + HeroUI v3（零 Framer Motion）骨架；后端新增 SPA History Fallback 托管编译后的静态产物。用户启动服务并打开浏览器后，即可看到顶部导航栏、与健康接口实时联动的市场状态徽章、四个独立路由入口以及可记忆的深色/浅色/跟随系统主题切换，且刷新任意路由不 404。

**Blocked by:** None (can start immediately)

**Status:** merged

- [x] Python 后端完成 `uv` 项目配置与锁文件初始化，通过 `uv run` 可直接启动服务并运行既有全部单元测试全绿，现有 SQLite 数据库表结构与数据零改动无缝兼容。
- [x] 后端对非 `/api/*` 与非静态资源路径提供 SPA History Fallback（返回前端入口页并携带禁用缓存头），并配套 HTTP 集成测试验证访问子路由直接刷新不返回 404。
- [x] 前端完成 TanStack Start（SPA 静态模式）+ TanStack Router + TanStack Query + React 19 + Tailwind CSS v4 + HeroUI v3（彻底移除 Framer Motion 与全局 Provider）初始化，生产构建输出纯静态文件且本地开发模式正确代理 `/api`。
- [x] 浏览器打开首页可看到基于 HeroUI v3 的顶部导航栏、四个路由切换入口（实时看盘、官方份额、异动回放、系统配置）、与 `/api/health` 联动的市场状态/数据源/回填状态展示，以及持久化记忆的深色/浅色/跟随系统主题切换。
