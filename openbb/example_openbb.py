"""Runnable example for TradingLookupOpenBBProvider.

Run against live endpoints:
    python3 packages/quant-loaders/openbb/example_openbb.py

Run offline against a local Astro build (`site/dist`):
    python3 packages/quant-loaders/openbb/example_openbb.py --dist site/dist
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from tradinglookup_provider import TradingLookupOpenBBProvider


def main() -> int:
    parser = argparse.ArgumentParser(description="TradingLookup OpenBB provider example")
    parser.add_argument("--dist", type=Path, default=None, help="Optional local site/dist path for offline runs")
    args = parser.parse_args()

    if args.dist:
        macro_path = args.dist / "data/live/fomc-blackouts.csv"
        if not macro_path.exists():
            macro_path = args.dist / "data/live/next-macro-events.csv"
        prop_path = args.dist / "data/live/prop-costs.csv"
        if not prop_path.exists():
            prop_path = args.dist / "data/live/prop-costs-full.csv"
        provider = TradingLookupOpenBBProvider(
            macro_url=macro_path,
            market_calendar_url=args.dist / "data/market-calendar.json",
            prop_costs_url=prop_path,
        )
    else:
        provider = TradingLookupOpenBBProvider()

    macro = provider.fetch_macro_events(event_slugs=["fomc", "us-cpi", "us-nfp"])
    holidays = provider.fetch_market_holidays(exchange="nyse", start_date="2026-12-01")
    cheapest_50k = provider.fetch_prop_costs(account_size_usd=50000)[:5]

    print(f"FOMC/CPI/NFP releases loaded: {len(macro)}")
    for ev in macro[:3]:
        print(f"  - {ev.date_utc} {ev.event_slug}: {ev.event_name} ({ev.datetime_utc})")

    print(f"NYSE holidays/early closes (>= 2026-12-01): {len(holidays)}")
    for h in holidays[:3]:
        print(f"  - {h.date} [{h.kind}] {h.holiday_name}")

    print("Top 5 lowest true-cost $50K prop plans (no third-party promo codes):")
    for p in cheapest_50k:
        print(f"  - {p.firm_plan}: ${p.true_cost_usd:.2f} (headline ${p.eval_price_usd:.2f} + act ${p.activation_fee_usd:.2f})")

    if macro and macro[0].datetime_utc:
        sample_ts = macro[0].datetime_utc
        hit = provider.is_blackout_window(sample_ts, macro, pre_minutes=5, post_minutes=5)
        print(f"Blackout check at {sample_ts.isoformat()}: blocked={hit is not None}")
    else:
        probe = datetime(2027, 1, 27, 19, 0, tzinfo=timezone.utc)
        hit = provider.is_blackout_window(probe, macro)
        print(f"Blackout check at {probe.isoformat()}: blocked={hit is not None}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
