# async_rithmic Python Library Reference

> Fetched: Sunday, April 12, 2026
> Sources: github.com/rundef/async_rithmic, pypi.org/project/async-rithmic, async-rithmic.readthedocs.io

## Overview

async_rithmic is a modern, high-performance Python API for the Rithmic trading platform. Built with an async-first architecture using Protocol Buffers over WebSocket.

## Installation

```bash
pip install async_rithmic
```

**Requirements:** Python 3.10+

**Latest version:** v1.5.9 (as of fetch date)

**License:** MIT

## Key Features

- Async/await architecture for scalability
- Automatic reconnection with customizable backoff and retry logic
- Automatic retries for slow requests with configurable thresholds
- Multi-account support
- Historical and live time bars
- Real-time tick data and best bid/ask streaming
- Full order book (L2) streaming across multiple price levels
- Resilience to network drops, internet hiccups, server restarts, protocol errors

## Connection Setup

```python
from async_rithmic import RithmicClient

client = RithmicClient(
    user="your_username",
    password="your_password",
    system_name="Rithmic Paper Trading",  # or live system
    app_name="my_trading_bot",
    app_version="1.0.0",
    # Additional connection parameters...
)

await client.connect()
```

### Connection Lifecycle Callbacks

```python
# Register callbacks for connection events
# - Successful plant connection
# - Disconnection events
# - Reconnection events
```

## Market Data API

### Subscribe to Live Market Data

```python
from async_rithmic import DataType

# Subscribe to last trade data
await client.subscribe_to_market_data(
    symbol="MGC",
    exchange="CME",
    data_type=DataType.LAST_TRADE
)

# Subscribe to best bid/offer
await client.subscribe_to_market_data(
    symbol="MGC",
    exchange="CME",
    data_type=DataType.BBO
)
```

### Data Types

| DataType | Description |
|----------|-------------|
| `DataType.LAST_TRADE` | Last trade price/size |
| `DataType.BBO` | Best bid and offer |

### Subscribe to Time Bar Data

```python
from async_rithmic import BarType

await client.subscribe_to_time_bar_data(
    symbol="MGC",
    exchange="CME",
    bar_type=BarType.MINUTE_BAR,
    bar_period=1  # 1-minute bars
)
```

### Bar Types

| BarType | Description |
|---------|-------------|
| `BarType.SECOND_BAR` | Second-based bars |
| `BarType.MINUTE_BAR` | Minute-based bars |
| `BarType.DAILY_BAR` | Daily bars |
| `BarType.WEEKLY_BAR` | Weekly bars |

## Historical Data API

### Get Historical Tick Data

```python
ticks = await client.get_historical_tick_data(
    symbol="MGC",
    exchange="CME",
    start_date="20240101",
    end_date="20240102"
)
```

### Get Historical Time Bars

```python
bars = await client.get_historical_time_bars(
    symbol="MGC",
    exchange="CME",
    start_date="20240101",
    end_date="20240102",
    bar_type=BarType.MINUTE_BAR,
    bar_period=1
)
```

## Order API

### List Active Orders

```python
orders = await client.list_orders()
```

### Show Order History

```python
# View order history for a specific day (YYYYMMDD format)
history = await client.show_order_history_summary(date="20240101")
```

### Place Orders

The library supports full order execution and management:
- Market orders
- Limit orders
- Stop orders
- Order modifications
- Order cancellations

### Account Selection

```python
# Specify which account to use for trading operations
# Multi-account support built in
```

## Rithmic Plant Architecture

async_rithmic connects to separate Plants via WebSocket:

| Plant | Purpose |
|-------|---------|
| `TICKER_PLANT` | Live market data streaming |
| `HISTORY_PLANT` | Historical data retrieval |
| `ORDER_PLANT` | Order management and execution |

Each plant maintains its own WebSocket connection with independent reconnection logic.

## Error Handling & Resilience

- Automatic reconnection on network drops
- Configurable backoff parameters
- Automatic retries for slow requests
- Handles: internet hiccups, server restarts, unexpected protocol errors

## Testing

```bash
make tests
```

## Repository Stats

- GitHub: https://github.com/rundef/async_rithmic
- Stars: 85, Forks: 19, Commits: 146
- 30 released versions

## Links

- GitHub: https://github.com/rundef/async_rithmic
- PyPI: https://pypi.org/project/async-rithmic/
- Documentation: https://async-rithmic.readthedocs.io/
- Market Data Docs: https://async-rithmic.readthedocs.io/en/latest/realtime_data.html
- Order API Docs: https://async-rithmic.readthedocs.io/en/latest/orders.html
- Historical Data Docs: https://async-rithmic.readthedocs.io/en/latest/historical_data.html
- Connection Docs: https://async-rithmic.readthedocs.io/en/latest/connection.html
