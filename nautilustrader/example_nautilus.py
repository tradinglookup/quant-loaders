"""Runnable example for TradingLookupCalendarActor (NautilusTrader).

Run against live endpoints:
    python3 packages/quant-loaders/nautilustrader/example_nautilus.py

Run offline against a local build:
    python3 packages/quant-loaders/nautilustrader/example_nautilus.py --dist site/dist
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from tradinglookup_calendar_actor import TradingLookupActorConfig, TradingLookupCalendarActor


def main() -> int:
    parser = argparse.ArgumentParser(description="NautilusTrader TradingLookup calendar actor example")
    parser.add_argument("--dist", type=Path, default=None, help="Optional local site/dist path for offline runs")
    args = parser.parse_args()

    if args.dist:
        macro_path = args.dist / "data/live/fomc-blackouts.csv"
        if not macro_path.exists():
            macro_path = args.dist / "data/live/next-macro-events.csv"
        prop_path = args.dist / "data/live/prop-costs.csv"
        if not prop_path.exists():
            prop_path = args.dist / "data/live/prop-costs-full.csv"
        cfg = TradingLookupActorConfig(
            macro_source=macro_path,
            market_calendar_source=args.dist / "data/market-calendar.json",
            prop_costs_source=prop_path,
        )
    else:
        cfg = TradingLookupActorConfig()

    actor = TradingLookupCalendarActor(cfg)
    actor.on_start()

    first = actor.calendar_filter.windows[0]
    halted_at_release = actor.is_trading_halted(first.release_ns)
    halted_holiday = actor.is_trading_halted(datetime(2026, 12, 25, 14, 30, tzinfo=timezone.utc))
    plan_label = "Topstep 50K"
    cost = actor.prop_plan_true_cost(plan_label)
    if cost is None:
        plan_label = "MyFundedFutures Builder 50K"
        cost = actor.prop_plan_true_cost(plan_label)

    print(f"Loaded {len(actor.calendar_filter.windows)} blackout windows and {len(actor.calendar_filter.prop_costs)} prop plans")
    print(f"Halted at {first.event_id} release_ns ({first.release_ns}): {halted_at_release}")
    print(f"Halted on NYSE Christmas closure (2026-12-25): {halted_holiday}")
    print(f"Verified {plan_label} all-in cost: ${cost}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
