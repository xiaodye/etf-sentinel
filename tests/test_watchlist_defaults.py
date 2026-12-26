from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.config import BENCHMARK_INDICES, DEFAULT_WATCHLIST, LEGACY_DEFAULT_WATCHLIST_CODES
from app.db import Database
from app.fetchers.realtime import _build_symbol_maps, fetch_realtime_quotes
from app.models import WatchlistItem


def test_default_watchlist_is_24_national_team_etfs() -> None:
    codes = [item["code"] for item in DEFAULT_WATCHLIST]
    assert len(codes) == 24
    assert len(set(codes)) == 24

    # 剔除原非汇金重仓的 A500ETF
    assert "512050" not in codes
    # 保留用户指定的科创50龙头 588000，并纳入汇金重仓的 588080/588050
    assert {"588000", "588080", "588050"}.issubset(set(codes))
    # 中证1000四大金刚完整覆盖
    assert {"512100", "159845", "560010", "159629"}.issubset(set(codes))
    # 全部标的的 index_group 都在 BENCHMARK_INDICES 中有定义
    for item in DEFAULT_WATCHLIST:
        assert item["index_group"] in BENCHMARK_INDICES
        assert item["exchange"] in ("SH", "SZ")
    for cfg in BENCHMARK_INDICES.values():
        assert "secid" not in cfg
        assert "market_code" in cfg


def test_db_auto_upgrades_untouched_legacy_watchlist_and_preserves_custom(tmp_path: Path) -> None:
    db_path = tmp_path / "upgrade.db"
    db = Database(db_path)
    assert len(db.get_watchlist()) == 24

    # 模拟旧版未自定义过的 11 只默认池 -> 重启初始化时应无痛升级到 24 只
    legacy_rows = [
        {"code": c, "name": c, "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.0}
        for c in LEGACY_DEFAULT_WATCHLIST_CODES
    ]
    db.set_config("watchlist", legacy_rows)
    reopened = Database(db_path)
    assert [w["code"] for w in reopened.get_watchlist()] == [w["code"] for w in DEFAULT_WATCHLIST]

    # 模拟用户自定义标的池 -> 重启初始化绝不覆盖
    custom_rows = [
        {"code": "510300", "name": "沪深300ETF华泰柏瑞", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.5}
    ]
    reopened.set_config("watchlist", custom_rows)
    reopened2 = Database(db_path)
    assert [w["code"] for w in reopened2.get_watchlist()] == ["510300"]


@pytest.mark.asyncio
async def test_proxy_group_benchmark_for_mscia50() -> None:
    wl = [
        WatchlistItem(code="560050", name="中国A50ETF汇添富", exchange="SH", index_group="MSCIA50"),
    ]
    all_codes, _, bench_lookup = _build_symbol_maps(wl)
    # MSCIA50 的空 market_code 不应生成非法行情代码
    assert "sh" not in all_codes
    assert "sz" not in all_codes
    assert "MSCIA50" not in bench_lookup.values()

    def _mock_tx_line(mc: str, code: str, name: str, price: float, pct: float) -> str:
        parts = ["0"] * 40
        parts[1] = name
        parts[2] = code
        parts[3] = f"{price:.3f}"
        parts[4] = f"{price / (1 + pct / 100.0):.3f}"
        parts[5] = parts[3]
        parts[6] = "10000"
        parts[7] = "6000"
        parts[8] = "4000"
        parts[32] = f"{pct:.2f}"
        parts[33] = parts[3]
        parts[34] = parts[3]
        parts[35] = f"{price:.3f}/10000/1000000"
        return f'v_{mc}="{"~".join(parts)}";'

    def handler(request: httpx.Request) -> httpx.Response:
        if "gtimg.cn" in str(request.url):
            body = "\n".join(
                [
                    _mock_tx_line("sh560050", "560050", "中国A50ETF汇添富", 0.910, 1.10),
                    _mock_tx_line("sh000300", "000300", "沪深300", 4000.0, 0.50),
                ]
            )
            return httpx.Response(200, content=body.encode("gbk"))
        return httpx.Response(500)

    quotes, benchmarks, _ = await fetch_realtime_quotes(
        wl, transport=httpx.MockTransport(handler)
    )
    assert len(quotes) == 1
    assert "HS300" in benchmarks
    assert quotes[0].code == "560050"
    assert quotes[0].benchmark_pct == pytest.approx(0.50)
    assert quotes[0].rel_premium_pct == pytest.approx(0.60)
