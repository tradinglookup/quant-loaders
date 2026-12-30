# TradingLookup Quant Framework Data-Loader Kits (CC BY 4.0)

Self-contained, zero-API-key Python data-loader modules, runnable example scripts, and a VectorBT Jupyter notebook for 5 major open-source algorithmic trading frameworks. Every kit pulls verified CC BY 4.0 CSV/JSON endpoints live on TradingLookup (`https://tradinglookup.com/data/`):

### Primary Live Production Endpoints (Default)
- **High-impact US macro blackout schedule (FOMC, CPI, NFP, GDP, PCE, Retail Sales — UTC):** `https://tradinglookup.com/data/live/fomc-blackouts.csv`
- **Global exchange trading hours & verified holiday calendar (36 markets):** `https://tradinglookup.com/data/market-calendar.json` & `https://tradinglookup.com/data/market-calendar.csv`
- **Prop-firm all-in evaluation costs (headline fee + activation fee, no third-party promo codes):** `https://tradinglookup.com/data/live/prop-costs.csv`

### Optional Extended Endpoints (Also Supported by Every Parser)
- **Full global economic calendar (240+ rows):** `https://tradinglookup.com/data/economic-calendar.csv`
- **Upcoming FOMC / US CPI / US NFP schedule (extended metadata):** `https://tradinglookup.com/data/live/next-macro-events.csv`
- **Full prop-firm plan catalog (900+ plans with market, billing, profit split, drawdown type):** `https://tradinglookup.com/data/live/prop-costs-full.csv`

> **License:** Code is MIT; underlying TradingLookup data is CC BY 4.0. Reference data only, not financial advice.

---

## Included Framework Kits

| Directory | Framework | Key Capabilities | Live Verification Command (add `--dist site/dist` for offline) |
|---|---|---|---|
| `openbb/` | OpenBB Platform | `TradingLookupOpenBBProvider` (`transform_query`, `fetch_macro_events`, `fetch_market_holidays`, `fetch_prop_costs`, `is_blackout_window`) | `python3 packages/quant-loaders/openbb/example_openbb.py` |
| `freqtrade/` | Freqtrade | `TradingLookupNewsBlackoutMixin` (`confirm_trade_entry` blackout & holiday filter with 6h in-memory TTL cache) | `python3 packages/quant-loaders/freqtrade/example_freqtrade_strategy.py` |
| `nautilustrader/` | NautilusTrader | `TradingLookupCalendarActor` & `TradingLookupCalendarFilter` (nanosecond `ts_event` blackout & holiday checks) | `python3 packages/quant-loaders/nautilustrader/example_nautilus.py` |
| `vectorbt/` | VectorBT | `TradingLookupMacroBlackoutFilter.ipynb` + `tradinglookup_masks.py` (`build_blackout_mask`, `build_holiday_mask`, `apply_tradinglookup_filters`, `load_prop_costs`) | `python3 packages/quant-loaders/vectorbt/example_vectorbt.py` |
| `quantconnect-lean/` | QuantConnect Lean | `PythonData` classes (`TradingLookupMacroEvent`, `TradingLookupExchangeHoliday`, `TradingLookupPropCost`) + `TradingLookupBlackoutHelper` | `python3 packages/quant-loaders/quantconnect-lean/example_lean_algorithm.py` |

### Run Full Local Test & Syntax Check

```bash
python3 -m py_compile packages/quant-loaders/*/*.py packages/quant-loaders/test_quant_loaders.py
python3 -m unittest discover -s packages/quant-loaders -p "test_*.py" -v
```

---

## Upstream Contribution Notes & Draft PR Descriptions

### 1. VectorBT (`polakowo/vectorbt`) — Ready for `.ipynb` Example PR

- **Target Upstream Repo:** `https://github.com/polakowo/vectorbt` (`master`, no CLA / no issue-first gate)
- **Proposed Destination Path:** `examples/TradingLookupMacroBlackoutFilter.ipynb` (copied from `packages/quant-loaders/vectorbt/TradingLookupMacroBlackoutFilter.ipynb`)
- **Draft PR Title:** `examples: add macro news blackout and exchange holiday entry filter notebook`
- **Draft PR Body:**
  ```markdown
  ## Summary
  Adds a self-contained example notebook (`examples/TradingLookupMacroBlackoutFilter.ipynb`) showing how to mask `vbt.Portfolio.from_signals` entry signals around official US macro release timestamps (FOMC, CPI, NFP, GDP, PCE, Retail Sales) and NYSE holiday closures without requiring an API key.

  ## Datasets Used (CC BY 4.0)
  - `https://tradinglookup.com/data/live/fomc-blackouts.csv` — UTC timestamps for high-impact US macro announcements with official agency source URLs.
  - `https://tradinglookup.com/data/market-calendar.json` — verified exchange holiday and early-close schedules.
  - `https://tradinglookup.com/data/live/prop-costs.csv` — optional prop-firm evaluation fee table for funded-account strategy comparisons.

  ## What the Notebook Demonstrates
  1. Loading UTC release timestamps and NYSE closed dates directly into pandas.
  2. Building aligned boolean `macro_blackout` and `exchange_holiday` masks (`pre_minutes=5`, `post_minutes=5`).
  3. Comparing raw vs. filtered signal backtests in `vbt.Portfolio.from_signals` while keeping exits unblocked.
  ```

---

### 2. OpenBB Platform (`OpenBB-finance/OpenBB`) — Standalone Community Extension

- **Upstream Architecture Note:** `OpenBB-finance/OpenBB` (`develop`) requires `uv`-managed extension packages (`pyproject.toml`, `uv.lock`, `openbb_core` TET `Fetcher`/`QueryParams`/`Data` models + tests). Best distributed as a standalone PyPI package (`openbb-tradinglookup`) rather than a monorepo PR.
- **Draft Summary:** Zero-API-key CC BY 4.0 provider sourcing official FOMC/CPI/NFP/GDP/PCE/Retail Sales timestamps (`https://tradinglookup.com/data/live/fomc-blackouts.csv`), exchange holiday schedules (`https://tradinglookup.com/data/market-calendar.json`), and prop-firm all-in costs (`https://tradinglookup.com/data/live/prop-costs.csv`).

---

### 3. NautilusTrader (`nautechsystems/nautilus_trader`) — Issue-First + CLA Required

- **Upstream Policy Note:** Requires `CLA.md` acceptance and prior maintainer discussion in an open issue before submitting a PR to `develop`.
- **Proposed Destination Path (post-issue approval):** `examples/backtest/tradinglookup_calendar_actor.py`
- **Draft Issue / PR Summary:** Lightweight `Actor` (`TradingLookupCalendarActor`) that preloads verified macro release timestamps (`https://tradinglookup.com/data/live/fomc-blackouts.csv`) and exchange holiday schedules (`https://tradinglookup.com/data/market-calendar.json`) at `on_start()` and exposes nanosecond `ts_event` checks (`is_trading_halted(ts_event)`).

---

### 4. QuantConnect Lean (`QuantConnect/Lean`) — Issue-First Required

- **Upstream Policy Note:** `.github/pull_request_template.md` requires an open issue approved by maintainers before opening a feature/example PR against `master`.
- **Proposed Destination Path (post-issue approval):** `Algorithm.Python/CustomDataTradingLookupMacroAlgorithm.py`
- **Draft Issue / PR Summary:** Three `PythonData` custom data readers (`TradingLookupMacroEvent`, `TradingLookupExchangeHoliday`, `TradingLookupPropCost`) backed by `https://tradinglookup.com/data/live/fomc-blackouts.csv`, `https://tradinglookup.com/data/market-calendar.csv`, and `https://tradinglookup.com/data/live/prop-costs.csv`.

---

### 5. Freqtrade (`freqtrade/freqtrade-strategies`) — Self-Hosted Mixin

- **Upstream Policy Note:** Maintainer policy rejects PRs to `freqtrade/freqtrade-strategies` referencing external web endpoints or sites; keep `packages/quant-loaders/freqtrade/` self-hosted in this repository for direct user copy-paste into `user_data/strategies/`.
