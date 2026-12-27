from __future__ import annotations

import json
import sqlite3
import statistics
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any, Iterator

from app.calendar_cn import previous_trading_day
from app.config import (
    DEFAULT_THRESHOLDS,
    DEFAULT_WATCHLIST,
    DEFAULT_WATCHLIST_ROLES,
    LEGACY_DEFAULT_WATCHLIST_CODES,
    settings,
)
from app.models import estimate_net_flow_yi


class Database:
    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path or settings.db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS app_config (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS minute_bars (
                    code TEXT NOT NULL,
                    trade_date TEXT NOT NULL,
                    hhmm TEXT NOT NULL,
                    open_price REAL DEFAULT 0,
                    close_price REAL DEFAULT 0,
                    high_price REAL DEFAULT 0,
                    low_price REAL DEFAULT 0,
                    volume REAL DEFAULT 0,
                    amount REAL DEFAULT 0,
                    PRIMARY KEY (code, trade_date, hhmm)
                );
                CREATE INDEX IF NOT EXISTS idx_minute_bars_lookup
                    ON minute_bars (code, hhmm, trade_date);

                CREATE TABLE IF NOT EXISTS daily_shares (
                    trade_date TEXT NOT NULL,
                    code TEXT NOT NULL,
                    name TEXT NOT NULL,
                    exchange TEXT NOT NULL,
                    index_group TEXT NOT NULL,
                    total_shares_wan REAL NOT NULL,
                    share_change_wan REAL DEFAULT 0,
                    close_price REAL DEFAULT 0,
                    pct_chg REAL DEFAULT 0,
                    turnover_yi REAL DEFAULT 0,
                    est_net_flow_yi REAL DEFAULT 0,
                    source TEXT DEFAULT '',
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (trade_date, code)
                );
                CREATE INDEX IF NOT EXISTS idx_daily_shares_date
                    ON daily_shares (trade_date DESC);

                CREATE TABLE IF NOT EXISTS daily_benchmarks (
                    trade_date TEXT NOT NULL,
                    code TEXT NOT NULL,
                    name TEXT NOT NULL,
                    close_price REAL DEFAULT 0,
                    pct_chg REAL DEFAULT 0,
                    turnover_yi REAL DEFAULT 0,
                    PRIMARY KEY (trade_date, code)
                );

                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    trade_date TEXT NOT NULL,
                    level TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    category TEXT NOT NULL,
                    index_group TEXT DEFAULT '',
                    codes_json TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    pushed INTEGER DEFAULT 0,
                    push_error TEXT DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts (ts DESC);
                CREATE INDEX IF NOT EXISTS idx_alerts_date ON alerts (trade_date DESC);

                CREATE TABLE IF NOT EXISTS daily_intraday_flow_estimates (
                    trade_date TEXT NOT NULL,
                    code TEXT NOT NULL,
                    est_intraday_net_flow_yi REAL DEFAULT 0,
                    valid_minutes INTEGER DEFAULT 0,
                    total_minutes INTEGER DEFAULT 0,
                    partial INTEGER DEFAULT 0,
                    first_hhmm TEXT DEFAULT '',
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (trade_date, code)
                );
                CREATE INDEX IF NOT EXISTS idx_intraday_flow_date
                    ON daily_intraday_flow_estimates (trade_date DESC);
                """
            )
            # 非破坏性幂等升级：为旧版 daily_intraday_flow_estimates 补齐 first_hhmm 列
            flow_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(daily_intraday_flow_estimates)").fetchall()
            }
            if "first_hhmm" not in flow_cols:
                conn.execute(
                    "ALTER TABLE daily_intraday_flow_estimates ADD COLUMN first_hhmm TEXT DEFAULT ''"
                )
            # 初始化默认配置（若不存在，或仍为未自定义过的旧版 11 只默认池则自动升级至新版 24 只国家队池）
            existing_watchlist = self._get_raw(conn, "watchlist")
            if not existing_watchlist or (
                isinstance(existing_watchlist, list)
                and tuple(str(x.get("code", "")) for x in existing_watchlist if isinstance(x, dict))
                == LEGACY_DEFAULT_WATCHLIST_CODES
            ):
                self._set_raw(conn, "watchlist", DEFAULT_WATCHLIST)
            if not self._get_raw(conn, "thresholds"):
                self._set_raw(conn, "thresholds", DEFAULT_THRESHOLDS)
            if not self._get_raw(conn, "feishu"):
                self._set_raw(
                    conn,
                    "feishu",
                    {
                        "app_id": settings.feishu_app_id,
                        "app_secret": settings.feishu_app_secret,
                        "receive_id": settings.feishu_receive_id,
                        "receive_id_type": settings.feishu_receive_id_type,
                        "web_base_url": settings.feishu_web_base_url,
                    },
                )
            if not self._get_raw(conn, "mute_state"):
                self._set_raw(conn, "mute_state", {"muted_until": None})

    @staticmethod
    def _get_raw(conn: sqlite3.Connection, key: str) -> Any:
        row = conn.execute("SELECT value FROM app_config WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else None

    @staticmethod
    def _set_raw(conn: sqlite3.Connection, key: str, value: Any) -> None:
        conn.execute(
            """
            INSERT INTO app_config (key, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=CURRENT_TIMESTAMP
            """,
            (key, json.dumps(value, ensure_ascii=False)),
        )

    # -------- Config Helpers --------
    def get_config(self, key: str, default: Any = None) -> Any:
        with self.connect() as conn:
            val = self._get_raw(conn, key)
            return default if val is None else val

    def set_config(self, key: str, value: Any) -> None:
        with self.connect() as conn:
            self._set_raw(conn, key, value)

    def get_watchlist(self) -> list[dict[str, Any]]:
        raw = self.get_config("watchlist", DEFAULT_WATCHLIST)
        if not isinstance(raw, list):
            raw = DEFAULT_WATCHLIST
        normalized: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            entry = dict(item)
            code = str(entry.get("code", ""))
            if entry.get("role") not in ("leader", "secondary"):
                entry["role"] = DEFAULT_WATCHLIST_ROLES.get(code, "leader")
            normalized.append(entry)
        return normalized

    def get_thresholds(self) -> dict[str, Any]:
        stored = self.get_config("thresholds", {})
        merged = dict(DEFAULT_THRESHOLDS)
        if isinstance(stored, dict):
            for k, v in stored.items():
                if k in DEFAULT_THRESHOLDS:
                    merged[k] = v
            # 向后兼容：若旧库显式关闭旧总开关且尚未写入新键，则继承关闭；
            # 单只静默开关（enable_nt_warn_push / enable_radar_single_push）保持 V2 高信噪比默认 False
            if "enable_nt_strong_push" not in stored and stored.get("enable_strong_push") is False:
                merged["enable_nt_strong_push"] = False
            if "enable_radar_resonance_push" not in stored and stored.get("enable_fast_push") is False:
                merged["enable_radar_resonance_push"] = False
        try:
            merged["baseline_days"] = max(5, min(30, int(merged.get("baseline_days", 15))))
        except (TypeError, ValueError):
            merged["baseline_days"] = 15
        return merged

    def get_feishu_config(self) -> dict[str, str]:
        stored = self.get_config("feishu", {})
        if "web_base_url" in stored:
            web_base_url = str(stored.get("web_base_url") or "").strip()
        else:
            web_base_url = settings.feishu_web_base_url.strip()
        # 环境变量优先补全凭证空值；web_base_url 仅在未落库时回落默认值，显式清空保存为 "" 后不再回落
        return {
            "app_id": stored.get("app_id") or settings.feishu_app_id,
            "app_secret": stored.get("app_secret") or settings.feishu_app_secret,
            "receive_id": stored.get("receive_id") or settings.feishu_receive_id,
            "receive_id_type": stored.get("receive_id_type") or settings.feishu_receive_id_type or "open_id",
            "web_base_url": web_base_url,
        }

    # -------- Minute Bars & Baselines --------
    def upsert_minute_bars(self, rows: list[tuple[Any, ...]]) -> int:
        if not rows:
            return 0
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO minute_bars
                    (code, trade_date, hhmm, open_price, close_price, high_price, low_price, volume, amount)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(code, trade_date, hhmm) DO UPDATE SET
                    open_price=excluded.open_price,
                    close_price=excluded.close_price,
                    high_price=excluded.high_price,
                    low_price=excluded.low_price,
                    volume=excluded.volume,
                    amount=excluded.amount
                """,
                rows,
            )
            return len(rows)

    def get_minute_baseline_with_days(
        self, code: str, exclude_date: str, lookback_days: int = 15
    ) -> tuple[dict[str, float], int]:
        """返回该 ETF 过去 lookback_days 个交易日每分钟(HH:MM)成交额中位数（元）及实际可用历史交易日天数"""
        with self.connect() as conn:
            dates = [
                r["trade_date"]
                for r in conn.execute(
                    """
                    SELECT DISTINCT trade_date FROM minute_bars
                    WHERE code = ? AND trade_date < ?
                    ORDER BY trade_date DESC
                    LIMIT ?
                    """,
                    (code, exclude_date, lookback_days),
                ).fetchall()
            ]
            if not dates:
                return {}, 0
            placeholders = ",".join("?" for _ in dates)
            rows = conn.execute(
                f"""
                SELECT hhmm, amount
                FROM minute_bars
                WHERE code = ? AND trade_date IN ({placeholders})
                """,
                [code, *dates],
            ).fetchall()
            grouped: dict[str, list[float]] = {}
            for r in rows:
                grouped.setdefault(str(r["hhmm"]), []).append(float(r["amount"] or 0.0))
            medians = {
                hhmm: float(statistics.median(vals))
                for hhmm, vals in grouped.items()
                if vals
            }
            return medians, len(dates)

    def get_minute_baseline_map(
        self, code: str, exclude_date: str, lookback_days: int = 15
    ) -> dict[str, float]:
        """返回该 ETF 过去 lookback_days 个交易日每分钟(HH:MM)成交额中位数（元）"""
        bmap, _ = self.get_minute_baseline_with_days(code, exclude_date, lookback_days)
        return bmap

    def get_minute_baseline_days_by_codes(
        self, codes: list[str], exclude_date: str
    ) -> dict[str, int]:
        """批量查询一组 ETF 严格早于 exclude_date 的历史分时基线交易日天数"""
        if not codes:
            return {}
        placeholders = ",".join("?" for _ in codes)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT code, COUNT(DISTINCT trade_date) AS days_count
                FROM minute_bars
                WHERE code IN ({placeholders}) AND trade_date < ?
                GROUP BY code
                """,
                [*codes, exclude_date],
            ).fetchall()
            counts = {str(r["code"]): int(r["days_count"] or 0) for r in rows}
            return {c: counts.get(c, 0) for c in codes}

    def get_intraday_bars(self, code: str, trade_date: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT hhmm, open_price, close_price, high_price, low_price, volume, amount
                FROM minute_bars
                WHERE code = ? AND trade_date = ?
                ORDER BY hhmm ASC
                """,
                (code, trade_date),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_latest_minute_date(self, code: str) -> str | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT MAX(trade_date) AS d FROM minute_bars WHERE code = ?", (code,)
            ).fetchone()
            return row["d"] if row and row["d"] else None

    # -------- Daily Shares & Benchmarks --------
    def upsert_daily_shares(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO daily_shares
                    (trade_date, code, name, exchange, index_group, total_shares_wan,
                     share_change_wan, close_price, pct_chg, turnover_yi, est_net_flow_yi, source, updated_at)
                VALUES (:trade_date, :code, :name, :exchange, :index_group, :total_shares_wan,
                        :share_change_wan, :close_price, :pct_chg, :turnover_yi, :est_net_flow_yi, :source, CURRENT_TIMESTAMP)
                ON CONFLICT(trade_date, code) DO UPDATE SET
                    name=excluded.name,
                    index_group=excluded.index_group,
                    total_shares_wan=excluded.total_shares_wan,
                    share_change_wan=CASE WHEN excluded.share_change_wan != 0 THEN excluded.share_change_wan ELSE daily_shares.share_change_wan END,
                    close_price=CASE WHEN excluded.close_price > 0 THEN excluded.close_price ELSE daily_shares.close_price END,
                    pct_chg=CASE WHEN excluded.close_price > 0 THEN excluded.pct_chg ELSE daily_shares.pct_chg END,
                    turnover_yi=CASE WHEN excluded.turnover_yi > 0 THEN excluded.turnover_yi ELSE daily_shares.turnover_yi END,
                    est_net_flow_yi=CASE WHEN excluded.est_net_flow_yi != 0 THEN excluded.est_net_flow_yi ELSE daily_shares.est_net_flow_yi END,
                    source=excluded.source,
                    updated_at=CURRENT_TIMESTAMP
                """,
                rows,
            )
            self._recalculate_share_deltas(conn)
            return len(rows)

    @staticmethod
    def _recalculate_share_deltas(conn: sqlite3.Connection) -> None:
        """按每只 ETF 连续交易日校验重算 share_change_wan 与 est_net_flow_yi；首日/跨日缺口/缺价存 NULL"""
        codes = [r["code"] for r in conn.execute("SELECT DISTINCT code FROM daily_shares").fetchall()]
        for code in codes:
            recs = conn.execute(
                """
                SELECT trade_date, total_shares_wan, close_price
                FROM daily_shares
                WHERE code = ?
                ORDER BY trade_date ASC
                """,
                (code,),
            ).fetchall()
            prev_shares: float | None = None
            prev_date: str | None = None
            updates: list[tuple[float | None, float | None, str, str]] = []
            for r in recs:
                td = str(r["trade_date"])
                cur_shares = float(r["total_shares_wan"] or 0.0)
                price = float(r["close_price"] or 0.0)
                delta_wan: float | None = None
                est_yi: float | None = None

                if prev_shares is not None and prev_date is not None and cur_shares > 0:
                    try:
                        is_contiguous = previous_trading_day(date.fromisoformat(td)) == prev_date
                    except ValueError:
                        is_contiguous = False
                    if is_contiguous:
                        delta_wan = round(cur_shares - prev_shares, 2)
                        est_yi = estimate_net_flow_yi(delta_wan, price)

                updates.append((delta_wan, est_yi, td, code))
                if cur_shares > 0:
                    prev_shares = cur_shares
                    prev_date = td
            if updates:
                conn.executemany(
                    """
                    UPDATE daily_shares
                    SET share_change_wan = ?, est_net_flow_yi = ?
                    WHERE trade_date = ? AND code = ?
                    """,
                    updates,
                )

    @staticmethod
    def _attach_delta_status(
        conn: sqlite3.Connection, rows: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if not rows:
            return rows
        min_dates = {
            r["code"]: r["min_d"]
            for r in conn.execute(
                "SELECT code, MIN(trade_date) AS min_d FROM daily_shares GROUP BY code"
            ).fetchall()
        }
        for d in rows:
            if d.get("est_net_flow_yi") is not None:
                d["delta_status"] = "ok"
            elif d.get("share_change_wan") is not None:
                d["delta_status"] = "no_price"
            elif d.get("trade_date") == min_dates.get(d.get("code")):
                d["delta_status"] = "first"
            else:
                d["delta_status"] = "gap"
        return rows

    def recalculate_all_share_deltas(self) -> None:
        with self.connect() as conn:
            self._recalculate_share_deltas(conn)

    def get_missing_price_share_dates(self) -> dict[str, str]:
        """返回存在 close_price <= 0 的每只 ETF 及其最早缺价日期"""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT code, MIN(trade_date) AS earliest_date
                FROM daily_shares
                WHERE close_price <= 0
                GROUP BY code
                """
            ).fetchall()
            return {r["code"]: str(r["earliest_date"]) for r in rows if r["earliest_date"]}

    def heal_missing_share_prices(
        self, kline_map: dict[str, dict[str, dict[str, Any]]]
    ) -> int:
        """利用日 K 映射修补库内所有历史 close_price <= 0 的份额记录并重算净申赎"""
        if not kline_map:
            return 0
        with self.connect() as conn:
            missing_rows = conn.execute(
                "SELECT trade_date, code FROM daily_shares WHERE close_price <= 0"
            ).fetchall()
            updates: list[tuple[float, float, float, str, str]] = []
            for r in missing_rows:
                kl = (kline_map.get(r["code"]) or {}).get(r["trade_date"])
                if not kl:
                    continue
                close_p = float(kl.get("close") or 0.0)
                if close_p <= 0:
                    continue
                updates.append(
                    (
                        close_p,
                        float(kl.get("pct_chg") or 0.0),
                        float(kl.get("turnover_yi") or 0.0),
                        r["trade_date"],
                        r["code"],
                    )
                )
            if updates:
                conn.executemany(
                    """
                    UPDATE daily_shares
                    SET close_price = ?, pct_chg = ?, turnover_yi = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE trade_date = ? AND code = ?
                    """,
                    updates,
                )
                self._recalculate_share_deltas(conn)
            return len(updates)

    def get_daily_shares_history(self, days: int = 35) -> list[dict[str, Any]]:
        with self.connect() as conn:
            dates = [
                r["trade_date"]
                for r in conn.execute(
                    "SELECT DISTINCT trade_date FROM daily_shares ORDER BY trade_date DESC LIMIT ?",
                    (days,),
                ).fetchall()
            ]
            if not dates:
                return []
            placeholders = ",".join("?" for _ in dates)
            rows = conn.execute(
                f"""
                SELECT * FROM daily_shares
                WHERE trade_date IN ({placeholders})
                ORDER BY trade_date ASC, index_group ASC, code ASC
                """,
                dates,
            ).fetchall()
            return self._attach_delta_status(conn, [dict(r) for r in rows])

    def get_shares_for_date(self, trade_date: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM daily_shares
                WHERE trade_date = ?
                ORDER BY CASE WHEN est_net_flow_yi IS NULL THEN 1 ELSE 0 END ASC,
                         ABS(COALESCE(est_net_flow_yi, 0)) DESC,
                         code ASC
                """,
                (trade_date,),
            ).fetchall()
            return self._attach_delta_status(conn, [dict(r) for r in rows])

    def get_latest_share_date(self, exchange: str | None = None) -> str | None:
        with self.connect() as conn:
            if exchange:
                row = conn.execute(
                    "SELECT MAX(trade_date) AS d FROM daily_shares WHERE exchange = ?",
                    (exchange,),
                ).fetchone()
            else:
                row = conn.execute("SELECT MAX(trade_date) AS d FROM daily_shares").fetchone()
            return row["d"] if row and row["d"] else None

    def get_anchor_share_date(self) -> str | None:
        """盘前实锤与份额看板锚定日期：当启用池包含沪市标的时固定以沪市最新披露日为准，仅深市时取深市最新日"""
        enabled_wl = [w for w in self.get_watchlist() if w.get("enabled", True)]
        has_sh_enabled = any(w.get("exchange") == "SH" for w in enabled_wl)
        has_sz_enabled = any(w.get("exchange") == "SZ" for w in enabled_wl)
        if has_sh_enabled:
            return self.get_latest_share_date("SH") or self.get_latest_share_date("SZ")
        if has_sz_enabled:
            return self.get_latest_share_date("SZ") or self.get_latest_share_date()
        return self.get_latest_share_date()

    def upsert_daily_benchmarks(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO daily_benchmarks (trade_date, code, name, close_price, pct_chg, turnover_yi)
                VALUES (:trade_date, :code, :name, :close_price, :pct_chg, :turnover_yi)
                ON CONFLICT(trade_date, code) DO UPDATE SET
                    close_price=excluded.close_price,
                    pct_chg=excluded.pct_chg,
                    turnover_yi=excluded.turnover_yi
                """,
                rows,
            )
            return len(rows)

    def get_benchmark_history(self, code: str = "000300", days: int = 45) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT trade_date, code, name, close_price, pct_chg, turnover_yi
                FROM daily_benchmarks
                WHERE code = ?
                ORDER BY trade_date DESC
                LIMIT ?
                """,
                (code, days),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    # -------- Daily Intraday Flow Estimates --------
    def upsert_intraday_flow_estimates(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        payload = [
            {
                "trade_date": str(r["trade_date"]),
                "code": str(r["code"]),
                "est_intraday_net_flow_yi": round(float(r.get("est_intraday_net_flow_yi") or 0.0), 4),
                "valid_minutes": int(r.get("valid_minutes") or 0),
                "total_minutes": int(r.get("total_minutes") or 0),
                "partial": 1 if r.get("partial") else 0,
                "first_hhmm": str(r.get("first_hhmm") or ""),
            }
            for r in rows
        ]
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO daily_intraday_flow_estimates
                    (trade_date, code, est_intraday_net_flow_yi, valid_minutes, total_minutes, partial, first_hhmm, updated_at)
                VALUES (:trade_date, :code, :est_intraday_net_flow_yi, :valid_minutes, :total_minutes, :partial, :first_hhmm, CURRENT_TIMESTAMP)
                ON CONFLICT(trade_date, code) DO UPDATE SET
                    est_intraday_net_flow_yi=excluded.est_intraday_net_flow_yi,
                    valid_minutes=excluded.valid_minutes,
                    total_minutes=excluded.total_minutes,
                    partial=excluded.partial,
                    first_hhmm=CASE WHEN excluded.first_hhmm != '' THEN excluded.first_hhmm ELSE daily_intraday_flow_estimates.first_hhmm END,
                    updated_at=CURRENT_TIMESTAMP
                """,
                payload,
            )
            return len(payload)

    def get_intraday_flow_estimates_by_date(self, trade_date: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT trade_date, code, est_intraday_net_flow_yi, valid_minutes, total_minutes, partial, first_hhmm, updated_at
                FROM daily_intraday_flow_estimates
                WHERE trade_date = ?
                ORDER BY code ASC
                """,
                (trade_date,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["partial"] = bool(d["partial"])
                d["first_hhmm"] = str(d.get("first_hhmm") or "")
                out.append(d)
            return out

    def get_intraday_flow_estimates_history(
        self, days: int = 45
    ) -> dict[str, list[dict[str, Any]]]:
        with self.connect() as conn:
            dates = [
                r["trade_date"]
                for r in conn.execute(
                    """
                    SELECT DISTINCT trade_date FROM daily_intraday_flow_estimates
                    ORDER BY trade_date DESC LIMIT ?
                    """,
                    (days,),
                ).fetchall()
            ]
            if not dates:
                return {}
            placeholders = ",".join("?" for _ in dates)
            rows = conn.execute(
                f"""
                SELECT trade_date, code, est_intraday_net_flow_yi, valid_minutes, total_minutes, partial, first_hhmm, updated_at
                FROM daily_intraday_flow_estimates
                WHERE trade_date IN ({placeholders})
                ORDER BY trade_date ASC, code ASC
                """,
                dates,
            ).fetchall()
            grouped: dict[str, list[dict[str, Any]]] = {}
            for r in rows:
                d = dict(r)
                d["partial"] = bool(d["partial"])
                d["first_hhmm"] = str(d.get("first_hhmm") or "")
                grouped.setdefault(str(d["trade_date"]), []).append(d)
            return grouped

    # -------- Alerts --------
    def insert_alert(self, alert: dict[str, Any]) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO alerts
                    (ts, trade_date, level, direction, category, index_group, codes_json, title, summary, metrics_json, pushed, push_error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alert["ts"],
                    alert["trade_date"],
                    alert["level"],
                    alert["direction"],
                    alert["category"],
                    alert.get("index_group", ""),
                    json.dumps(alert.get("codes", []), ensure_ascii=False),
                    alert["title"],
                    alert["summary"],
                    json.dumps(alert.get("metrics", {}), ensure_ascii=False),
                    1 if alert.get("pushed") else 0,
                    alert.get("push_error", ""),
                ),
            )
            return int(cur.lastrowid)

    def update_alert_push_status(
        self, alert_id: int, pushed: bool, push_error: str
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE alerts SET pushed = ?, push_error = ? WHERE id = ?",
                (1 if pushed else 0, push_error, alert_id),
            )

    def get_alerts(
        self, limit: int = 100, trade_date: str | None = None, level: str | None = None
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if trade_date:
            clauses.append("trade_date = ?")
            params.append(trade_date)
        if level:
            clauses.append("level = ?")
            params.append(level)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM alerts {where} ORDER BY id DESC LIMIT ?",
                [*params, limit],
            ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["codes"] = json.loads(d.pop("codes_json", "[]"))
                d["metrics"] = json.loads(d.pop("metrics_json", "{}"))
                d["pushed"] = bool(d["pushed"])
                result.append(d)
            return result


db = Database()
