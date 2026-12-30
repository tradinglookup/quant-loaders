"""Example Freqtrade IStrategy using TradingLookupNewsBlackoutMixin.

Runs standalone without requiring Freqtrade installed; subclasses `freqtrade.strategy.IStrategy`
automatically when Freqtrade is available in the Python environment.

Run against live endpoints:
    python3 packages/quant-loaders/freqtrade/example_freqtrade_strategy.py

Run offline against a local Astro build (`site/dist`):
    python3 packages/quant-loaders/freqtrade/example_freqtrade_strategy.py --dist site/dist
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tradinglookup_blackout_mixin import TradingLookupNewsBlackoutMixin

try:
    from freqtrade.strategy import IStrategy as _BaseStrategy  # type: ignore[import-not-found]
except ImportError:
    class _BaseStrategy:  # Minimal shim for offline/syntax verification outside Freqtrade
        INTERFACE_VERSION = 3


class MacroSafePropStrategy(TradingLookupNewsBlackoutMixin, _BaseStrategy):
    timeframe = "5m"
    tl_blackout_pre_minutes = 5
    tl_blackout_post_minutes = 5
    tl_holiday_exchange = "nyse"


def main() -> int:
    parser = argparse.ArgumentParser(description="Freqtrade news-blackout mixin demo")
    parser.add_argument("--dist", type=Path, default=None, help="Optional local site/dist path for offline runs")
    args = parser.parse_args()

    strat = MacroSafePropStrategy()
    if args.dist:
        macro_path = args.dist / "data/live/fomc-blackouts.csv"
        if not macro_path.exists():
            macro_path = args.dist / "data/live/next-macro-events.csv"
        prop_path = args.dist / "data/live/prop-costs.csv"
        if not prop_path.exists():
            prop_path = args.dist / "data/live/prop-costs-full.csv"
        strat.tl_macro_source = macro_path
        strat.tl_holiday_source = args.dist / "data/market-calendar.json"
        strat.tl_prop_costs_source = prop_path

    events = strat.load_tradinglookup_macro_events()
    first = events[0]
    blocked = not strat.confirm_trade_entry(
        pair="BTC/USDT",
        order_type="market",
        amount=0.1,
        rate=95000.0,
        time_in_force="GTC",
        current_time=first.release_utc - timedelta(minutes=2),
        entry_tag="breakout",
        side="long",
    )
    allowed = strat.confirm_trade_entry(
        pair="BTC/USDT",
        order_type="market",
        amount=0.1,
        rate=95000.0,
        time_in_force="GTC",
        current_time=first.release_utc + timedelta(hours=2),
        entry_tag="breakout",
        side="long",
    )
    topstep_50k = strat.load_tradinglookup_prop_cost("Topstep", 50000)
    print(f"Loaded {len(events)} macro releases (first: {first.event_id} at {first.release_utc.isoformat()})")
    print(f"Entry 2m before {first.event_slug}: blocked={blocked}")
    print(f"Entry 2h after  {first.event_slug}: allowed={allowed}")
    print(f"NYSE closed on 2026-12-25: {strat.is_exchange_holiday(datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc))}")
    print(f"Verified Topstep $50K all-in cost: ${topstep_50k}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
