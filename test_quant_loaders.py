"""Offline unit tests for all 5 TradingLookup quant framework data-loader kits.

Verifies both the default live 5-column static endpoints (`fomc-blackouts.csv`,
`prop-costs.csv`) and the extended 14/16-column schemas (`next-macro-events.csv`,
`economic-calendar.csv`, `prop-costs-full.csv`), plus the VectorBT Jupyter notebook.

Run:
    python3 -m unittest discover -s packages/quant-loaders -p "test_*.py" -v
"""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

KIT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = KIT_ROOT.parent.parent
PUBLIC_LIVE_DIR = REPO_ROOT / "site" / "public" / "data" / "live"
DIST_DIR = REPO_ROOT / "site" / "dist"

for sub in ("openbb", "freqtrade", "nautilustrader", "vectorbt", "quantconnect-lean"):
    sys.path.insert(0, str(KIT_ROOT / sub))

from tradinglookup_provider import (  # noqa: E402
    FOMC_BLACKOUTS_CSV_URL,
    MARKET_CALENDAR_JSON_URL,
    PROP_COSTS_CSV_URL,
    TradingLookupOpenBBProvider,
)
from tradinglookup_blackout_mixin import TradingLookupNewsBlackoutMixin  # noqa: E402
from tradinglookup_calendar_actor import (  # noqa: E402
    TradingLookupActorConfig,
    TradingLookupCalendarActor,
)
from tradinglookup_masks import (  # noqa: E402
    apply_tradinglookup_filters,
    load_exchange_holidays,
    load_macro_release_times,
    load_prop_costs,
)
from tradinglookup_custom_data import (  # noqa: E402
    TradingLookupBlackoutHelper,
    TradingLookupExchangeHoliday,
    TradingLookupMacroEvent,
    TradingLookupPropCost,
)


def _resolve_fixtures(tmp_dir: Path) -> dict[str, Path]:
    """Use committed static CSVs + built site/dist endpoints when present, else verified repo data."""
    live_fomc = PUBLIC_LIVE_DIR / "fomc-blackouts.csv"
    live_prop = PUBLIC_LIVE_DIR / "prop-costs.csv"
    published_econ = REPO_ROOT / "data" / "published" / "economic-calendar.csv"

    built_macro_ext = DIST_DIR / "data" / "live" / "next-macro-events.csv"
    built_cal_json = DIST_DIR / "data" / "market-calendar.json"
    built_cal_csv = DIST_DIR / "data" / "market-calendar.csv"
    built_prop_ext = DIST_DIR / "data" / "live" / "prop-costs-full.csv"

    if built_macro_ext.exists():
        macro_ext = built_macro_ext
    else:
        macro_ext = tmp_dir / "next-macro-events.csv"
        with published_econ.open(encoding="utf-8", newline="") as fh:
            rows = [
                r for r in csv.DictReader(fh)
                if r.get("event_slug") in {"fomc", "us-cpi", "us-nfp"} and (r.get("date") or "") >= "2026-12-11"
            ]
        with macro_ext.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow([
                "event_id", "event_slug", "event_name", "period", "date_utc", "time_utc",
                "datetime_utc", "time_local", "tz", "agency", "impact", "checked_at",
                "source_url", "canonical_url",
            ])
            for r in rows:
                dt_utc = r.get("datetime_utc") or ""
                time_utc = dt_utc.split("T")[1] if "T" in dt_utc else ""
                w.writerow([
                    r["event_id"], r["event_slug"], r["event_name"], r["period"], r["date"], time_utc,
                    dt_utc, r["time_local"], r["tz"], r["agency"], r["impact"], r["checked_at"],
                    r["source_url"], f"https://tradinglookup.com/economic-calendar/{r['event_slug']}/",
                ])

    if built_cal_json.exists() and built_cal_csv.exists():
        cal_json = built_cal_json
        cal_csv = built_cal_csv
    else:
        cal_json = tmp_dir / "market-calendar.json"
        cal_csv = tmp_dir / "market-calendar.csv"
        hours = json.loads((REPO_ROOT / "data" / "published" / "market-hours.json").read_text(encoding="utf-8"))
        nyse = next(x for x in hours["exchanges"] if x["slug"] == "nyse")
        nyse_days = [
            {
                "date": h["date"],
                "kind": "closed",
                "name": h["name"],
                "time": "",
                "source_url": "https://www.nyse.com/markets/hours-calendars",
                "checked_at": "2026-12-01",
            }
            for h in nyse.get("holidays", [])
        ]
        cal_json.write_text(
            json.dumps({"markets": [{"slug": "nyse", "name": nyse["name"], "tz": nyse["tz"], "days": nyse_days}]}),
            encoding="utf-8",
        )
        with cal_csv.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["market", "name", "country", "tz", "date", "kind", "holiday", "local_time", "source_url", "checked_at"])
            for d in nyse_days:
                w.writerow(["nyse", nyse["name"], "US", nyse["tz"], d["date"], d["kind"], d["name"], "", d["source_url"], d["checked_at"]])

    if built_prop_ext.exists():
        prop_ext = built_prop_ext
    else:
        prop_ext = tmp_dir / "prop-costs-full.csv"
        with prop_ext.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow([
                "firm_plan", "firm_slug", "firm_name", "market", "plan", "account_size_usd",
                "eval_price_usd", "activation_fee_usd", "true_cost_usd", "billing",
                "profit_split", "drawdown_type", "checked_at", "canonical_url",
            ])
            w.writerow([
                "MyFundedFutures Builder 50K", "mffu", "MyFundedFutures", "futures", "Builder 50K", 50000,
                153, 0, 153, "monthly", "90/10", "EOD trailing", "2026-12-08", "https://tradinglookup.com/prop-firms/mffu/",
            ])

    return {
        "fomc_live_csv": live_fomc,
        "prop_live_csv": live_prop,
        "econ_full_csv": published_econ,
        "macro_ext_csv": macro_ext,
        "cal_json": cal_json,
        "cal_csv": cal_csv,
        "prop_ext_csv": prop_ext,
    }


def apex_ledger_row() -> dict[str, str]:
    """Apex moves its prices often, so the expected figures come from the ledger."""
    with open(REPO_ROOT / "data" / "published" / "futures-prop-us.csv", newline="", encoding="utf-8") as fh:
        return next(r for r in csv.DictReader(fh) if r["firm_slug"] == "apex" and r["plan"] == "Intraday Trail 25K")


class QuantLoadersTestSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.fx = _resolve_fixtures(Path(cls._tmp.name))

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_default_live_urls_match_production_endpoints(self) -> None:
        provider = TradingLookupOpenBBProvider()
        self.assertEqual(provider.macro_url, "https://tradinglookup.com/data/live/fomc-blackouts.csv")
        self.assertEqual(provider.market_calendar_url, "https://tradinglookup.com/data/market-calendar.json")
        self.assertEqual(provider.prop_costs_url, "https://tradinglookup.com/data/live/prop-costs.csv")
        self.assertEqual(FOMC_BLACKOUTS_CSV_URL, provider.macro_url)
        self.assertEqual(MARKET_CALENDAR_JSON_URL, provider.market_calendar_url)
        self.assertEqual(PROP_COSTS_CSV_URL, provider.prop_costs_url)

        cfg = TradingLookupActorConfig()
        self.assertEqual(cfg.macro_source, "https://tradinglookup.com/data/live/fomc-blackouts.csv")
        self.assertEqual(cfg.prop_costs_source, "https://tradinglookup.com/data/live/prop-costs.csv")

        now = datetime(2026, 12, 12, tzinfo=timezone.utc)
        self.assertEqual(
            TradingLookupMacroEvent().GetSource(SimpleNamespace(Symbol="TL_MACRO"), now, False).Source,
            "https://tradinglookup.com/data/live/fomc-blackouts.csv",
        )
        self.assertEqual(
            TradingLookupExchangeHoliday().GetSource(SimpleNamespace(Symbol="TL_HOL"), now, False).Source,
            "https://tradinglookup.com/data/market-calendar.csv",
        )
        self.assertEqual(
            TradingLookupPropCost().GetSource(SimpleNamespace(Symbol="TL_PROP"), now, False).Source,
            "https://tradinglookup.com/data/live/prop-costs.csv",
        )

    def test_openbb_provider_live_5col_and_extended_schemas(self) -> None:
        # 1. Default 5-column live schemas (fomc-blackouts.csv + prop-costs.csv)
        live_provider = TradingLookupOpenBBProvider(
            macro_url=self.fx["fomc_live_csv"],
            market_calendar_url=self.fx["cal_json"],
            prop_costs_url=self.fx["prop_live_csv"],
        )
        q = live_provider.transform_query({"event_slugs": ["FOMC", "US-CPI"], "market": "FUTURES"})
        self.assertEqual(q["event_slugs"], ["fomc", "us-cpi"])
        self.assertEqual(q["market"], "futures")

        all_events = live_provider.fetch_macro_events()
        self.assertGreaterEqual(len(all_events), 50)
        core_events = live_provider.fetch_macro_events(event_slugs=["fomc", "us-cpi", "us-nfp"])
        self.assertGreaterEqual(len(core_events), 25)
        self.assertTrue(all(e.datetime_utc is not None for e in core_events))
        first_timed = core_events[0]
        self.assertIsNotNone(live_provider.is_blackout_window(first_timed.datetime_utc, core_events))
        self.assertIsNone(live_provider.is_blackout_window(first_timed.datetime_utc + timedelta(hours=3), core_events))

        holidays = live_provider.fetch_market_holidays(exchange="nyse")
        self.assertTrue(any(h.date == "2026-12-25" and h.kind == "closed" for h in holidays))

        costs_50k = live_provider.fetch_prop_costs(account_size_usd=50000)
        self.assertGreaterEqual(len(costs_50k), 10)
        self.assertTrue(all(c.true_cost_usd > 0 and c.firm_plan for c in costs_50k))
        # The activation fee is worked out from the headline price and the all-in cost
        apex_25k = [c for c in live_provider.fetch_prop_costs(account_size_usd=25000) if c.firm_name == "Apex Trader Funding"]
        self.assertEqual(len(apex_25k), 1)
        self.assertEqual(apex_25k[0].activation_fee_usd, float(apex_ledger_row()["plan_activation_fee_usd"]))

        # 2. Extended 14-column / 16-column schemas
        ext_provider = TradingLookupOpenBBProvider(
            macro_url=self.fx["macro_ext_csv"],
            market_calendar_url=self.fx["cal_json"],
            prop_costs_url=self.fx["prop_ext_csv"],
        )
        ext_events = ext_provider.fetch_macro_events(event_slugs=["fomc", "us-cpi", "us-nfp"])
        self.assertGreaterEqual(len(ext_events), 10)
        ext_costs = ext_provider.fetch_prop_costs(market="futures", account_size_usd=50000)
        self.assertGreaterEqual(len(ext_costs), 1)

        econ_provider = TradingLookupOpenBBProvider(macro_url=self.fx["econ_full_csv"])
        self.assertGreaterEqual(len(econ_provider.fetch_macro_events()), 100)

    def test_freqtrade_blackout_mixin(self) -> None:
        class DemoStrategy(TradingLookupNewsBlackoutMixin):
            tl_macro_source = self.fx["fomc_live_csv"]
            tl_holiday_source = self.fx["cal_json"]
            tl_prop_costs_source = self.fx["prop_live_csv"]
            tl_blackout_pre_minutes = 5
            tl_blackout_post_minutes = 5
            tl_holiday_exchange = "nyse"

        strat = DemoStrategy()
        events = strat.load_tradinglookup_macro_events()
        self.assertGreaterEqual(len(events), 50)
        target = events[0].release_utc

        self.assertFalse(
            strat.confirm_trade_entry("BTC/USDT", "market", 0.1, 90000.0, "GTC", target - timedelta(minutes=3), None, "long")
        )
        self.assertTrue(
            strat.confirm_trade_entry("BTC/USDT", "market", 0.1, 90000.0, "GTC", target + timedelta(minutes=30), None, "long")
        )
        self.assertFalse(
            strat.confirm_trade_entry(
                "BTC/USDT", "market", 0.1, 90000.0, "GTC", datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc), None, "long"
            )
        )
        self.assertTrue(
            strat.confirm_trade_exit("BTC/USDT", None, "market", 0.1, 90000.0, "GTC", "stop_loss", target)
        )
        self.assertEqual(strat.load_tradinglookup_prop_cost("Topstep", 50000), 95.0)
        apex = apex_ledger_row()
        all_in = float(apex["eval_list_price_usd"]) + float(apex["plan_activation_fee_usd"])
        self.assertEqual(strat.load_tradinglookup_prop_cost("apex-trader-funding", 25000), all_in)

    def test_nautilustrader_actor(self) -> None:
        actor = TradingLookupCalendarActor(
            TradingLookupActorConfig(
                macro_source=self.fx["fomc_live_csv"],
                market_calendar_source=self.fx["cal_json"],
                prop_costs_source=self.fx["prop_live_csv"],
                pre_blackout_minutes=5,
                post_blackout_minutes=5,
                venue_slug="nyse",
            )
        )
        actor.on_start()
        self.assertGreaterEqual(len(actor.calendar_filter.windows), 50)
        first = actor.calendar_filter.windows[0]
        self.assertTrue(actor.is_trading_halted(first.release_ns))
        self.assertTrue(actor.is_trading_halted(first.start_ns))
        self.assertFalse(actor.is_trading_halted(first.end_ns + 60 * 1_000_000_000))
        self.assertTrue(actor.is_trading_halted(datetime(2026, 12, 25, 16, 0, tzinfo=timezone.utc)))
        self.assertIsNotNone(actor.calendar_filter.next_blackout(datetime(2026, 12, 11, tzinfo=timezone.utc)))
        self.assertEqual(actor.prop_plan_true_cost("Topstep 50K"), 95.0)

    def test_vectorbt_masks_live_and_extended(self) -> None:
        releases = load_macro_release_times(self.fx["fomc_live_csv"])
        fomc_only = load_macro_release_times(self.fx["fomc_live_csv"], event_slugs=["fomc"])
        holidays = load_exchange_holidays("nyse", self.fx["cal_json"])
        costs_live = load_prop_costs(self.fx["prop_live_csv"], account_size_usd=50000)
        costs_ext = load_prop_costs(self.fx["prop_ext_csv"], market="futures")

        self.assertGreaterEqual(len(releases), 50)
        self.assertGreaterEqual(len(fomc_only), 8)
        self.assertIn("2026-12-25", holidays)
        self.assertGreaterEqual(len(costs_live), 10)
        self.assertGreaterEqual(len(costs_ext), 1)

        t0 = releases[0]
        bars = [
            t0 - timedelta(minutes=10),
            t0 - timedelta(minutes=2),
            t0 + timedelta(minutes=2),
            t0 + timedelta(minutes=15),
            datetime(2026, 12, 25, 14, 0, tzinfo=timezone.utc),
        ]
        filtered = apply_tradinglookup_filters(
            bars,
            [True, True, True, True, True],
            release_times=releases,
            holiday_dates=holidays,
            pre_minutes=5,
            post_minutes=5,
        )
        self.assertEqual(filtered, [True, False, False, True, False])

    def test_quantconnect_lean_custom_data_all_schemas(self) -> None:
        now = datetime(2026, 12, 12, tzinfo=timezone.utc)
        cfg = SimpleNamespace(Symbol="TL_MACRO")

        # 1. Default 5-column fomc-blackouts.csv
        macro = TradingLookupMacroEvent()
        helper = TradingLookupBlackoutHelper(pre_minutes=5, post_minutes=5)
        for line in self.fx["fomc_live_csv"].read_text(encoding="utf-8").splitlines():
            item = macro.Reader(cfg, line, now, False)
            if item is not None:
                helper.ingest(item)
        self.assertGreaterEqual(len(helper.events), 50)
        self.assertTrue(helper.is_blackout(helper.events[0].Time))
        self.assertFalse(helper.is_blackout(helper.events[0].Time + timedelta(hours=1)))

        # 2. Extended 14-column next-macro-events.csv & 16-column economic-calendar.csv
        ext_items = [
            macro.Reader(cfg, line, now, False)
            for line in self.fx["macro_ext_csv"].read_text(encoding="utf-8").splitlines()
        ]
        self.assertGreaterEqual(len([x for x in ext_items if x is not None]), 10)

        econ_items = [
            macro.Reader(cfg, line, now, False)
            for line in self.fx["econ_full_csv"].read_text(encoding="utf-8").splitlines()
        ]
        self.assertGreaterEqual(len([x for x in econ_items if x is not None]), 100)

        # 3. Exchange holidays CSV
        hol = TradingLookupExchangeHoliday()
        hol_items = [
            hol.Reader(SimpleNamespace(Symbol="TL_HOL"), line, now, False)
            for line in self.fx["cal_csv"].read_text(encoding="utf-8").splitlines()
        ]
        hol_items = [x for x in hol_items if x is not None]
        self.assertTrue(any(x["market"] == "nyse" and x["kind"] == "closed" for x in hol_items))

        # 4. Both 5-column prop-costs.csv and 14-column prop-costs-full.csv
        prop = TradingLookupPropCost()
        live_prop_items = [
            prop.Reader(SimpleNamespace(Symbol="TL_PROP"), line, now, False)
            for line in self.fx["prop_live_csv"].read_text(encoding="utf-8").splitlines()
        ]
        live_prop_items = [x for x in live_prop_items if x is not None]
        self.assertGreaterEqual(len(live_prop_items), 100)
        self.assertTrue(any(x["firm_plan"] == "Topstep 50K" and x.Value == 95.0 for x in live_prop_items))

        ext_prop_items = [
            prop.Reader(SimpleNamespace(Symbol="TL_PROP"), line, now, False)
            for line in self.fx["prop_ext_csv"].read_text(encoding="utf-8").splitlines()
        ]
        ext_prop_items = [x for x in ext_prop_items if x is not None]
        self.assertGreaterEqual(len(ext_prop_items), 1)
        self.assertGreater(ext_prop_items[0].Value, 0.0)

    def test_vectorbt_notebook_is_valid_nbformat_and_compiles(self) -> None:
        nb_path = KIT_ROOT / "vectorbt" / "TradingLookupMacroBlackoutFilter.ipynb"
        self.assertTrue(nb_path.exists(), f"Missing VectorBT notebook: {nb_path}")
        raw = nb_path.read_text(encoding="utf-8")
        nb = json.loads(raw)

        self.assertEqual(nb.get("nbformat"), 4)
        cells = nb.get("cells", [])
        self.assertGreaterEqual(len(cells), 6)

        code_cells = [c for c in cells if c.get("cell_type") == "code"]
        self.assertGreaterEqual(len(code_cells), 4)
        for idx, cell in enumerate(code_cells):
            src = "".join(cell.get("source", []))
            compile(src, f"{nb_path.name}#cell-{idx}", "exec")

        for url in (
            "https://tradinglookup.com/data/live/fomc-blackouts.csv",
            "https://tradinglookup.com/data/market-calendar.json",
            "https://tradinglookup.com/data/live/prop-costs.csv",
        ):
            self.assertIn(url, raw)

        self.assertNotIn("/go/", raw)


if __name__ == "__main__":
    unittest.main()
