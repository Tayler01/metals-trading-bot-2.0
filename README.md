# Metals Trading Bot

Automated futures trading bots for Micro Silver (`SIL`) and Micro Gold (`MGC`) on CME using Databento market data plus Tradovate, Webull, or Rithmic execution.

## Overview
- Strategy: elephant bar breakout with a 15-minute trend filter.
- Market data: Databento 1-second OHLCV streaming plus historical downloads for backtests.
- Execution: Tradovate DMA, Webull V2 futures trading, and a Rithmic integration path.
- Runtime safety: broker imports fail fast for live runs, Tradovate exits use `liquidatePosition`, Databento routing uses subscribed symbology, and Windows status output is console-safe.
- Validation: the repo includes smoke tests plus deterministic regression checks for stop handling and forced-close behavior.

## Quick Start
1. Create a virtual environment and install `requirements.txt`.
2. Copy `config/.env.template` to `config/.env` and fill in only the credentials you need.
3. For local bot runs without exported shell variables, copy that file to `bot/production/.env` and `bot/execution/.env`.
4. Run `python -m unittest discover -s tests -v`.
5. Use `--status` and `--paper-only` first before enabling any live execution path.

Full instructions live in [Setup](docs/SETUP.md).

## Repo Map
```text
bot/
  production/     - Live and paper entry points
  execution/      - Broker execution layers
  backtest/       - Backtest engine and sweep scripts
  deploy/         - Shell deploy scripts for remote Linux hosts
config/           - Canonical env template and local credential staging
docs/             - Project, architecture, operations, bug, and remediation docs
scripts/          - Data fetch and utility scripts
tests/            - Smoke and regression tests
```

## Main Entry Points
- `bot/production/metals_sil_tradovate.py`: primary Tradovate baseline runtime, typically used for SIL.
- `bot/production/metals_override_tradovate.py`: Tradovate override variant with profit-lock override behavior.
- `bot/production/metals_sil_rithmic.py`: Rithmic baseline runtime.
- `bot/production/metals_override_rithmic.py`: Rithmic override runtime.
- `bot/production/metals_sil_production.py`: SIL Webull V2 runtime.
- `bot/production/metals_mgc_production.py`: MGC Webull V2 runtime.
- `bot/production/metals_unified_paper.py`: unified paper/Webull harness used for paper-mode testing.

## Validation Commands
```bash
python -m unittest discover -s tests -v
python bot/production/metals_sil_tradovate.py --paper-only --status
python bot/production/metals_mgc_production.py --status
python bot/production/metals_sil_rithmic.py --paper-only --status
python scripts/fetch_april_data.py
```

## Documentation
- [Setup](docs/SETUP.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Operations Runbook](docs/OPERATIONS.md)
- [Project Status](docs/PROJECT_STATUS.md)
- [Audit And Remediation Log](docs/AUDIT_REMEDIATION.md)
- [Bug Log](docs/BUG_LOG.md)
- [Decision Log](docs/DECISION_LOG.md)
- [Security Rotation](docs/SECURITY_ROTATION.md)
- [Backtest Results](docs/BACKTEST_RESULTS.md)
- [Tradovate API Reference](docs/TRADOVATE_API_REFERENCE.md)
