"""QuantConnect Lean Algorithm template + live/offline verification runner.

Inside QuantConnect Cloud or Lean CLI, attach `TradingLookupMacroEvent` via:
    self.macro_symbol = self.AddData(TradingLookupMacroEvent, "TL_MACRO", Resolution.Daily).Symbol

Run against live endpoints:
    python3 packages/quant-loaders/quantconnect-lean/example_lean_algorithm.py

Run locally against built CSV files:
    python3 packages/quant-loaders/quantconnect-lean/example_lean_algorithm.py --dist site/dist
"""
from __future__ import annotations

import argparse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from tradinglookup_custom_data import (
    TradingLookupBlackoutHelper,
    TradingLookupExchangeHoliday,
    TradingLookupMacroEvent,
    TradingLookupPropCost,
)

USER_AGENT = "tradinglookup-lean-example/1.1 (+https://tradinglookup.com/data/)"


def _load_lines(url: str, local_paths: list[Path] | None = None) -> list[str]:
    if local_paths:
        for path in local_paths:
            if path.exists():
                return path.read_text(encoding="utf-8").splitlines()
        raise FileNotFoundError(f"None of {[str(p) for p in local_paths]} exist")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15.0) as resp:
        return resp.read().decode("utf-8").splitlines()


def main() -> int:
    parser = argparse.ArgumentParser(description="QuantConnect Lean custom data demo")
    parser.add_argument("--dist", type=Path, default=None, help="Optional local site/dist path for offline runs")
    args = parser.parse_args()

    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    cfg = SimpleNamespace(Symbol="TL_MACRO")
    macro_reader = TradingLookupMacroEvent()
    macro_url = macro_reader.GetSource(cfg, now, False).Source
    helper = TradingLookupBlackoutHelper(pre_minutes=5, post_minutes=5)

    macro_lines = _load_lines(
        macro_url,
        [args.dist / "data/live/fomc-blackouts.csv", args.dist / "data/live/next-macro-events.csv"]
        if args.dist
        else None,
    )
    for line in macro_lines:
        ev = macro_reader.Reader(cfg, line, now, False)
        if ev is not None:
            helper.ingest(ev)

    holiday_reader = TradingLookupExchangeHoliday()
    holiday_cfg = SimpleNamespace(Symbol="TL_HOLIDAY")
    holiday_lines = _load_lines(
        holiday_reader.GetSource(holiday_cfg, now, False).Source,
        [args.dist / "data/market-calendar.csv"] if args.dist else None,
    )
    nyse_holidays = []
    for line in holiday_lines:
        item = holiday_reader.Reader(holiday_cfg, line, now, False)
        if item is not None and item["market"] == "nyse":
            nyse_holidays.append(item)

    cost_reader = TradingLookupPropCost()
    cost_cfg = SimpleNamespace(Symbol="TL_PROP")
    cost_lines = _load_lines(
        cost_reader.GetSource(cost_cfg, now, False).Source,
        [args.dist / "data/live/prop-costs.csv", args.dist / "data/live/prop-costs-full.csv"]
        if args.dist
        else None,
    )
    prop_rows = []
    for line in cost_lines:
        item = cost_reader.Reader(cost_cfg, line, now, False)
        if item is not None:
            prop_rows.append(item)

    first = helper.events[0]
    print(f"Lean macro events parsed: {len(helper.events)} (source: {macro_url})")
    print(f"Blackout active 1m before {first['event_id']}: {helper.is_blackout(first.Time - timedelta(minutes=1))}")
    print(f"Blackout active 30m after {first['event_id']}: {helper.is_blackout(first.Time + timedelta(minutes=30))}")
    print(f"NYSE holiday rows parsed: {len(nyse_holidays)}")
    print(f"Prop cost rows parsed: {len(prop_rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
