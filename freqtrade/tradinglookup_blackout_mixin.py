"""Freqtrade IStrategy News-Blackout & Exchange-Holiday Mixin (CC BY 4.0).

Drops into any Freqtrade `IStrategy` subclass to automatically block entries during
high-impact US macro windows (FOMC, CPI, NFP, GDP, PCE, Retail Sales) and optional
exchange holidays using TradingLookup's open CC BY 4.0 CSV/JSON endpoints.

Reference data only, not financial advice.
Canonical economic calendar: https://tradinglookup.com/economic-calendar/
"""
from __future__ import annotations

import csv
import io
import json
import re
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

FOMC_BLACKOUTS_CSV_URL = "https://tradinglookup.com/data/live/fomc-blackouts.csv"
NEXT_MACRO_EVENTS_CSV_URL = "https://tradinglookup.com/data/live/next-macro-events.csv"
ECONOMIC_CALENDAR_CSV_URL = "https://tradinglookup.com/data/economic-calendar.csv"
MACRO_EVENTS_CSV_URL = FOMC_BLACKOUTS_CSV_URL

MARKET_CALENDAR_JSON_URL = "https://tradinglookup.com/data/market-calendar.json"
PROP_COSTS_CSV_URL = "https://tradinglookup.com/data/live/prop-costs.csv"
PROP_COSTS_FULL_CSV_URL = "https://tradinglookup.com/data/live/prop-costs-full.csv"
USER_AGENT = "tradinglookup-freqtrade-mixin/1.1 (+https://tradinglookup.com/economic-calendar/)"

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


@dataclass(frozen=True)
class BlackoutEvent:
    event_id: str
    event_slug: str
    event_name: str
    release_utc: datetime


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")


def _normalize_event_slug(row: dict[str, str]) -> str:
    explicit = (row.get("event_slug") or "").strip().lower()
    if explicit:
        return explicit
    label = (row.get("event") or row.get("event_name") or "").strip().lower()
    return _EVENT_NAME_TO_SLUG.get(label, _slugify(label))


def _parse_utc(raw: str) -> Optional[datetime]:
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
    dt = _parse_utc(row.get("datetime_utc") or "")
    if dt is not None:
        return dt
    date_part = (row.get("date_utc") or row.get("date") or "").strip()
    time_part = (row.get("release_time_utc") or row.get("time_utc") or "").strip()
    if not date_part or not time_part:
        return None
    clean_time = time_part[:-1] if time_part.endswith("Z") else time_part
    if len(clean_time) == 5:
        clean_time = f"{clean_time}:00"
    return _parse_utc(f"{date_part}T{clean_time}+00:00")


def _fetch_text(source: str | Path, timeout: float = 15.0) -> str:
    s = str(source)
    if s.startswith("http://") or s.startswith("https://"):
        req = urllib.request.Request(s, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8")
    return Path(source).read_text(encoding="utf-8")


class TradingLookupNewsBlackoutMixin:
    """Mixin for Freqtrade `IStrategy` enforcing Tier-1 macro blackout windows and holiday filters."""

    tl_macro_source: str | Path = FOMC_BLACKOUTS_CSV_URL
    tl_holiday_source: str | Path = MARKET_CALENDAR_JSON_URL
    tl_prop_costs_source: str | Path = PROP_COSTS_CSV_URL
    tl_blackout_pre_minutes: int = 5
    tl_blackout_post_minutes: int = 5
    tl_block_exits_during_blackout: bool = False
    tl_holiday_exchange: str = ""
    tl_cache_ttl_seconds: int = 6 * 3600

    _tl_events_cache: Optional[list[BlackoutEvent]] = None
    _tl_events_loaded_at: float = 0.0
    _tl_holidays_cache: Optional[set[str]] = None
    _tl_holidays_loaded_at: float = 0.0

    def load_tradinglookup_macro_events(self, *, force: bool = False) -> list[BlackoutEvent]:
        now_mono = time.monotonic()
        if (
            not force
            and self._tl_events_cache is not None
            and (now_mono - self._tl_events_loaded_at) < self.tl_cache_ttl_seconds
        ):
            return self._tl_events_cache

        raw = _fetch_text(self.tl_macro_source)
        events: list[BlackoutEvent] = []
        for row in csv.DictReader(io.StringIO(raw)):
            dt = _parse_macro_datetime(row)
            if dt is None:
                continue
            slug = _normalize_event_slug(row)
            date_utc = (row.get("date_utc") or row.get("date") or dt.strftime("%Y-%m-%d")).strip()
            events.append(
                BlackoutEvent(
                    event_id=(row.get("event_id") or "").strip() or f"{slug}-{date_utc}",
                    event_slug=slug,
                    event_name=(row.get("event_name") or row.get("event") or "").strip(),
                    release_utc=dt,
                )
            )
        self._tl_events_cache = events
        self._tl_events_loaded_at = now_mono
        return events

    def load_tradinglookup_holidays(self, exchange: Optional[str] = None, *, force: bool = False) -> set[str]:
        ex = (exchange if exchange is not None else self.tl_holiday_exchange).strip().lower()
        if not ex:
            return set()
        now_mono = time.monotonic()
        if (
            not force
            and self._tl_holidays_cache is not None
            and (now_mono - self._tl_holidays_loaded_at) < self.tl_cache_ttl_seconds
        ):
            return self._tl_holidays_cache

        payload = json.loads(_fetch_text(self.tl_holiday_source))
        closed_dates: set[str] = set()
        for m in payload.get("markets", []):
            if str(m.get("slug", "")).lower() != ex:
                continue
            for d in m.get("days", []):
                if d.get("kind") == "closed" and d.get("date"):
                    closed_dates.add(str(d["date"]))
        self._tl_holidays_cache = closed_dates
        self._tl_holidays_loaded_at = now_mono
        return closed_dates

    def load_tradinglookup_prop_cost(self, firm_slug_or_name: str, account_size_usd: float) -> Optional[float]:
        """Return lowest verified true cost (USD) for a prop firm slug/name and account size."""
        raw = _fetch_text(self.tl_prop_costs_source)
        target = firm_slug_or_name.strip().lower()
        target_slug = _slugify(firm_slug_or_name)
        matches: list[float] = []
        for row in csv.DictReader(io.StringIO(raw)):
            row_slug = (row.get("firm_slug") or "").strip().lower()
            row_name = (row.get("firm_name") or row.get("firm") or "").strip().lower()
            candidates = {c for c in (row_slug, row_name, _slugify(row_name)) if c}
            if target not in candidates and target_slug not in candidates:
                continue
            size_str = (row.get("account_size_usd") or row.get("account_size") or "").strip()
            if not size_str or float(size_str) != float(account_size_usd):
                continue
            cost_str = (row.get("true_cost_usd") or row.get("true_all_in_cost_usd") or "").strip()
            if cost_str:
                matches.append(float(cost_str))
        return min(matches) if matches else None

    def is_macro_blackout(self, dt_utc: datetime) -> Optional[BlackoutEvent]:
        """Return the blocking macro release if `dt_utc` falls inside the configured blackout buffer."""
        ts = dt_utc.astimezone(timezone.utc) if dt_utc.tzinfo else dt_utc.replace(tzinfo=timezone.utc)
        pre = timedelta(minutes=self.tl_blackout_pre_minutes)
        post = timedelta(minutes=self.tl_blackout_post_minutes)
        for ev in self.load_tradinglookup_macro_events():
            if ev.release_utc - pre <= ts <= ev.release_utc + post:
                return ev
        return None

    def is_exchange_holiday(self, dt_utc: datetime) -> bool:
        if not self.tl_holiday_exchange:
            return False
        ts = dt_utc.astimezone(timezone.utc) if dt_utc.tzinfo else dt_utc.replace(tzinfo=timezone.utc)
        return ts.strftime("%Y-%m-%d") in self.load_tradinglookup_holidays()

    def confirm_trade_entry(
        self,
        pair: str,
        order_type: str,
        amount: float,
        rate: float,
        time_in_force: str,
        current_time: datetime,
        entry_tag: Optional[str],
        side: str,
        **kwargs: Any,
    ) -> bool:
        """Freqtrade hook: reject trade entry during Tier-1 macro blackout windows or closed holidays."""
        if self.is_macro_blackout(current_time) is not None:
            return False
        if self.is_exchange_holiday(current_time):
            return False
        parent = getattr(super(), "confirm_trade_entry", None)
        if callable(parent):
            return bool(
                parent(
                    pair=pair,
                    order_type=order_type,
                    amount=amount,
                    rate=rate,
                    time_in_force=time_in_force,
                    current_time=current_time,
                    entry_tag=entry_tag,
                    side=side,
                    **kwargs,
                )
            )
        return True

    def confirm_trade_exit(
        self,
        pair: str,
        trade: Any,
        order_type: str,
        amount: float,
        rate: float,
        time_in_force: str,
        exit_reason: str,
        current_time: datetime,
        **kwargs: Any,
    ) -> bool:
        """Optional Freqtrade exit guard (disabled by default so stops are never blocked)."""
        if self.tl_block_exits_during_blackout and self.is_macro_blackout(current_time) is not None:
            return False
        parent = getattr(super(), "confirm_trade_exit", None)
        if callable(parent):
            return bool(
                parent(
                    pair=pair,
                    trade=trade,
                    order_type=order_type,
                    amount=amount,
                    rate=rate,
                    time_in_force=time_in_force,
                    exit_reason=exit_reason,
                    current_time=current_time,
                    **kwargs,
                )
            )
        return True
