"""TradingLookup OpenBB Platform data provider & standalone loader (CC BY 4.0).

Pulls verified high-impact US macro release schedules (FOMC/CPI/NFP/GDP/PCE/Retail Sales),
official exchange holiday schedules, and verified prop-firm all-in costs from
TradingLookup's open CSV/JSON endpoints. Zero API key required; standard-library only
(integrates cleanly with OpenBB Platform Fetcher contracts when `openbb_core` is installed).

Reference data only, not financial advice.
Canonical catalog: https://tradinglookup.com/data/
"""
from __future__ import annotations

import csv
import io
import json
import re
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

FOMC_BLACKOUTS_CSV_URL = "https://tradinglookup.com/data/live/fomc-blackouts.csv"
NEXT_MACRO_EVENTS_CSV_URL = "https://tradinglookup.com/data/live/next-macro-events.csv"
ECONOMIC_CALENDAR_CSV_URL = "https://tradinglookup.com/data/economic-calendar.csv"
MACRO_EVENTS_CSV_URL = FOMC_BLACKOUTS_CSV_URL

MARKET_CALENDAR_JSON_URL = "https://tradinglookup.com/data/market-calendar.json"
MARKET_CALENDAR_CSV_URL = "https://tradinglookup.com/data/market-calendar.csv"

PROP_COSTS_CSV_URL = "https://tradinglookup.com/data/live/prop-costs.csv"
PROP_COSTS_FULL_CSV_URL = "https://tradinglookup.com/data/live/prop-costs-full.csv"

USER_AGENT = "tradinglookup-openbb-loader/1.1 (+https://tradinglookup.com/data/)"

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


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")


def _normalize_event_slug(row: dict[str, str]) -> str:
    explicit = (row.get("event_slug") or "").strip().lower()
    if explicit:
        return explicit
    label = (row.get("event") or row.get("event_name") or "").strip().lower()
    return _EVENT_NAME_TO_SLUG.get(label, _slugify(label))


def _format_account_size(size: Optional[float]) -> str:
    if size is None:
        return ""
    if size >= 1000:
        k = size / 1000.0
        return f"{int(k)}K" if k.is_integer() else f"{k:g}K"
    return f"{int(size)}" if float(size).is_integer() else f"{size:g}"


def _parse_utc(value: str) -> Optional[datetime]:
    text = (value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    if len(text) == 10:
        return datetime.fromisoformat(text + "T00:00:00+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _parse_macro_datetime(row: dict[str, str]) -> Optional[datetime]:
    dt = _parse_utc(row.get("datetime_utc") or "")
    if dt is not None:
        return dt
    date_part = (row.get("date_utc") or row.get("date") or "").strip()
    time_part = (row.get("release_time_utc") or row.get("time_utc") or "").strip()
    if not date_part:
        return None
    if not time_part:
        return _parse_utc(date_part)
    clean_time = time_part[:-1] if time_part.endswith("Z") else time_part
    if len(clean_time) == 5:
        clean_time = f"{clean_time}:00"
    return _parse_utc(f"{date_part}T{clean_time}+00:00")


def _read_text(source: str | Path, timeout: float = 15.0) -> str:
    src = str(source)
    if src.startswith("http://") or src.startswith("https://"):
        req = urllib.request.Request(src, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8")
    return Path(source).read_text(encoding="utf-8")


@dataclass(frozen=True)
class MacroReleaseRecord:
    event_id: str
    event_slug: str
    event_name: str
    period: str
    date_utc: str
    datetime_utc: Optional[datetime]
    agency: str
    impact: str
    source_url: str
    canonical_url: str


@dataclass(frozen=True)
class ExchangeHolidayRecord:
    market_slug: str
    exchange_name: str
    tz: str
    date: str
    kind: str
    holiday_name: str
    local_time: str
    source_url: str
    checked_at: str


@dataclass(frozen=True)
class PropCostRecord:
    firm_plan: str
    firm_slug: str
    firm_name: str
    market: str
    plan: str
    account_size_usd: Optional[float]
    eval_price_usd: float
    activation_fee_usd: float
    true_cost_usd: float
    billing: str
    checked_at: str
    canonical_url: str


class TradingLookupOpenBBProvider:
    """OpenBB-style Fetcher wrapper exposing transform_query / fetch_* / is_blackout_window."""

    provider_name = "tradinglookup"
    website = "https://tradinglookup.com/data/"
    license = "CC BY 4.0"

    def __init__(
        self,
        *,
        macro_url: str | Path = FOMC_BLACKOUTS_CSV_URL,
        market_calendar_url: str | Path = MARKET_CALENDAR_JSON_URL,
        prop_costs_url: str | Path = PROP_COSTS_CSV_URL,
        timeout: float = 15.0,
    ) -> None:
        self.macro_url = macro_url
        self.market_calendar_url = market_calendar_url
        self.prop_costs_url = prop_costs_url
        self.timeout = timeout

    @staticmethod
    def transform_query(params: dict[str, Any]) -> dict[str, Any]:
        """Normalize OpenBB-style query parameters."""
        return {
            "event_slugs": [s.lower() for s in params.get("event_slugs", [])],
            "exchange": str(params.get("exchange", "")).lower().strip(),
            "market": str(params.get("market", "")).lower().strip(),
            "account_size_usd": params.get("account_size_usd"),
            "start_date": str(params.get("start_date", "")).strip(),
            "end_date": str(params.get("end_date", "")).strip(),
        }

    def fetch_macro_events(
        self,
        *,
        event_slugs: Optional[Iterable[str]] = None,
        start_date: str = "",
        end_date: str = "",
    ) -> list[MacroReleaseRecord]:
        """Load verified macro release timestamps (supports fomc-blackouts.csv, next-macro-events.csv, economic-calendar.csv)."""
        raw = _read_text(self.macro_url, timeout=self.timeout)
        reader = csv.DictReader(io.StringIO(raw))
        allowed = {s.lower() for s in event_slugs} if event_slugs else None
        out: list[MacroReleaseRecord] = []
        for row in reader:
            slug = _normalize_event_slug(row)
            date_utc = (row.get("date_utc") or row.get("date") or "").strip()
            if not date_utc:
                continue
            if allowed and slug not in allowed:
                continue
            if start_date and date_utc < start_date:
                continue
            if end_date and date_utc > end_date:
                continue
            event_name = (row.get("event_name") or row.get("event") or "").strip()
            event_id = (row.get("event_id") or "").strip() or f"{slug}-{date_utc}"
            canonical_url = (row.get("canonical_url") or "").strip() or (
                f"https://tradinglookup.com/economic-calendar/{slug}/"
                if slug
                else "https://tradinglookup.com/economic-calendar/"
            )
            out.append(
                MacroReleaseRecord(
                    event_id=event_id,
                    event_slug=slug,
                    event_name=event_name,
                    period=(row.get("period") or "").strip(),
                    date_utc=date_utc,
                    datetime_utc=_parse_macro_datetime(row),
                    agency=(row.get("agency") or "").strip(),
                    impact=(row.get("impact") or "").strip().lower(),
                    source_url=(row.get("source_url") or "").strip(),
                    canonical_url=canonical_url,
                )
            )
        return out

    def fetch_market_holidays(
        self,
        *,
        exchange: str = "",
        start_date: str = "",
        end_date: str = "",
    ) -> list[ExchangeHolidayRecord]:
        """Load verified exchange holiday and early-close schedules."""
        payload = json.loads(_read_text(self.market_calendar_url, timeout=self.timeout))
        target = exchange.lower().strip()
        out: list[ExchangeHolidayRecord] = []
        for m in payload.get("markets", []):
            slug = str(m.get("slug", "")).lower()
            if target and slug != target:
                continue
            for day in m.get("days", []):
                d = str(day.get("date", ""))
                if start_date and d < start_date:
                    continue
                if end_date and d > end_date:
                    continue
                out.append(
                    ExchangeHolidayRecord(
                        market_slug=slug,
                        exchange_name=str(m.get("name", "")),
                        tz=str(m.get("tz", "")),
                        date=d,
                        kind=str(day.get("kind", "")),
                        holiday_name=str(day.get("name", "")),
                        local_time=str(day.get("time", "")),
                        source_url=str(day.get("source_url", "")),
                        checked_at=str(day.get("checked_at", "")),
                    )
                )
        return out

    def fetch_prop_costs(
        self,
        *,
        market: str = "",
        account_size_usd: Optional[float] = None,
    ) -> list[PropCostRecord]:
        """Load verified prop-firm all-in costs (supports prop-costs.csv 5-col and prop-costs-full.csv 14-col)."""
        raw = _read_text(self.prop_costs_url, timeout=self.timeout)
        reader = csv.DictReader(io.StringIO(raw))
        target_mkt = market.lower().strip()
        out: list[PropCostRecord] = []
        for row in reader:
            mkt = (row.get("market") or "").strip().lower()
            if target_mkt and mkt != target_mkt:
                continue
            size_raw = (row.get("account_size_usd") or row.get("account_size") or "").strip()
            size = float(size_raw) if size_raw else None
            if account_size_usd is not None and size != float(account_size_usd):
                continue
            cost_raw = (row.get("true_cost_usd") or row.get("true_all_in_cost_usd") or "").strip()
            if not cost_raw:
                continue
            true_cost = float(cost_raw)
            eval_raw = (row.get("eval_price_usd") or row.get("headline_fee_usd") or "").strip()
            eval_price = float(eval_raw) if eval_raw else true_cost
            act_raw = (row.get("activation_fee_usd") or "").strip()
            activation_fee = float(act_raw) if act_raw else max(0.0, round(true_cost - eval_price, 2))
            firm_name = (row.get("firm_name") or row.get("firm") or "").strip()
            size_label = _format_account_size(size)
            plan = (row.get("plan") or "").strip() or size_label
            firm_plan = (row.get("firm_plan") or "").strip() or (f"{firm_name} {plan}".strip() if firm_name else plan)
            firm_slug = (row.get("firm_slug") or "").strip() or _slugify(firm_name)
            checked_at = (row.get("checked_at") or row.get("last_checked") or "").strip()
            canonical_url = (row.get("canonical_url") or "https://tradinglookup.com/prop-firms/").strip()
            out.append(
                PropCostRecord(
                    firm_plan=firm_plan,
                    firm_slug=firm_slug,
                    firm_name=firm_name,
                    market=mkt,
                    plan=plan,
                    account_size_usd=size,
                    eval_price_usd=eval_price,
                    activation_fee_usd=activation_fee,
                    true_cost_usd=true_cost,
                    billing=(row.get("billing") or "").strip(),
                    checked_at=checked_at,
                    canonical_url=canonical_url,
                )
            )
        out.sort(key=lambda r: (r.true_cost_usd, r.firm_name))
        return out

    @staticmethod
    def is_blackout_window(
        dt_utc: datetime,
        events: Iterable[MacroReleaseRecord],
        *,
        pre_minutes: int = 5,
        post_minutes: int = 5,
    ) -> Optional[MacroReleaseRecord]:
        """Return the matching release if `dt_utc` falls inside [release - pre, release + post]."""
        ts = dt_utc.astimezone(timezone.utc) if dt_utc.tzinfo else dt_utc.replace(tzinfo=timezone.utc)
        pre = timedelta(minutes=pre_minutes)
        post = timedelta(minutes=post_minutes)
        for ev in events:
            if ev.datetime_utc is None:
                continue
            if ev.datetime_utc - pre <= ts <= ev.datetime_utc + post:
                return ev
        return None
