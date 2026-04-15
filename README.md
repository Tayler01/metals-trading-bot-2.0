# Metals Trading Bot

Automated futures trading system for Micro Silver (SIL) and Micro Gold (MGC) on CME.

## Architecture
- **Strategy**: Elephant bar breakout with 15-minute trend filter
- **Data**: Databento 1-second OHLCV streaming
- **Execution**: Tradovate DMA (direct market access to CME)
- **Infrastructure**: Chicago VPS for low-latency execution

## Directory Structure
```
bot/
  production/     — Live/demo trading bots
  execution/      — Tradovate, Rithmic, Webull execution layers  
  backtest/       — Backtest engine and sweep scripts
  deploy/         — Deployment scripts for VPS/cloud
config/           — .env template, credentials (local only)
data/             — Historical parquet data (gitignored)
docs/             — Strategy docs, API reference, bug log, decisions
logs/             — Trade logs, bug reports
results/          — Backtest output files
scripts/          — Data fetching, utilities
```

## Key Docs
- [Project Status](docs/PROJECT_STATUS.md)
- [Backtest Results](docs/BACKTEST_RESULTS.md)
- [Bug Log](docs/BUG_LOG.md)
- [Decision Log](docs/DECISION_LOG.md)
- [Tradovate API Reference](docs/TRADOVATE_API_REFERENCE.md)
