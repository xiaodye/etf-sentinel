# 03 · CI / CD 自动部署配置指南（GitHub Actions + Tailscale → Mac Mini）

## 1. 工作流概览

仓库根目录的 `.github/workflows/ci-cd.yml` 统一编排持续集成与自动部署：

- **CI（PR 到 `main` 与每次 `push: main` 自动触发）**：
  - `backend`：在 `ubuntu-latest` 上使用 `uv sync --frozen` + `uv run pytest -q` 运行全部后端测试；
  - `frontend`：在 `ubuntu-latest` 上使用 Node 22 + pnpm 执行 `pnpm install --frozen-lockfile` + `pnpm run build`（含 `vite build`、`tsc --noEmit` 与 SPA 预渲染）。
- **CD（仅 `push: main` 或手动 `workflow_dispatch` 且 CI 全绿后触发）**：
  - 通过 `tailscale/github-action@v3` 使用 OAuth 临时节点加入 Tailscale 内网（执行完毕自动销毁，不在公开仓库暴露自托管 Runner）；
  - 使用独立部署 SSH Key 连接 Mac Mini，拉取最新 `origin/main` 并执行 `scripts/deploy-mac-mini.sh`（`docker compose up -d --build` + `/api/health` 健康验收，超时打印容器日志并失败告警）；
  - `deploy` 作业启用 `concurrency: { group: deploy-mac-mini, cancel-in-progress: false }`，连续合并多个 PR 时自动排队不互踩。

---

## 2. GitHub Repository Secrets 清单

位置：GitHub 仓库 `Settings → Secrets and variables → Actions → Repository secrets`：

| Secret 名称 | 说明 | 示例 / 来源 |
| :--- | :--- | :--- |
| `TS_OAUTH_CLIENT_ID` | Tailscale OAuth Client ID | Tailscale 后台生成（需授予 `Devices Core: Write` + `tag:ci`） |
| `TS_OAUTH_SECRET` | Tailscale OAuth Client Secret | Tailscale 后台生成 |
| `MAC_MINI_HOST` | Mac Mini 的 Tailscale IP | `100.100.1.88` |
| `MAC_MINI_USER` | Mac Mini SSH 登录用户名 | `lansen` |
| `MAC_MINI_DEPLOY_DIR` | Mac Mini 上的仓库绝对路径 | `/Users/lansen/Desktop/code/etf-sentinel` |
| `MAC_MINI_SSH_KEY` | 专用于 CD 的 ed25519 SSH 私钥 | 公钥已写入 Mac Mini `~/.ssh/authorized_keys` |
| `MAC_MINI_SSH_KNOWN_HOSTS` | Mac Mini 的 SSH ed25519 主机指纹 | `ssh-keyscan -t ed25519 100.100.1.88` 输出 |

---

## 3. Tailscale 一次性配置步骤

1. 打开 [Tailscale Access Controls (ACL)](https://login.tailscale.com/admin/acls/file)，确保 `tagOwners` 中存在 `tag:ci`（允许 CI 临时节点仅访问目标端口）：
   ```json
   "tagOwners": {
     "tag:ci": ["autogroup:admin"]
   }
   ```
   （若你的 ACL 未限制默认 `action: accept`，加完 `tagOwners` 即可；若使用了严格 ACL，再额外允许 `src: ["tag:ci"]` 访问 `dst: ["100.100.1.88:22"]`。）
2. 打开 [Tailscale OAuth Clients](https://login.tailscale.com/admin/settings/oauth)，点击 **Generate OAuth client**：
   - 勾选 **Devices → Core → Write**，并在 Tags 中绑定 **`tag:ci`**；
   - 复制生成的 Client ID 与 Client Secret。
3. 将两个值写入 GitHub Secrets（网页填写或本机终端执行）：
   ```bash
   gh secret set TS_OAUTH_CLIENT_ID
   gh secret set TS_OAUTH_SECRET
   ```
4. 之后每次将 PR 合并到 `main`，GitHub Actions 会自动跑完 CI 并完成 Mac Mini 的容器构建与健康验收。
