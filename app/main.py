from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.calendar_cn import latest_completed_trading_day, market_status_label, now_cn
from app.config import BENCHMARK_INDICES, settings
from app.db import db
from app.fetchers.klines import PERIOD_TO_KLT, fetch_klines_batch, fetch_single_kline_series
from app.fetchers.shares import sync_official_shares
from app.models import WatchlistItem
from app.scheduler import SentinelService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("etf-sentinel")

service = SentinelService(db)
DIST_DIR = Path(__file__).parent / "static_dist"
LEGACY_STATIC_DIR = Path(__file__).parent / "static"
SSE_HEARTBEAT_SECONDS = 25.0


def _resolve_web_root() -> Path:
    return DIST_DIR if (DIST_DIR / "index.html").exists() else LEGACY_STATIC_DIR


def _serve_spa_index() -> FileResponse:
    index_file = _resolve_web_root() / "index.html"
    if not index_file.is_file():
        raise HTTPException(status_code=404, detail="Frontend build not found")
    return FileResponse(index_file, headers={"Cache-Control": "no-cache, must-revalidate"})


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await service.start()
    if settings.auto_backfill_on_startup:
        asyncio.create_task(service.run_startup_backfill())
    yield
    await service.stop()


app = FastAPI(title="A股国家队宽基 ETF 监控系统 (ETF Sentinel)", lifespan=lifespan)
if LEGACY_STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(LEGACY_STATIC_DIR)), name="static")


@app.middleware("http")
async def disable_static_stale_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


@app.get("/")
async def index() -> FileResponse:
    return _serve_spa_index()


@app.get("/favicon.svg")
async def favicon_svg() -> FileResponse:
    p = _resolve_web_root() / "favicon.svg"
    if not p.exists():
        raise HTTPException(status_code=404, detail="favicon not found")
    return FileResponse(p, media_type="image/svg+xml")


@app.get("/favicon.ico")
async def favicon_ico() -> FileResponse:
    p = _resolve_web_root() / "favicon.svg"
    if not p.exists():
        raise HTTPException(status_code=404, detail="favicon not found")
    return FileResponse(p, media_type="image/svg+xml")


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "now": now_cn().strftime("%Y-%m-%d %H:%M:%S"),
        "market_status": market_status_label(),
        "source": service.detector.latest_source,
        "last_poll_at": service.detector.last_poll_at,
        "consecutive_errors": service.detector.consecutive_errors,
        "feishu_configured": service.notifier.is_configured(),
        "backfill_status": service.backfill_status,
        "muted": service.detector.is_muted(),
        "mute_state": db.get_config("mute_state", {}),
    }


@app.get("/api/live")
async def get_live(refresh: bool = False) -> dict[str, Any]:
    if refresh or not service.detector.latest_quotes:
        try:
            await service.refresh_snapshot_now(evaluate_alerts=False)
        except Exception as e:
            logger.warning("Manual live refresh failed: %s", e)

    return service.build_live_snapshot()


@app.get("/api/stream")
async def stream_events(request: Request) -> StreamingResponse:
    initial_snapshot = (
        service.build_live_snapshot() if service.detector.latest_quotes else None
    )
    return StreamingResponse(
        service.broadcaster.stream_events(
            request,
            initial_snapshot=initial_snapshot,
            heartbeat_seconds=SSE_HEARTBEAT_SECONDS,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _build_intraday_series(code: str, trade_date: str | None = None) -> dict[str, Any]:
    td = trade_date or db.get_latest_minute_date(code) or latest_completed_trading_day()
    bars = db.get_intraday_bars(code, td)
    thresholds = db.get_thresholds()
    baseline_map = db.get_minute_baseline_map(
        code, exclude_date=td, lookback_days=int(thresholds.get("baseline_days", 10))
    )

    # 若正在盘中且存在尚未切分钟落盘的当前分钟增量，实时合并到尾部
    today_str = now_cn().strftime("%Y-%m-%d")
    acc = service.detector._minute_acc.get(code)
    if td == today_str and acc and acc.get("close", 0) > 0:
        live_hhmm = acc["hhmm"]
        live_amt = max(0.0, float(acc.get("last_amount", 0.0)) - float(acc.get("start_amount", 0.0)))
        live_vol = max(0.0, float(acc.get("last_volume", 0.0)) - float(acc.get("start_volume", 0.0)))
        live_row = {
            "hhmm": live_hhmm,
            "close_price": float(acc["close"]),
            "volume": live_vol,
            "amount": live_amt,
        }
        if bars and bars[-1]["hhmm"] == live_hhmm:
            bars[-1] = {**bars[-1], **live_row}
        elif not bars or live_hhmm > bars[-1]["hhmm"]:
            bars.append(live_row)

    # 匹配昨收价，供分时图画红绿分界参考线
    quote_map = {q.code: q for q in service.detector.latest_quotes}
    q = quote_map.get(code)
    pre_close = float(q.pre_close) if (q and q.pre_close > 0) else (float(bars[0]["close_price"]) if bars else 0.0)

    series = []
    cum_amt = 0.0
    cum_vol = 0.0
    prev_p = pre_close
    for b in bars:
        hhmm = b["hhmm"]
        price = float(b["close_price"] or 0.0)
        amt_yuan = float(b.get("amount") or 0.0)
        vol_shares = float(b.get("volume") or 0.0)
        if amt_yuan > 0 and vol_shares > 0:
            cum_amt += amt_yuan
            cum_vol += vol_shares
        vwap = round(cum_amt / cum_vol, 4) if cum_vol > 0 else round(price, 4)

        amt_wan = round(amt_yuan / 10000.0, 2)
        base_wan = round(float(baseline_map.get(hhmm, 0.0)) / 10000.0, 2)
        ratio = round(amt_wan / base_wan, 2) if base_wan > 1 else 0.0
        bar_dir = 1 if price >= prev_p else -1
        if price > 0:
            prev_p = price
        series.append(
            {
                "hhmm": hhmm,
                "price": price,
                "vwap": vwap,
                "amount_wan": amt_wan,
                "baseline_wan": base_wan,
                "vol_ratio": ratio,
                "dir": bar_dir,
            }
        )
    return {"code": code, "trade_date": td, "pre_close": pre_close, "bars": series}


@app.get("/api/intraday/{code}")
async def get_intraday_chart(code: str, trade_date: str | None = None) -> dict[str, Any]:
    return _build_intraday_series(code, trade_date)


@app.get("/api/intraday-batch")
async def get_intraday_batch(trade_date: str | None = None) -> dict[str, Any]:
    """一次请求返回所有启用 ETF 的分时走势（含 VWAP 均价线）与基线数据"""
    wl = [w for w in service.get_watchlist_models() if w.enabled]
    items = {w.code: _build_intraday_series(w.code, trade_date) for w in wl}
    return {"items": items}


@app.get("/api/klines-batch")
async def get_klines_batch_api(period: str = "1d", limit: int = 160) -> dict[str, Any]:
    if period not in PERIOD_TO_KLT:
        raise HTTPException(status_code=400, detail=f"不支持的 K 线周期: {period}")
    lim = min(260, max(60, limit))
    wl = service.get_watchlist_models()
    items = await fetch_klines_batch(
        db, wl, period=period, limit=lim, client=service.get_http_client()
    )
    return {"period": period, "items": items}


@app.get("/api/klines/{code}")
async def get_single_kline_api(code: str, period: str = "1d", limit: int = 180) -> dict[str, Any]:
    if period not in PERIOD_TO_KLT:
        raise HTTPException(status_code=400, detail=f"不支持的 K 线周期: {period}")
    wl_map = {w.code: w for w in service.get_watchlist_models()}
    item = wl_map.get(code)
    if not item:
        exchange = "SH" if code.startswith(("5", "6")) else "SZ"
        item = WatchlistItem(code=code, name=code, exchange=exchange)  # type: ignore[arg-type]

    flow_map: dict[str, float] = {}
    if period == "1d":
        for row in db.get_daily_shares_history(days=max(limit, 90)):
            if row["code"] == code and row.get("est_net_flow_yi") is not None:
                flow_map[row["trade_date"]] = float(row["est_net_flow_yi"])

    try:
        bars = await fetch_single_kline_series(
            service.get_http_client(),
            item,
            period=period,
            limit=min(300, max(60, limit)),
            share_flow_map=flow_map,
        )
    except Exception as e:
        logger.warning("Fetch single kline failed for %s (%s): %s", code, period, e)
        bars = []
    return {"code": code, "period": period, "bars": bars}


@app.get("/api/shares/history")
async def get_shares_history(days: int = 35) -> dict[str, Any]:
    all_rows = db.get_daily_shares_history(days=days + 2)
    anchor_date = db.get_anchor_share_date()
    sse_latest_date = db.get_latest_share_date("SH")
    szse_latest_date = db.get_latest_share_date("SZ")
    rows = [r for r in all_rows if not anchor_date or r["trade_date"] <= anchor_date]
    distinct_dates = sorted({r["trade_date"] for r in rows})
    if len(distinct_dates) > days:
        keep_dates = set(distinct_dates[-days:])
        rows = [r for r in rows if r["trade_date"] in keep_dates]

    hs300 = db.get_benchmark_history("000300", days=days + 10)
    hs300_map = {b["trade_date"]: b for b in hs300}

    # 按日期聚合每日总净申赎（仅汇总有效非空行）与跨日缺口桥接累计净流
    by_date: dict[str, dict[str, Any]] = {}
    day_cum_delta: dict[str, float] = {}
    last_window_shares: dict[str, float] = {}

    for r in rows:
        d = r["trade_date"]
        code = r["code"]
        item = by_date.setdefault(
            d,
            {
                "trade_date": d,
                "total_net_flow_yi": 0.0,
                "total_turnover_yi": 0.0,
                "valid_count": 0,
                "gap_count": 0,
                "groups": {},
                "hs300_close": (hs300_map.get(d) or {}).get("close_price"),
                "hs300_pct": (hs300_map.get(d) or {}).get("pct_chg"),
            },
        )
        to = float(r.get("turnover_yi") or 0.0)
        item["total_turnover_yi"] = round(item["total_turnover_yi"] + to, 2)
        cur_shares = float(r.get("total_shares_wan") or 0.0)
        close_p = float(r.get("close_price") or 0.0)
        raw_net = r.get("est_net_flow_yi")
        status = r.get("delta_status")

        if raw_net is not None:
            net = float(raw_net)
            grp = r["index_group"]
            item["total_net_flow_yi"] = round(item["total_net_flow_yi"] + net, 2)
            item["valid_count"] += 1
            item["groups"][grp] = round(item["groups"].get(grp, 0.0) + net, 2)
            if code in last_window_shares:
                day_cum_delta[d] = round(day_cum_delta.get(d, 0.0) + net, 2)
        else:
            if status == "gap":
                item["gap_count"] += 1
                if code in last_window_shares and cur_shares > 0 and close_p > 0:
                    bridged_yi = round(
                        (cur_shares - last_window_shares[code]) * close_p / 10000.0, 2
                    )
                    day_cum_delta[d] = round(day_cum_delta.get(d, 0.0) + bridged_yi, 2)

        if cur_shares > 0:
            last_window_shares[code] = cur_shares

    daily = []
    cum = 0.0
    for k in sorted(by_date.keys()):
        d_item = by_date[k]
        if d_item["valid_count"] == 0:
            d_item["total_net_flow_yi"] = None
        cum = round(cum + day_cum_delta.get(k, 0.0), 2)
        d_item["cumulative_flow_yi"] = cum
        daily.append(d_item)

    latest_date = daily[-1]["trade_date"] if daily else None
    latest_rows = [r for r in rows if r["trade_date"] == latest_date] if latest_date else []
    present_latest = {r["code"] for r in latest_rows}
    missing_latest_items = (
        [
            {
                "code": w.code,
                "name": w.name,
                "exchange": w.exchange,
                "index_group": w.index_group,
            }
            for w in service.get_watchlist_models()
            if w.enabled and w.code not in present_latest
        ]
        if latest_date
        else []
    )

    return {
        "latest_date": latest_date,
        "sse_latest_date": sse_latest_date,
        "szse_latest_date": szse_latest_date,
        "daily": daily,
        "latest_breakdown": latest_rows,
        "missing_latest_items": missing_latest_items,
        "last_sync": service.last_share_sync,
    }


@app.post("/api/shares/sync")
async def trigger_share_sync(backfill_days: int = 5) -> dict[str, Any]:
    wl = service.get_watchlist_models()
    res = await sync_official_shares(
        db,
        wl,
        backfill_days=min(30, max(0, backfill_days)),
        client=service.get_http_client(),
    )
    service.last_share_sync = res
    return {"ok": True, **res}


@app.get("/api/alerts")
async def list_alerts(limit: int = 100, level: str | None = None, trade_date: str | None = None) -> dict[str, Any]:
    alerts = db.get_alerts(limit=limit, trade_date=trade_date, level=level)
    enabled_codes = {w.code for w in service.get_watchlist_models() if w.enabled}
    # 附加对应交易日的官方净申赎实锤数据（仅汇总有效非空行，并标注是否存在部分缺失）
    share_cache: dict[str, tuple[float | None, bool]] = {}
    for a in alerts:
        td = a["trade_date"]
        if td not in share_cache:
            s_rows = db.get_shares_for_date(td)
            ok_rows = [r for r in s_rows if r.get("est_net_flow_yi") is not None]
            if not ok_rows:
                share_cache[td] = (None, False)
            else:
                day_sum = round(sum(float(r["est_net_flow_yi"]) for r in ok_rows), 2)
                ok_codes = {r["code"] for r in ok_rows}
                is_partial = bool(enabled_codes - ok_codes)
                share_cache[td] = (day_sum, is_partial)
        flow_val, is_partial = share_cache[td]
        a["official_day_flow_yi"] = flow_val
        a["official_day_flow_partial"] = is_partial
    return {"alerts": alerts}


@app.get("/api/config")
async def get_all_config() -> dict[str, Any]:
    fcfg = db.get_feishu_config()
    secret = fcfg.get("app_secret", "")
    masked = f"{secret[:4]}****{secret[-4:]}" if len(secret) >= 8 else ("已配置" if secret else "")
    return {
        "watchlist": db.get_watchlist(),
        "thresholds": db.get_thresholds(),
        "feishu": {
            "app_id": fcfg.get("app_id", ""),
            "app_secret_masked": masked,
            "has_secret": bool(secret),
            "receive_id": fcfg.get("receive_id", ""),
            "receive_id_type": fcfg.get("receive_id_type", "open_id"),
        },
        "benchmark_groups": list(BENCHMARK_INDICES.keys()),
    }


@app.put("/api/config/thresholds")
async def update_thresholds(payload: dict[str, Any]) -> dict[str, Any]:
    cur = db.get_thresholds()
    cur.update(payload)
    db.set_config("thresholds", cur)
    return {"ok": True, "thresholds": cur}


@app.put("/api/config/watchlist")
async def update_watchlist(items: list[WatchlistItem]) -> dict[str, Any]:
    if not items:
        raise HTTPException(status_code=400, detail="监控标的池不能为空")
    raw = [i.model_dump() for i in items]
    db.set_config("watchlist", raw)
    service.detector.invalidate_baselines()
    return {"ok": True, "count": len(raw)}


class FeishuConfigPayload(BaseModel):
    app_id: str
    app_secret: str | None = None
    receive_id: str
    receive_id_type: str = "open_id"


@app.put("/api/config/feishu")
async def update_feishu_config(payload: FeishuConfigPayload) -> dict[str, Any]:
    cur = db.get_feishu_config()
    new_cfg = {
        "app_id": payload.app_id.strip(),
        # 若前端未修改密钥（留空），保留原有密钥
        "app_secret": payload.app_secret.strip() if payload.app_secret else cur.get("app_secret", ""),
        "receive_id": payload.receive_id.strip(),
        "receive_id_type": payload.receive_id_type.strip() or "open_id",
    }
    db.set_config("feishu", new_cfg)
    return {"ok": True, "configured": service.notifier.is_configured()}


class MutePayload(BaseModel):
    minutes: int | None = None


@app.post("/api/mute")
async def set_mute(payload: MutePayload) -> dict[str, Any]:
    state = service.set_mute(payload.minutes)
    return {"ok": True, "muted": service.detector.is_muted(), "mute_state": state}


@app.post("/api/feishu/test")
async def test_feishu() -> dict[str, Any]:
    ok, err = await service.notifier.send_test_card()
    return {"ok": ok, "error": err}


@app.post("/api/reports/close")
async def trigger_close_report() -> dict[str, Any]:
    return await service.job_close_report(force=True)


@app.post("/api/reports/preopen")
async def trigger_preopen_report() -> dict[str, Any]:
    return await service.job_preopen_share_report(force=True)


@app.get("/{full_path:path}", include_in_schema=False)
async def spa_fallback(full_path: str) -> FileResponse:
    if full_path == "api" or full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Not Found")

    web_root = _resolve_web_root().resolve()
    candidate = (web_root / full_path).resolve()
    try:
        candidate.relative_to(web_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Not Found") from exc

    if candidate.is_file():
        headers = (
            {"Cache-Control": "public, max-age=31536000, immutable"}
            if full_path.startswith("assets/")
            else {"Cache-Control": "no-cache, must-revalidate"}
        )
        return FileResponse(candidate, headers=headers)

    if full_path.startswith(("assets/", "static/")):
        raise HTTPException(status_code=404, detail="Asset not found")

    return _serve_spa_index()
