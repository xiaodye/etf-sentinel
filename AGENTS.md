## Git workflow

Start every change on a new branch off up-to-date `main`, open a pull request to `main`, and merge through the PR. Never edit or commit directly on `main` — every push to `main` automatically deploys to the Mac Mini production container via `.github/workflows/ci-cd.yml`.

- **Chinese PR description**: Write every PR body in Chinese with three explicit sections: **改了什么**, **为什么改**, and **怎么验证**.
- **Specs & issues tracking**: Feature specs and numbered issues live under `.scratch/<feature-slug>/` and are committed to git; keep each file's `Status:` and checkboxes updated as work lands.

## Verification

Before opening or updating a PR, pass the same gates CI runs:

- **Backend**: `uv run pytest -q` (always run via `uv`).
- **Frontend** (required whenever `web/` or `/api/*` / SSE contracts change): `cd web && pnpm run build` (runs Vite client/SSR build and `tsc --noEmit`). Production serves static assets and proxies `/api/*` via the Nginx `web` container (`web/Dockerfile` + `web/nginx.conf`); local development uses Vite dev proxy (`web/vite.config.ts`) or `docker compose up -d --build`.

## Domain & architecture invariants

- **Dual-track decoupling**: Keep Track 1 (national-team fingerprint, `NT:` cooldowns) and Track 2 (fast price-spike radar, `RADAR:` cooldowns) isolated in semantics, cooldown keys, and the 4 independent Feishu push switches.
- **Quote source & degradation semantics**: Tencent is the primary real-time ETF source (real IOPV, VWAP, outer/inner volume); Sina is the cold backup (`index_proxy` fallback, missing outer/inner volume). When outer/inner volume is absent, record `0` for that minute's flow estimate and set `est_flow_partial = True` instead of guessing direction.
- **Auxiliary futures isolation**: Sina index-futures polling (`IF0`/`IH0`/`IC0`/`IM0`) runs on independent short timeouts; failures degrade to info-level `futures_unavailable` and leave primary ETF polling and `HEALTH` alerts unaffected.
- **Non-destructive SQLite upgrades**: Production state lives in `data/sentinel.db` on the Mac Mini. Add schema columns/tables idempotently and migrate legacy watchlist or config rows in place while preserving user overrides.
- **A-share conventions**: Red = inflow/up (`BUY`), green = outflow/down (`SELL`), timezone `Asia/Shanghai` (`app/calendar_cn.py` governs trading sessions), and all user-facing UI and Feishu Card 2.0 copy is in Chinese.

## Context pointers

- **Issue tracker** (local markdown files under `.scratch/<feature-slug>/`): read `docs/agents/issue-tracker.md` when creating, fetching, updating, or wayfinding specs and numbered tickets.
- **Domain docs** (single-context layout: `GLOSSARY.md` and `docs/adr/` at repo root): read `docs/agents/domain.md` when exploring domain vocabulary, naming concepts, or checking/reopening ADRs.
- **Monitoring rules & watchlist reference**: read `docs/monitoring-rules.md` and `docs/watchlist-etfs.md` when changing detection scoring, thresholds, or default watchlist definitions.
- **Deployment & CI/CD**: inspect `.github/workflows/ci-cd.yml`, `Dockerfile`, `web/Dockerfile`, `web/nginx.conf`, `docker-compose.yml`, and `scripts/deploy-mac-mini.sh` directly when changing CI/CD or container deployment.
