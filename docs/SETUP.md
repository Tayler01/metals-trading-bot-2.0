# Setup

## Prerequisites
- Python 3.9 or newer.
- A virtual environment for local development.
- Databento credentials for market data.
- Broker credentials only for the execution path you plan to use.

## Install

### PowerShell
```powershell
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### Bash
```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### Optional Rithmic Dependency
```bash
pip install -r requirements-rithmic.txt
```

## Local Credential Workflow

### Canonical Files
- `config/.env.template`: checked-in source of truth for supported variables.
- `config/.env`: your local credential file. This file is gitignored.
- `bot/production/.env`: optional local runtime copy for direct production-entry-point runs.
- `bot/execution/.env`: optional local runtime copy for direct broker module imports.
- `.env` at repo root: optional convenience copy used by some scripts, including `scripts/fetch_april_data.py`.

### Why Multiple `.env` Locations Exist
- The production entry points load `.env` from `bot/production/`.
- The execution layers load `.env` from `bot/execution/`.
- The April data fetch script reads `config/.env` first, then repo-root `.env`.
- Exported shell variables always take precedence over file-loaded values.

### Recommended Local Setup
1. Copy the template:
```powershell
Copy-Item config\.env.template config\.env
```
2. Fill in only the variables you need.
3. If you want direct script runs without exporting shell variables, copy the same file into the runtime directories:
```powershell
Copy-Item config\.env bot\production\.env
Copy-Item config\.env bot\execution\.env
Copy-Item config\.env .env
```

### Bash Equivalent
```bash
cp config/.env.template config/.env
cp config/.env bot/production/.env
cp config/.env bot/execution/.env
cp config/.env .env
```

## Environment Variable Reference

### Core Data And Safety
| Variable | Required | Used By | Notes |
| --- | --- | --- | --- |
| `DATABENTO_API_KEY` | Yes for market data | all live/paper bots, fetch scripts | Required for streaming and historical downloads |
| `LIVE_TRADING_ENABLED` | No | all execution layers | Safe default is `false` |
| `MAX_LIVE_TRADES` | No | all execution layers | Safe default is `0` |
| `LIVE_INSTRUMENTS` | No | all execution layers | Comma-separated list such as `SIL` or `MGC,SIL` |
| `MAX_DAILY_LOSS` | No | all execution layers | Broker guardrail, default `-500` |
| `TEST_REFRESH_SECS` | No | Tradovate execution | Debug-only token refresh override |

### Discord Webhooks
| Variable | Required | Used By | Notes |
| --- | --- | --- | --- |
| `SIL_PROD_DISCORD_WEBHOOK_URL` | SIL production only | SIL Tradovate, SIL Webull, SIL Rithmic | Primary webhook for SIL production-style entry points |
| `MGC_PROD_DISCORD_WEBHOOK_URL` | MGC production only | MGC Webull production | Primary webhook for MGC production entry point |
| `OVERRIDE_DISCORD_WEBHOOK_URL` | Override bots only | Tradovate and Rithmic override entry points | Shared override alert destination |
| `METALS_DISCORD_WEBHOOK_URL` | Optional | unified paper bot | General fallback webhook |
| `MGC_DISCORD_WEBHOOK_URL` | Optional | unified paper bot | Instrument-specific override |
| `SIL_DISCORD_WEBHOOK_URL` | Optional | unified paper bot | Instrument-specific override |

### Tradovate
| Variable | Required | Used By | Notes |
| --- | --- | --- | --- |
| `TRADOVATE_USERNAME` | Yes for Tradovate live/demo | `tradovate_trader.py` | Login username |
| `TRADOVATE_PASSWORD` | Yes for Tradovate live/demo | `tradovate_trader.py` | Login password |
| `TRADOVATE_APP_ID` | Yes | `tradovate_trader.py` | App identifier |
| `TRADOVATE_CID` | Yes | `tradovate_trader.py` | Client ID |
| `TRADOVATE_SEC` | Yes | `tradovate_trader.py` | Client secret |
| `TRADOVATE_DEVICE_ID` | Optional | `tradovate_trader.py` | Stable device identifier; a UUID is generated if omitted |
| `TRADOVATE_LIVE` | No | `tradovate_trader.py` | `false` for demo, `true` for live |

### Webull V2
| Variable | Required | Used By | Notes |
| --- | --- | --- | --- |
| `WEBULL_APP_KEY` | Yes for Webull | `webull_metals_trade_v2.py` | API key |
| `WEBULL_APP_SECRET` | Yes for Webull | `webull_metals_trade_v2.py` | API secret |
| `WEBULL_ACCOUNT_ID` | Yes for Webull | `webull_metals_trade_v2.py` | Futures account ID |
| `WEBULL_ACCESS_TOKEN` | Yes for Webull | `webull_metals_trade_v2.py` | Access token |

### Rithmic
| Variable | Required | Used By | Notes |
| --- | --- | --- | --- |
| `RITHMIC_USER` | Yes for Rithmic | `rithmic_metals_trade.py` | Login username |
| `RITHMIC_PASSWORD` | Yes for Rithmic | `rithmic_metals_trade.py` | Login password |
| `RITHMIC_SYSTEM_NAME` | Yes for Rithmic | `rithmic_metals_trade.py` | Rithmic system name |
| `RITHMIC_APP_NAME` | No | `rithmic_metals_trade.py` | Default `MetalsBot` |
| `RITHMIC_APP_VERSION` | No | `rithmic_metals_trade.py` | Default `1.0` |
| `RITHMIC_GATEWAY` | No | `rithmic_metals_trade.py` | Default `CHICAGO` |
| `RITHMIC_MGC_SYMBOL` | Optional | `rithmic_metals_trade.py` | Symbol override for MGC |
| `RITHMIC_SIL_SYMBOL` | Optional | `rithmic_metals_trade.py` | Symbol override for SIL |

## Common Commands

### Status And Safety Checks
```bash
python bot/production/metals_sil_tradovate.py --paper-only --status
python bot/production/metals_override_tradovate.py --paper-only --status
python bot/production/metals_sil_rithmic.py --paper-only --status
python bot/production/metals_mgc_production.py --status
python bot/production/metals_sil_production.py --status
python bot/production/metals_unified_paper.py --paper-only --status
```

### Test Suite
```bash
python -m unittest discover -s tests -v
```

This runs:
- cross-platform smoke checks for representative `--status` commands
- Databento routing helper checks
- deterministic regression cases for stop handling and forced-close accounting

### Data Fetch
```bash
python scripts/fetch_april_data.py
```

## Validation Checklist Before Touching Live Trading
1. Confirm the target bot starts cleanly with `--status`.
2. Run `python -m unittest discover -s tests -v`.
3. Keep `LIVE_TRADING_ENABLED=false` and `MAX_LIVE_TRADES=0` while validating.
4. For Tradovate, keep `TRADOVATE_LIVE=false` until demo validation is complete.
5. Verify the broker-specific credentials are loaded from the intended `.env` file or shell environment.

## Deployment Notes
- Linux deploy scripts live under `bot/deploy/`.
- Those scripts expect credentials to be exported in the shell before running them.
- Deploy scripts also require `DEPLOY_SERVER` and `DEPLOY_SSH_KEY` so host details are not hard-coded in the repo.
- Each deploy script writes a single remote `.env` file that systemd reads via `EnvironmentFile`.
- Live trading remains disabled by default in the generated remote env file.

See [Operations Runbook](OPERATIONS.md) for deploy and day-2 procedures.
