# Architecture

## System Overview

```text
Databento stream or historical data
    -> bot/production entry point
    -> InstrumentTracker state machine
    -> broker execution layer (Tradovate / Webull / Rithmic)
    -> Discord alerts, state files, rotating logs
```

## Core Concepts
- **InstrumentTracker**: maintains open trades, stop progression, daily stats, and state-file persistence for one instrument.
- **PaperTrade**: in-memory representation of an open or closed trade with stop, profit-lock, and audit metadata.
- **Production entry point**: owns Databento subscription, tracker lifecycle, broker sync, CLI flags, and alerting.
- **Execution layer**: broker-specific authentication, order placement, position polling, and orphan detection.

## Production Entry Points
| File | Broker | Role |
| --- | --- | --- |
| `bot/production/metals_sil_tradovate.py` | Tradovate | Primary baseline runtime; typically used for SIL deployment |
| `bot/production/metals_override_tradovate.py` | Tradovate | Override variant with aggressive lock behavior |
| `bot/production/metals_sil_rithmic.py` | Rithmic | Baseline runtime for the Rithmic integration path |
| `bot/production/metals_override_rithmic.py` | Rithmic | Override runtime for Rithmic |
| `bot/production/metals_sil_production.py` | Webull V2 | SIL-focused Webull production runtime |
| `bot/production/metals_mgc_production.py` | Webull V2 | MGC-focused Webull production runtime |
| `bot/production/metals_unified_paper.py` | Webull V2 / paper | Unified paper harness and shared paper workflow |

## Shared Runtime Helpers
- `bot/production/execution_bootstrap.py`: ensures sibling execution modules are importable for direct script runs and raises explicit errors for missing live broker dependencies.
- `bot/production/runtime_helpers.py`: shared console-safe printing and symbol-based Databento tracker routing.

## Broker Execution Layers
| File | Purpose |
| --- | --- |
| `bot/execution/tradovate_trader.py` | Tradovate auth, REST + WebSocket handling, contract-aware position mapping, and safe flattening |
| `bot/execution/webull_metals_trade_v2.py` | Webull V2 order placement, market-stop handling, event stream, and position sync |
| `bot/execution/rithmic_metals_trade.py` | Rithmic async execution, position sync, and broker-side reconciliation |

## Backtest And Research Surface
| File | Purpose |
| --- | --- |
| `bot/backtest/metals_unified_backtest.py` | Main backtest engine for 1-second parquet inputs |
| `bot/backtest/metals_unified_sweep.py` | Parameter sweep harness |
| `bot/backtest/run_april_backtest.py` | April 2026 focused comparison run |
| `bot/backtest/run_q4_backtest.py` | Q4 2025 comparison run |
| `bot/backtest/run_daily_breakdown.py` | Daily breakdown reports |
| `bot/backtest/run_tight_trail_sweep.py` | Tight-trail parameter sweep |
| `scripts/fetch_april_data.py` | Historical Databento fetch for explicit April contract data |

## Runtime State And Logs
- Production entry points write rotating logs under `bot/production/logs/`.
- Tracker state files are written beside each production entry point, for example:
  - `*_tradovate_state.json`
  - `*_rithmic_state.json`
  - `*_prod_state.json`
  - `*_unified_state.json`
- Generated logs and state files are gitignored.

## Safety Layers Added During The Audit Pass
- Live broker imports fail fast instead of silently degrading to paper mode.
- Tradovate exits use `liquidatePosition` rather than opposite-direction `placeOrder`.
- Tradovate position reconciliation maps by `contractId`.
- Databento routing uses subscribed symbol mapping instead of price thresholds.
- Production CLI output uses console-safe printing on non-UTF-8 terminals.
- Regression tests cover fill-adjusting, TP-limit pending, breakeven floor, and forced-close accounting.

## Test Surface
- `tests/test_smoke.py`: startup, `--status`, console safety, and Databento routing smoke checks.
- `tests/test_trade_logic.py`: deterministic trade-state regression coverage for stop and forced-close behavior.
- `.github/workflows/smoke.yml`: GitHub Actions workflow that runs the repo test suite on Windows and Ubuntu.
