# Databento Live API Reference

> Fetched: Sunday, April 12, 2026
> Sources: databento.com/docs, databento.com/blog, github.com/databento/databento-python

## Installation

```bash
pip install -U databento
```

**Requirements:** Python 3.10+

**Dependencies:** aiohttp (^3.8.3), databento-dbn (~0.53.0), numpy (>=1.23.5), pandas (>=1.5.3), pyarrow (>=13.0.0), requests (>=2.25.1), zstandard (>=0.21.0)

## Authentication

- Obtain a 32-character API key (format: `db-*`) from your Databento account portal
- Set via environment variable `DATABENTO_API_KEY` or pass directly to client constructor

```python
import databento as db

# Option 1: Pass key directly
client = db.Live('YOUR_API_KEY')

# Option 2: Uses DATABENTO_API_KEY env var
client = db.Live()
```

## Live Client

The `Live` client provides real-time streaming of market data.

### Constructor

```python
client = db.Live(key='YOUR_API_KEY')
```

### Key Methods

- `subscribe()` — Subscribe to live data for symbols/schemas
- `start()` — Begin receiving data
- `stop()` — Stop the live session

### Subscribe Method

```python
client.subscribe(
    dataset='GLBX.MDP3',       # CME Globex for futures
    schema='trades',            # Data schema
    stype_in='raw_symbol',      # Symbol type
    symbols=['MGC.FUT']         # Symbol(s) to subscribe
)
```

### Available Datasets

| Dataset | Description |
|---------|-------------|
| `GLBX.MDP3` | CME Globex (futures, options) |
| `XNAS.ITCH` | Nasdaq TotalView |
| `EQUS.MINI` | US equities consolidated |
| `OPRA.PILLAR` | US options (OPRA) |
| `DBEQ.BASIC` | Databento Equities Basic |

### Available Schemas

| Schema | Description |
|--------|-------------|
| `mbo` | Market by Order (L3) — individual orders |
| `mbp-1` | Market by Price top of book (L1 BBO) |
| `mbp-10` | Market by Price top 10 levels (L2) |
| `tbbo` | Trade with best bid/offer |
| `trades` | Last trade / sales |
| `ohlcv-1s` | OHLCV 1-second bars |
| `ohlcv-1m` | OHLCV 1-minute bars |
| `ohlcv-1h` | OHLCV 1-hour bars |
| `ohlcv-1d` | OHLCV daily bars |
| `definition` | Instrument definitions |
| `statistics` | Exchange statistics |
| `status` | Trading status messages |

### SType (Symbol Type) Values

| SType | Description |
|-------|-------------|
| `raw_symbol` | Exchange-native symbol |
| `instrument_id` | Databento instrument ID |
| `continuous` | Continuous front-month (e.g., `ES.c.0`) |
| `parent` | Parent symbol (e.g., `ES.FUT`) |

### Data Output Methods

```python
# Event-driven callback
client.subscribe(...)
for record in client:
    print(record)

# Or with replay callback
data.replay(callback=my_handler)

# Convert to DataFrame
df = data.to_df()

# Convert to NumPy
arr = data.to_ndarray()
```

## Connection Limits (Effective Feb 16, 2025)

| Plan Tier | Max Concurrent Sessions per Dataset |
|-----------|-------------------------------------|
| Usage-based & Standard | 10 |
| Plus, Unlimited & Enterprise | 50 |

**Important notes:**
- Session limit is **per user** — adding more API keys does NOT increase the limit
- Best practice: subscribe to multiple schemas and symbols within a single session
- Users needing higher limits can contact Databento support
- For distributing data to many apps, implement an internal middleware layer

## Key Features

- Fully normalized message formats across asset classes
- Smart symbology for futures rollovers
- Point-in-time instrument definitions (no look-ahead bias)
- Efficient Databento Binary Encoding (DBN) format
- Event-driven market replay
- Batch download support
- pandas, CSV, JSON output formats

## Historical Client

```python
client = db.Historical('YOUR_API_KEY')

data = client.timeseries.get_range(
    dataset='GLBX.MDP3',
    symbols=['MGC.FUT'],
    schema='trades',
    start='2024-01-01',
    end='2024-01-02',
)

df = data.to_df()
```

## License

Apache 2.0

## Links

- Docs: https://databento.com/docs
- Live API Reference: https://databento.com/docs/api-reference-live
- Python Client GitHub: https://github.com/databento/databento-python
- Connection Limits: https://databento.com/docs/api-reference-live/basics/connection-limits
