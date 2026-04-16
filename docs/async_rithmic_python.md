# async_rithmic Python Reference Snapshot

Reference snapshot for the Python library used by the repo's Rithmic integration. Re-verify package details and APIs before relying on this document for a new implementation.

## Repo Usage
- The repo's Rithmic execution layer lives in `bot/execution/rithmic_metals_trade.py`.
- The repo currently pins `async_rithmic==1.5.9` in `requirements-rithmic.txt`.
- Treat this file as an orientation note, not the source of truth.

## Installation

```bash
pip install async_rithmic
```

## Overview
- Async-first Python interface for Rithmic.
- Uses separate plant connections for market data, history, and order flow.
- Supports reconnect/retry behavior, account access, and streaming data workflows.

## Typical Connection Pattern

```python
from async_rithmic import RithmicClient

client = RithmicClient(
    user="your_username",
    password="your_password",
    system_name="Rithmic Paper Trading",
    app_name="my_trading_bot",
    app_version="1.0.0",
)

await client.connect()
```

## Common Data Workflows

### Live market data
```python
from async_rithmic import DataType

await client.subscribe_to_market_data(
    symbol="MGC",
    exchange="CME",
    data_type=DataType.LAST_TRADE,
)
```

### Time bars
```python
from async_rithmic import BarType

await client.subscribe_to_time_bar_data(
    symbol="MGC",
    exchange="CME",
    bar_type=BarType.MINUTE_BAR,
    bar_period=1,
)
```

### Historical requests
```python
ticks = await client.get_historical_tick_data(
    symbol="MGC",
    exchange="CME",
    start_date="20240101",
    end_date="20240102",
)
```

## Order Workflows
- List active orders.
- Request order history.
- Place, modify, and cancel orders.
- Select the intended account explicitly for trading operations.

## Plant Model
- `TICKER_PLANT`: live market data
- `HISTORY_PLANT`: historical queries
- `ORDER_PLANT`: order and execution flow

## Reference Links
- GitHub: https://github.com/rundef/async_rithmic
- PyPI: https://pypi.org/project/async-rithmic/
- Docs: https://async-rithmic.readthedocs.io/
