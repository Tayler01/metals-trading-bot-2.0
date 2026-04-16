# CLAUDE.md

Project memory for Claude Code in this repository. Keep this file concise, specific, and current.

## Project Summary
- Repo purpose: automated futures trading bots for CME Micro Silver (`SIL`) and Micro Gold (`MGC`).
- Strategy: elephant bar breakout with a 15-minute trend filter.
- Market data: Databento 1-second OHLCV.
- Execution layers: Tradovate, Webull V2, and Rithmic.
- Safety posture: treat all broker, position, and live-trading changes as high risk.

## Development Environment
- Use Python 3.9+ in a virtual environment.
- Install base dependencies with `pip install -r requirements.txt`.
- Install Rithmic extras only when needed with `pip install -r requirements-rithmic.txt`.
- Use `config/.env.template` as the canonical variable list.
- Preferred local secret file is `config/.env`.
- Direct production script runs load `.env` from `bot/production/`.
- Execution layers load `.env` from `bot/execution/`.
- `scripts/fetch_april_data.py` reads `config/.env` first, then repo-root `.env`.
- Exported shell variables override file-loaded values.

## Common Commands
- Run the repo test suite: `python -m unittest discover -s tests -v`
- SIL Tradovate status: `python bot/production/metals_sil_tradovate.py --paper-only --status`
- Override Tradovate status: `python bot/production/metals_override_tradovate.py --paper-only --status`
- SIL Rithmic status: `python bot/production/metals_sil_rithmic.py --paper-only --status`
- SIL Webull status: `python bot/production/metals_sil_production.py --status`
- MGC Webull status: `python bot/production/metals_mgc_production.py --status`
- Unified paper status: `python bot/production/metals_unified_paper.py --paper-only --status`
- Fetch April data: `python scripts/fetch_april_data.py`
- Validate deploy scripts: `bash -n bot/deploy/<script>.sh`

## Architecture Notes
- Production entry points live in `bot/production/`.
- Shared runtime helpers:
  - `bot/production/execution_bootstrap.py`
  - `bot/production/runtime_helpers.py`
- Broker execution layers live in `bot/execution/`.
- Primary execution files:
  - `bot/execution/tradovate_trader.py`
  - `bot/execution/webull_metals_trade_v2.py`
  - `bot/execution/rithmic_metals_trade.py`
- Research and backtests live in `bot/backtest/`.
- Production logs write to `bot/production/logs/`.
- Tracker state files are written beside the production entry points and are gitignored.

## Claude Code Guidelines
- Keep live trading off by default.
- `LIVE_TRADING_ENABLED` should remain `false` in templates and sample configs unless the user explicitly asks otherwise.
- `MAX_LIVE_TRADES` should stay at `0` in safe defaults.
- For Tradovate validation, keep `TRADOVATE_LIVE=false` until demo verification is complete.
- Never commit API keys, passwords, tokens, webhook URLs, account IDs, or SSH key paths.
- Do not reintroduce silent broker fallback. Live runs must fail fast if a required broker dependency is missing. `--paper-only` is the only acceptable bypass.
- Do not reintroduce unsafe Tradovate close behavior. Use `liquidatePosition`, not opposite-direction `placeOrder`, for flattening logic.
- Do not reintroduce price-threshold routing such as `c > 500`; Databento routing must stay symbol-based.
- Do not guess about broker state. When state is uncertain, halt safely and surface the issue.

## Code Style And Workflow
- Prefer small, explicit edits that preserve safe defaults.
- Treat broker execution, position reconciliation, and stop logic as safety-critical.
- If you change strategy or stop behavior, add or update deterministic regression coverage in `tests/test_trade_logic.py`.
- If you change runtime/bootstrap behavior, confirm `tests/test_smoke.py` still reflects the intended startup path.
- If code and comments disagree, update whichever one is wrong in the same pass.

## Documentation Expectations
- Update docs when behavior changes.
- Minimum docs to review after meaningful changes:
  - `README.md`
  - `docs/SETUP.md`
  - `docs/ARCHITECTURE.md`
  - `docs/OPERATIONS.md`
  - `docs/PROJECT_STATUS.md`
  - `docs/BUG_LOG.md` when fixing a defect
  - `docs/AUDIT_REMEDIATION.md` when changing the remediation story or backlog

## Validation Expectations
- Minimum validation after code changes: `python -m unittest discover -s tests -v`
- Also run when relevant:
  - `python bot/production/<entry_point>.py --status`
  - `python bot/production/<entry_point>.py --paper-only --status`
  - `python -m compileall <changed_python_files>`
  - `bash -n bot/deploy/<script>.sh`

## Current Priorities
- External credential rotation if any exposed values are still live.
- Real host-level post-deploy smoke checks.
- Stronger backtest data validation for duplicates, mixed contracts, and bad bars.
- Broader strategy regression coverage.
- Less duplicated production logic across bot variants.
