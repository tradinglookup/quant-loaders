"""QuantConnect Lean Custom PythonData Sources for TradingLookup Open Data (CC BY 4.0).

Implements Lean `PythonData` classes (`GetSource` + `Reader`) pulling:
  1. `TradingLookupMacroEvent`      -> https://tradinglookup.com/data/live/fomc-blackouts.csv
  2. `TradingLookupExchangeHoliday` -> https://tradinglookup.com/data/market-calendar.csv
  3. `TradingLookupPropCost`        -> https://tradinglookup.com/data/live/prop-costs.csv

Each `Reader` also parses the extended schemas (`next-macro-events.csv`,
`economic-calendar.csv`, and `prop-costs-full.csv`) automatically when supplied.

Automatically uses `AlgorithmImports.PythonData` inside QuantConnect Cloud / Lean CLI
and provides an API-compatible local shim for offline unit tests and syntax checks.

Reference data only, not financial advice.
Canonical datasets: https://tradinglookup.com/data/
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

FOMC_BLACKOUTS_CSV_URL = "https://tradinglookup.com/data/live/fomc-blackouts.csv"
NEXT_MACRO_EVENTS_CSV_URL = "https://tradinglookup.com/data/live/next-macro-events.csv"
ECONOMIC_CALENDAR_CSV_URL = "https://tradinglookup.com/data/economic-calendar.csv"
MACRO_EVENTS_CSV_URL = FOMC_BLACKOUTS_CSV_URL

MARKET_CALENDAR_CSV_URL = "https://tradinglookup.com/data/market-calendar.csv"
PROP_COSTS_CSV_URL = "https://tradinglookup.com/data/live/prop-costs.csv"
PROP_COSTS_FULL_CSV_URL = "https://tradinglookup.com/data/live/prop-costs-full.csv"

_EVENT_NAME_TO_SLUG = {
    "fed rate decision": "fomc",
    "fomc": "fomc",
    "us cpi": "us-cpi",
    "us jobs report (nfp)": "us-nfp",
    "us nfp": "us-nfp",
    "us gdp": "us-gdp",
    "us pce": "us-pce",
    "us retail sales": "us-retail-sales",
}

try:
    from AlgorithmImports import (  # type: ignore[import-not-found]
        FileFormat,
        PythonData,
        SubscriptionDataSource,
        SubscriptionTransportMedium,
    )
except ImportError:
    class SubscriptionTransportMedium:
        RemoteFile = "RemoteFile"

    class FileFormat:
        Csv = "Csv"

    class SubscriptionDataSource:
        def __init__(self, source: str, transport_medium: str, fmt: str = FileFormat.Csv) -> None:
            self.Source = source
            self.TransportMedium = transport_medium
            self.Format = fmt

    class PythonData:
        def __init__(self) -> None:
            self.Symbol: Any = None
            self.Time: Optional[datetime] = None
            self.EndTime: Optional[datetime] = None
            self.Value: float = 0.0
            self._props: dict[str, Any] = {}

        def __setitem__(self, key: str, value: Any) -> None:
            self._props[key] = value

        def __getitem__(self, key: str) -> Any:
            return self._props[key]


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")


def _format_account_size(size: float) -> str:
    if size >= 1000:
        k = size / 1000.0
        return f"{int(k)}K" if k.is_integer() else f"{k:g}K"
    return f"{int(size)}" if size.is_integer() else f"{size:g}"


def _parse_csv_line(line: str) -> list[str]:
    return next(csv.reader(io.StringIO(line)))


def _parse_utc(raw: str) -> Optional[datetime]:
    s = (raw or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if len(s) == 10:
        s = s + "T00:00:00+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _combine_date_time_utc(date_str: str, time_str: str) -> Optional[datetime]:
    d = (date_str or "").strip()
    t = (time_str or "").strip()
    if not d:
        return None
    if not t:
        return _parse_utc(d)
    clean_t = t[:-1] if t.endswith("Z") else t
    if len(clean_t) == 5:
        clean_t = f"{clean_t}:00"
    return _parse_utc(f"{d}T{clean_t}+00:00")


class TradingLookupMacroEvent(PythonData):
    """QuantConnect Lean PythonData reader for verified high-impact macro releases."""

    SOURCE_URL = FOMC_BLACKOUTS_CSV_URL

    def GetSource(self, config: Any, date: datetime, isLiveMode: bool) -> SubscriptionDataSource:
        return SubscriptionDataSource(
            self.SOURCE_URL,
            SubscriptionTransportMedium.RemoteFile,
            FileFormat.Csv,
        )

    def Reader(self, config: Any, line: str, date: datetime, isLiveMode: bool) -> Optional["TradingLookupMacroEvent"]:
        text = (line or "").strip()
        if not text or text.startswith("event,") or text.startswith("event_id,"):
            return None
        cols = _parse_csv_line(text)

        # Schema A: fomc-blackouts.csv (5 cols: event,date_utc,release_time_utc,impact,source_url)
        if len(cols) in (5, 6):
            event_name = cols[0].strip()
            date_utc = cols[1].strip()
            release_dt = _combine_date_time_utc(date_utc, cols[2])
            if release_dt is None:
                return None
            slug = _EVENT_NAME_TO_SLUG.get(event_name.lower(), _slugify(event_name))
            impact = cols[3].strip().lower()
            event_id = f"{slug}-{date_utc}"
            period = ""
            agency = ""
        # Schema C: economic-calendar.csv (16 cols)
        elif len(cols) >= 16:
            release_dt = _parse_utc(cols[4]) or _parse_utc(cols[1])
            if release_dt is None:
                return None
            event_id = cols[0].strip()
            slug = cols[5].strip().lower()
            event_name = cols[6].strip()
            agency = cols[8].strip()
            impact = cols[11].strip().lower()
            period = cols[12].strip()
        # Schema B: next-macro-events.csv (14 cols)
        elif len(cols) >= 11:
            release_dt = _parse_utc(cols[6]) or _parse_utc(cols[4])
            if release_dt is None:
                return None
            event_id = cols[0].strip()
            slug = cols[1].strip().lower()
            event_name = cols[2].strip()
            period = cols[3].strip()
            agency = cols[9].strip()
            impact = cols[10].strip().lower()
        else:
            return None

        item = TradingLookupMacroEvent()
        item.Symbol = getattr(config, "Symbol", "TL_MACRO")
        item.Time = release_dt
        item.EndTime = release_dt + timedelta(minutes=15)
        item.Value = 1.0 if impact == "high" else 0.5
        item["event_id"] = event_id
        item["event_slug"] = slug
        item["event_name"] = event_name
        item["period"] = period
        item["agency"] = agency
        item["impact"] = impact
        return item


class TradingLookupExchangeHoliday(PythonData):
    """QuantConnect Lean PythonData reader for official exchange holiday & early-close schedules."""

    SOURCE_URL = MARKET_CALENDAR_CSV_URL

    def GetSource(self, config: Any, date: datetime, isLiveMode: bool) -> SubscriptionDataSource:
        return SubscriptionDataSource(
            self.SOURCE_URL,
            SubscriptionTransportMedium.RemoteFile,
            FileFormat.Csv,
        )

    def Reader(
        self, config: Any, line: str, date: datetime, isLiveMode: bool
    ) -> Optional["TradingLookupExchangeHoliday"]:
        text = (line or "").strip()
        if not text or text.startswith("market,"):
            return None
        cols = _parse_csv_line(text)
        if len(cols) < 8:
            return None

        day_dt = _parse_utc(cols[4])
        if day_dt is None:
            return None

        item = TradingLookupExchangeHoliday()
        item.Symbol = getattr(config, "Symbol", "TL_HOLIDAY")
        item.Time = day_dt
        item.EndTime = day_dt + timedelta(days=1)
        kind = cols[5].strip().lower()
        item.Value = 1.0 if kind == "closed" else 0.5
        item["market"] = cols[0].strip()
        item["exchange_name"] = cols[1].strip()
        item["tz"] = cols[3].strip()
        item["kind"] = kind
        item["holiday"] = cols[6].strip()
        item["local_time"] = cols[7].strip()
        return item


class TradingLookupPropCost(PythonData):
    """QuantConnect Lean PythonData reader for verified prop-firm all-in costs (USD)."""

    SOURCE_URL = PROP_COSTS_CSV_URL

    def GetSource(self, config: Any, date: datetime, isLiveMode: bool) -> SubscriptionDataSource:
        return SubscriptionDataSource(
            self.SOURCE_URL,
            SubscriptionTransportMedium.RemoteFile,
            FileFormat.Csv,
        )

    def Reader(self, config: Any, line: str, date: datetime, isLiveMode: bool) -> Optional["TradingLookupPropCost"]:
        text = (line or "").strip()
        if not text or text.startswith("firm,") or text.startswith("firm_plan,"):
            return None
        cols = _parse_csv_line(text)

        # Schema A: prop-costs.csv (firm,account_size,headline_fee_usd,true_all_in_cost_usd,last_checked, then plan since Dec 2026)
        if len(cols) in (5, 6):
            checked_dt = _parse_utc(cols[4])
            if checked_dt is None:
                return None
            firm_name = cols[0].strip()
            account_size = float(cols[1]) if cols[1].strip() else 0.0
            eval_price = float(cols[2]) if cols[2].strip() else 0.0
            true_cost = float(cols[3])
            activation_fee = max(0.0, round(true_cost - eval_price, 2))
            firm_plan = f"{firm_name} {_format_account_size(account_size)}".strip()
            firm_slug = _slugify(firm_name)
            market = ""
        # Schema B: prop-costs-full.csv (14 cols)
        elif len(cols) >= 13:
            checked_dt = _parse_utc(cols[12])
            if checked_dt is None:
                return None
            firm_plan = cols[0].strip()
            firm_slug = cols[1].strip()
            firm_name = cols[2].strip()
            market = cols[3].strip()
            account_size = float(cols[5]) if cols[5].strip() else 0.0
            eval_price = float(cols[6]) if cols[6].strip() else 0.0
            activation_fee = float(cols[7]) if cols[7].strip() else 0.0
            if not cols[8].strip():
                return None  # the firm states no activation fee, so there is no true cost to load
            true_cost = float(cols[8])
        else:
            return None

        item = TradingLookupPropCost()
        item.Symbol = getattr(config, "Symbol", "TL_PROP_COSTS")
        item.Time = checked_dt
        item.EndTime = checked_dt + timedelta(days=1)
        item.Value = true_cost
        item["firm_plan"] = firm_plan
        item["firm_slug"] = firm_slug
        item["firm_name"] = firm_name
        item["market"] = market
        item["account_size_usd"] = account_size
        item["eval_price_usd"] = eval_price
        item["activation_fee_usd"] = activation_fee
        item["true_cost_usd"] = true_cost
        return item


class TradingLookupBlackoutHelper:
    """In-algorithm blackout window helper for Lean strategies consuming TradingLookupMacroEvent."""

    def __init__(self, pre_minutes: int = 5, post_minutes: int = 5) -> None:
        self.pre = timedelta(minutes=pre_minutes)
        self.post = timedelta(minutes=post_minutes)
        self.events: list[TradingLookupMacroEvent] = []

    def ingest(self, event: TradingLookupMacroEvent) -> None:
        self.events.append(event)

    def is_blackout(self, utc_time: datetime) -> bool:
        ts = utc_time.astimezone(timezone.utc) if utc_time.tzinfo else utc_time.replace(tzinfo=timezone.utc)
        return any(
            ev.Time is not None and (ev.Time - self.pre <= ts <= ev.Time + self.post)
            for ev in self.events
        )
