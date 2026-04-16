# Project Status - Last Updated April 15, 2026

## What We're Building
Automated futures trading bots for Micro Silver (SIL) and Micro Gold (MGC) using:
- Databento for 1-second market data streaming
- Tradovate for DMA order execution (direct to CME)
- Chicago VPS for low-latency (<1ms to CME)
- Elephant bar breakout strategy with trend filter

## Current State

### SIL Baseline Bot (PRIMARY)
- **Status**: Running on demo on Chicago VPS
- **Execution**: Tradovate REST + WebSocket
- **Strategy**: 5-tick entry, 40-tick trail, 15-tick profit lock, 10-tick tight trail
- **Edge**: $50-$118/trade depending on market regime
- **Slippage tolerance**: ~20 ticks before breakeven
- **Next step**: Stable demo session, then live with small size

### MGC Baseline Bot
- **Status**: Backtested, not deployed
- **Edge**: $10-$17/trade - too thin for live with current slippage
- **Next step**: Monitor, may deploy if slippage improves

### Rithmic Integration
- **Status**: Code written, waiting on API approval (submitted April 10)
- **Purpose**: Alternative to Tradovate, potentially lower latency

### Runtime Hardening
- **Status**: Live entry points now bootstrap broker modules from `bot/execution`
- **Behavior**: Missing broker imports or dependencies fail fast unless `--paper-only` is set
- **Purpose**: Prevent silent paper-mode fallback on clean checkouts or broken environments

### Webull Runtime
- **Status**: `metals_mgc_production.py`, `metals_sil_production.py`, and `metals_unified_paper.py` now share the `webull_metals_trade_v2` execution layer
- **Behavior**: Webull live entries use the V2 limit-entry plus market-stop flow and start the event stream during startup sync
- **Purpose**: Remove the stale legacy Webull import path and keep the Webull bots on one supported execution stack

### Repo Setup
- **Status**: Root dependency manifests now exist for base runtime and the optional Rithmic stack
- **Behavior**: `requirements.txt` covers Databento, backtests, and Tradovate/Webull bots; `requirements-rithmic.txt` adds `async_rithmic`
- **Purpose**: Give clean clones an authoritative install path instead of relying on scattered script comments

### Deployment Scripts
- **Status**: Deploy scripts now copy the current `bot/production` and `bot/execution` layout instead of stale flat-file names
- **Behavior**: Remote services use one systemd `EnvironmentFile`, safe default live settings, and the correct execution modules
- **Purpose**: Keep Oracle deploys aligned with the current runtime bootstrap and remove broken references to deleted files

### Market Data Routing
- **Status**: Databento live bots now route ticks by subscribed symbol mapping instead of price thresholds
- **Behavior**: Routing uses the client symbology map from `instrument_id` to the requested raw symbol, with no `c > 500` fallback
- **Purpose**: Prevent bad data or future instrument additions from being routed to the wrong tracker

### CLI Portability
- **Status**: Production CLI output now uses console-safe printing
- **Behavior**: `--status` and test commands replace unsupported characters on non-UTF-8 terminals instead of raising `UnicodeEncodeError`
- **Purpose**: Keep local inspection commands usable on default Windows consoles

### Regression Test CI
- **Status**: Repo now includes lightweight smoke coverage plus deterministic trade-logic regression tests and a GitHub Actions workflow
- **Behavior**: CI installs `requirements.txt`, compiles runtime targets, and runs representative `--status` checks plus stop/force-close regression cases on Ubuntu and Windows
- **Purpose**: Catch regressions in runtime imports, console safety, and core exit behavior before deploys

### Open Work
- **Status**: Remaining work is now mostly about depth, not repo breakage
- **Next priorities**: broker credential rotation if still pending, post-deploy host verification, stricter backtest data validation, broader strategy regression coverage, and reducing duplicated production logic
- **Reference**: See `docs/AUDIT_REMEDIATION.md` for the remediation log and backlog

## Architecture
```
Databento (1s OHLCV) -> Bot Logic (elephant detection + trend filter) -> Tradovate API (market orders)
                                                                     |
                                                                     -> Discord alerts
                                                                     -> Paper tracker
```

## Key Parameters (SIL Baseline)
- entry_ticks: 5 (minimum elephant bar size)
- long_trail_ticks: 40 (initial trailing stop)
- short_trail_ticks: 40
- be_at_ticks: 10 (breakeven trigger)
- lock_at_ticks: 15 (profit lock trigger)
- lock_stop_ticks: 15 (minimum profit locked)
- tight_trail_ticks: 10 (trail tightens after profit lock)
- trend_lookback: 15 (minutes for trend calculation)
- trend_threshold: 30% (score needed for directional filter)

## Key Parameters (MGC Baseline)
- Same as SIL except:
- short_trail_ticks: 35
- trend_threshold: 55%
