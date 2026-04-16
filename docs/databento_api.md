# Databento API Reference Snapshot

Reference notes for the Databento usage pattern in this repo. Re-check current Databento docs for plan limits, supported datasets, and any new client behavior before relying on this file operationally.

## Repo Usage
- Live bots subscribe to Databento 1-second OHLCV on `GLBX.MDP3`.
- Historical fetches in this repo use explicit raw contract symbols for backtests.
- `DATABENTO_API_KEY` is the required credential for both live and historical flows.

## Installation

```bash
pip install -U databento
```

## Live Client Pattern

```python
import databento as db

client = db.Live(key="YOUR_API_KEY")
```

### Common methods
- `subscribe()` to request live schemas and symbols
- `start()` to begin streaming
- `stop()` to close the session

### Example subscription
```python
client.subscribe(
    dataset="GLBX.MDP3",
    schema="ohlcv-1s",
    stype_in="raw_symbol",
    symbols=["MGCM6"],
)
```

## Historical Client Pattern

```python
client = db.Historical("YOUR_API_KEY")

data = client.timeseries.get_range(
    dataset="GLBX.MDP3",
    symbols=["MGCM6"],
    schema="ohlcv-1s",
    start="2026-04-01",
    end="2026-04-02",
    stype_in="raw_symbol",
)

df = data.to_df()
```

## Important Repo Rule
- For historical backtests in this repo, use explicit month contracts such as `MGCM6` and `SILK6`.
- Do not use parent symbols like `MGC.FUT` or `SIL.FUT` for backtest downloads.

## Common Schema Examples
| Schema | Description |
|--------|-------------|
| `trades` | Last trade data |
| `ohlcv-1s` | One-second OHLCV bars |
| `ohlcv-1m` | One-minute OHLCV bars |
| `definition` | Instrument definitions |
| `status` | Trading status messages |

## Common Symbol Types
| SType | Description |
|-------|-------------|
| `raw_symbol` | Exchange-native contract symbol |
| `instrument_id` | Databento instrument ID |
| `continuous` | Continuous synthetic symbol |
| `parent` | Parent symbol family |

## Reference Links
- Docs: https://databento.com/docs
- Live API reference: https://databento.com/docs/api-reference-live
- Python client: https://github.com/databento/databento-python
