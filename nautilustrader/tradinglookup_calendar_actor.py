"""NautilusTrader Economic-Calendar, Holiday & Prop-Cost Actor/Filter (CC BY 4.0).

Loads TradingLookup's verified high-impact US macro UTC release schedule (FOMC/CPI/NFP/
GDP/PCE/Retail Sales), official exchange holiday calendars, and prop-firm all-in cost table
for event-driven backtests and live execution guards in NautilusTrader (supporting UNIX
nanosecond timestamps `ts_event`).

Reference data only, not financial advice.
Canonical datasets: https://tradinglookup.com/data/
"""
from __future__ import annotations

import csv
import io
import json
import re
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

FOMC_BLACKOUTS_CSV_URL = "https://tradinglookup.com/data/live/fomc-blackouts.csv"
NEXT_MACRO_EVENTS_CSV_URL = "https://tradinglookup.com/data/live/next-macro-events.csv"
ECONOMIC_CALENDAR_CSV_URL = "https://tradinglookup.com/data/economic-calendar.csv"
MACRO_EVENTS_CSV_URL = FOMC_BLACKOUTS_CSV_URL

MARKET_CALENDAR_JSON_URL = "https://tradinglookup.com/data/market-calendar.json"
PROP_COSTS_CSV_URL = "https://tradinglookup.com/data/live/prop-costs.csv"
PROP_COSTS_FULL_CSV_URL = "https://tradinglookup.com/data/live/prop-costs-full.csv"
USER_AGENT = "tradinglookup-nautilustrader-actor/1.1 (+https://tradinglookup.com/data/)"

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
    from nautilus_trader.common.actor import Actor as _BaseActor  # type: ignore[import-not-found]
except ImportError:
    class _BaseActor:
        """Minimal lifecycle shim when nautilus_trader is not installed locally."""

        def __init__(self, config: Optional[object] = None) -> None:
            self.config = config


@dataclass(frozen=True)
class TradingLookupActorConfig:
    macro_source: str | Path = FOMC_BLACKOUTS_CSV_URL
    market_calendar_source: str | Path = MARKET_CALENDAR_JSON_URL
    prop_costs_source: str | Path = PROP_COSTS_CSV_URL
    pre_blackout_minutes: int = 5
    post_blackout_minutes: int = 5
    venue_slug: str = "nyse"


@dataclass(frozen=True)
class BlackoutWindowNs:
    event_id: str
    event_slug: str
    event_name: str
    release_ns: int
    start_ns: int
    end_ns: int


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")


def _normalize_event_slug(row: dict[str, str]) -> str:
    explicit = (row.get("event_slug") or "").strip().lower()
    if explicit:
        return explicit
    label = (row.get("event") or row.get("event_name") or "").strip().lower()
    return _EVENT_NAME_TO_SLUG.get(label, _slugify(label))


def _format_account_size(size_str: str) -> str:
    s = (size_str or "").strip()
    if not s:
        return ""
    size = float(s)
    if size >= 1000:
        k = size / 1000.0
        return f"{int(k)}K" if k.is_integer() else f"{k:g}K"
    return f"{int(size)}" if size.is_integer() else f"{size:g}"


def _read_text(source: str | Path, timeout: float = 15.0) -> str:
    s = str(source)
    if s.startswith("http://") or s.startswith("https://"):
        req = urllib.request.Request(s, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8")
    return Path(source).read_text(encoding="utf-8")


def _to_utc_ns(dt_or_ns: int | datetime) -> int:
    if isinstance(dt_or_ns, int):
        return dt_or_ns
    ts = dt_or_ns.astimezone(timezone.utc) if dt_or_ns.tzinfo else dt_or_ns.replace(tzinfo=timezone.utc)
    return int(ts.timestamp() * 1_000_000_000)


def _ns_to_utc(ts_ns: int) -> datetime:
    return datetime.fromtimestamp(ts_ns / 1_000_000_000, tz=timezone.utc)


def _parse_iso_utc(raw: str) -> Optional[datetime]:
    s = (raw or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _parse_macro_datetime(row: dict[str, str]) -> Optional[datetime]:
    dt = _parse_iso_utc(row.get("datetime_utc") or "")
    if dt is not None:
        return dt
    date_part = (row.get("date_utc") or row.get("date") or "").strip()
    time_part = (row.get("release_time_utc") or row.get("time_utc") or "").strip()
    if not date_part or not time_part:
        return None
    clean_time = time_part[:-1] if time_part.endswith("Z") else time_part
    if len(clean_time) == 5:
        clean_time = f"{clean_time}:00"
    return _parse_iso_utc(f"{date_part}T{clean_time}+00:00")


class TradingLookupCalendarFilter:
    """Fast nanosecond-precision macro blackout and exchange-holiday filter."""

    def __init__(self, config: Optional[TradingLookupActorConfig] = None) -> None:
        self.cfg = config or TradingLookupActorConfig()
        self.windows: list[BlackoutWindowNs] = []
        self.holidays_by_venue: dict[str, dict[str, str]] = {}
        self.prop_costs: dict[str, float] = {}

    def refresh(self) -> None:
        pre_ns = self.cfg.pre_blackout_minutes * 60 * 1_000_000_000
        post_ns = self.cfg.post_blackout_minutes * 60 * 1_000_000_000

        macro_raw = _read_text(self.cfg.macro_source)
        windows: list[BlackoutWindowNs] = []
        for row in csv.DictReader(io.StringIO(macro_raw)):
            dt = _parse_macro_datetime(row)
            if dt is None:
                continue
            slug = _normalize_event_slug(row)
            date_utc = (row.get("date_utc") or row.get("date") or dt.strftime("%Y-%m-%d")).strip()
            rel_ns = _to_utc_ns(dt)
            windows.append(
                BlackoutWindowNs(
                    event_id=(row.get("event_id") or "").strip() or f"{slug}-{date_utc}",
                    event_slug=slug,
                    event_name=(row.get("event_name") or row.get("event") or "").strip(),
                    release_ns=rel_ns,
                    start_ns=rel_ns - pre_ns,
                    end_ns=rel_ns + post_ns,
                )
            )
        windows.sort(key=lambda w: w.start_ns)
        self.windows = windows

        cal_payload = json.loads(_read_text(self.cfg.market_calendar_source))
        holidays: dict[str, dict[str, str]] = {}
        for m in cal_payload.get("markets", []):
            slug = str(m.get("slug", "")).lower()
            holidays[slug] = {
                str(d["date"]): str(d.get("kind", "closed"))
                for d in m.get("days", [])
                if d.get("date")
            }
        self.holidays_by_venue = holidays

        costs_raw = _read_text(self.cfg.prop_costs_source)
        costs: dict[str, float] = {}
        for row in csv.DictReader(io.StringIO(costs_raw)):
            key = (row.get("firm_plan") or "").strip()
            if not key:
                firm = (row.get("firm_name") or row.get("firm") or "").strip()
                size_label = _format_account_size(row.get("account_size_usd") or row.get("account_size") or "")
                key = f"{firm} {size_label}".strip()
            val = (row.get("true_cost_usd") or row.get("true_all_in_cost_usd") or "").strip()
            if key and val:
                costs[key] = float(val)
        self.prop_costs = costs

    def active_blackout(self, ts_ns_or_dt: int | datetime) -> Optional[BlackoutWindowNs]:
        ts_ns = _to_utc_ns(ts_ns_or_dt)
        for w in self.windows:
            if w.start_ns <= ts_ns <= w.end_ns:
                return w
            if w.start_ns > ts_ns:
                break
        return None

    def is_market_holiday(self, ts_ns_or_dt: int | datetime, venue: Optional[str] = None) -> bool:
        target = (venue or self.cfg.venue_slug).lower()
        day = _ns_to_utc(_to_utc_ns(ts_ns_or_dt)).strftime("%Y-%m-%d")
        return self.holidays_by_venue.get(target, {}).get(day) == "closed"

    def is_trading_halted(self, ts_ns_or_dt: int | datetime, venue: Optional[str] = None) -> bool:
        return self.active_blackout(ts_ns_or_dt) is not None or self.is_market_holiday(ts_ns_or_dt, venue=venue)

    def next_blackout(self, now_ns_or_dt: int | datetime) -> Optional[BlackoutWindowNs]:
        now_ns = _to_utc_ns(now_ns_or_dt)
        for w in self.windows:
            if w.end_ns >= now_ns:
                return w
        return None


class TradingLookupCalendarActor(_BaseActor):
    """NautilusTrader Actor exposing `is_trading_halted(ts_event)` to strategies."""

    def __init__(self, config: Optional[TradingLookupActorConfig] = None) -> None:
        cfg = config or TradingLookupActorConfig()
        super().__init__(cfg)
        self.calendar_filter = TradingLookupCalendarFilter(cfg)

    def on_start(self) -> None:
        self.calendar_filter.refresh()

    def is_trading_halted(self, ts_event: int | datetime, venue: Optional[str] = None) -> bool:
        return self.calendar_filter.is_trading_halted(ts_event, venue=venue)

    def prop_plan_true_cost(self, firm_plan: str) -> Optional[float]:
        return self.calendar_filter.prop_costs.get(firm_plan)
