"""VectorBT Macro-Blackout Mask, Exchange-Holiday & Prop-Cost Loader (CC BY 4.0).

Generates boolean trading-allowed masks for VectorBT (`vbt.Portfolio.from_signals`)
from TradingLookup's verified high-impact US macro release timestamps (FOMC, CPI, NFP,
GDP, PCE, Retail Sales) and official exchange holiday schedules. Works natively with
pandas/numpy when installed, and falls back to pure Python lists of booleans in
zero-dependency environments.

Reference data only, not financial advice.
Canonical datasets: https://tradinglookup.com/data/
"""
from __future__ import annotations

import csv
import io
import json
import re
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

FOMC_BLACKOUTS_CSV_URL = "https://tradinglookup.com/data/live/fomc-blackouts.csv"
NEXT_MACRO_EVENTS_CSV_URL = "https://tradinglookup.com/data/live/next-macro-events.csv"
ECONOMIC_CALENDAR_CSV_URL = "https://tradinglookup.com/data/economic-calendar.csv"
MACRO_EVENTS_CSV_URL = FOMC_BLACKOUTS_CSV_URL

MARKET_CALENDAR_JSON_URL = "https://tradinglookup.com/data/market-calendar.json"
MARKET_CALENDAR_CSV_URL = "https://tradinglookup.com/data/market-calendar.csv"

PROP_COSTS_CSV_URL = "https://tradinglookup.com/data/live/prop-costs.csv"
PROP_COSTS_FULL_CSV_URL = "https://tradinglookup.com/data/live/prop-costs-full.csv"
USER_AGENT = "tradinglookup-vectorbt-loader/1.1 (+https://tradinglookup.com/data/)"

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


def _read_text(source: str | Path, timeout: float = 15.0) -> str:
    s = str(source)
    if s.startswith("http://") or s.startswith("https://"):
        req = urllib.request.Request(s, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8")
    return Path(source).read_text(encoding="utf-8")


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


def _normalize_dt(ts: Any) -> datetime:
    if hasattr(ts, "to_pydatetime"):
        ts = ts.to_pydatetime()
    if isinstance(ts, str):
        parsed = _parse_utc(ts)
        if parsed is None:
            raise ValueError(f"Unparseable timestamp: {ts!r}")
        return parsed
    if isinstance(ts, datetime):
        return ts.astimezone(timezone.utc) if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    raise TypeError(f"Unsupported timestamp type: {type(ts).__name__}")


def load_macro_release_times(
    source: str | Path = FOMC_BLACKOUTS_CSV_URL,
    *,
    event_slugs: Optional[Iterable[str]] = None,
) -> list[datetime]:
    """Load verified UTC release datetimes (supports fomc-blackouts.csv, next-macro-events.csv, economic-calendar.csv)."""
    allowed = {s.lower() for s in event_slugs} if event_slugs else None
    raw = _read_text(source)
    out: list[datetime] = []
    for row in csv.DictReader(io.StringIO(raw)):
        slug = _normalize_event_slug(row)
        if allowed and slug not in allowed:
            continue
        dt = _parse_macro_datetime(row)
        if dt is not None:
            out.append(dt)
    out.sort()
    return out


def load_exchange_holidays(
    exchange: str = "nyse",
    source: str | Path = MARKET_CALENDAR_JSON_URL,
    *,
    include_early_close: bool = False,
) -> set[str]:
    """Load verified YYYY-MM-DD holiday dates for an exchange slug (e.g. 'nyse', 'nasdaq', 'lse')."""
    payload = json.loads(_read_text(source))
    target = exchange.strip().lower()
    kinds = {"closed", "early_close"} if include_early_close else {"closed"}
    out: set[str] = set()
    for m in payload.get("markets", []):
        if str(m.get("slug", "")).lower() != target:
            continue
        for d in m.get("days", []):
            if d.get("kind") in kinds and d.get("date"):
                out.add(str(d["date"]))
    return out


def load_prop_costs(
    source: str | Path = PROP_COSTS_CSV_URL,
    *,
    market: str = "",
    account_size_usd: Optional[float] = None,
) -> list[dict[str, Any]]:
    """Load verified prop-firm all-in cost rows (supports prop-costs.csv 5-col and prop-costs-full.csv 14-col)."""
    raw = _read_text(source)
    target = market.strip().lower()
    rows: list[dict[str, Any]] = []
    for row in csv.DictReader(io.StringIO(raw)):
        mkt = (row.get("market") or "").strip().lower()
        if target and mkt != target:
            continue
        size_raw = (row.get("account_size_usd") or row.get("account_size") or "").strip()
        size = float(size_raw) if size_raw else None
        if account_size_usd is not None and size != float(account_size_usd):
            continue
        true_raw = (row.get("true_cost_usd") or row.get("true_all_in_cost_usd") or "").strip()
        if not true_raw:
            continue
        true_cost = float(true_raw)
        eval_raw = (row.get("eval_price_usd") or row.get("headline_fee_usd") or "").strip()
        eval_price = float(eval_raw) if eval_raw else true_cost
        act_raw = (row.get("activation_fee_usd") or "").strip()
        activation_fee = float(act_raw) if act_raw else max(0.0, round(true_cost - eval_price, 2))
        firm_name = (row.get("firm_name") or row.get("firm") or "").strip()
        size_label = _format_account_size(size)
        firm_plan = (row.get("firm_plan") or "").strip() or (f"{firm_name} {size_label}".strip() if firm_name else size_label)
        firm_slug = (row.get("firm_slug") or "").strip() or _slugify(firm_name)
        checked_at = (row.get("checked_at") or row.get("last_checked") or "").strip()
        rows.append(
            {
                "firm_plan": firm_plan,
                "firm_slug": firm_slug,
                "firm_name": firm_name,
                "market": mkt,
                "account_size_usd": size,
                "eval_price_usd": eval_price,
                "activation_fee_usd": activation_fee,
                "true_cost_usd": true_cost,
                "checked_at": checked_at,
            }
        )
    return rows


def build_blackout_mask(
    timestamps: Sequence[Any],
    release_times: Sequence[datetime],
    *,
    pre_minutes: int = 5,
    post_minutes: int = 5,
) -> list[bool]:
    """Return True for every bar inside [release - pre_minutes, release + post_minutes]."""
    pre = timedelta(minutes=pre_minutes)
    post = timedelta(minutes=post_minutes)
    windows = [(r - pre, r + post) for r in release_times]
    mask: list[bool] = []
    for ts in timestamps:
        dt = _normalize_dt(ts)
        blocked = any(start <= dt <= end for start, end in windows)
        mask.append(blocked)
    return mask


def build_holiday_mask(
    timestamps: Sequence[Any],
    holiday_dates: set[str],
) -> list[bool]:
    """Return True for every bar falling on a verified exchange closed date."""
    return [_normalize_dt(ts).strftime("%Y-%m-%d") in holiday_dates for ts in timestamps]


def apply_tradinglookup_filters(
    timestamps: Sequence[Any],
    raw_entries: Sequence[bool],
    *,
    release_times: Sequence[datetime],
    holiday_dates: Optional[set[str]] = None,
    pre_minutes: int = 5,
    post_minutes: int = 5,
) -> list[bool]:
    """Mask raw VectorBT entry signals so entries during macro blackouts or holidays become False."""
    blackout = build_blackout_mask(timestamps, release_times, pre_minutes=pre_minutes, post_minutes=post_minutes)
    holidays = build_holiday_mask(timestamps, holiday_dates or set())
    return [bool(sig) and not blk and not hol for sig, blk, hol in zip(raw_entries, blackout, holidays)]
