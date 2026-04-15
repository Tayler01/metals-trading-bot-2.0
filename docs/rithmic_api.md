# Rithmic R|Protocol API Reference

> Fetched: Sunday, April 12, 2026
> Sources: rithmic.com/apis, web search results, edgeclear.com/rithmic, ampfutures.com

## Overview

Rithmic provides multiple API tiers for programmatic trading, from high-level libraries to ultra-low-latency direct connections. All APIs connect to the R|Trade Execution Platform.

## API Tiers

### R|Protocol API

- **Type:** Wire-line interface specification
- **Transport:** WebSockets + Google Protocol Buffers (protobuf)
- **Language:** Any language capable of WebSockets and protobuf
- **OS:** Any operating system
- **Architecture:** Split into "Plants" (separate WebSocket connections):
  - `TICKER_PLANT` — Live tick data streaming
  - `HISTORY_PLANT` — Historical tick data retrieval
  - `ORDER_PLANT` — Order management and execution
- **Port:** 6500 (must be accessible through firewall)
- **Best for:** Custom trading applications in any language

### R|API+ (R|API Plus)

- **Type:** Software library (compiled)
- **Description:** Normalized view of market data and order/execution reports across all supported exchanges
- **Best for:** C/C++ applications needing exchange-normalized data

### R|Diamond API

- **Type:** Ultra-low latency interface
- **Description:** Direct connection to Rithmic's exchange-facing gateways and market data handlers
- **Best for:** High-frequency trading (HFT) applications
- **Note:** Most restrictive access requirements

### R|FIX API

- **Type:** FIX Protocol interface
- **Description:** Standard FIX protocol for orders, modifications, and cancellations
- **Used with:** R|API for real-time market data access
- **Best for:** Firms with existing FIX infrastructure

## Connection Requirements

### Network

- Machines behind a firewall must be able to connect to specific IP addresses
- Port **6500** must be accessible
- Subnet masks are provided by Rithmic for firewall configuration
- Connection info published at: https://www.rithmic.com/post/rithmic-posts-configuration-info-for-use-by-customer-firewalls

### Authentication

- Requires Rithmic user credentials
- Separate connections per Plant (TICKER, HISTORY, ORDER)
- Each Plant has its own WebSocket connection and authentication

### Environments

- **Paper/Simulation:** Available for testing
- **Live:** Production trading

## Pricing

- **Connection Fee:** $25/month minimum per User ID
- Additional fees may apply depending on exchange data subscriptions
- Contact rapi@rithmic.com for detailed pricing

## Supported Features

### Market Data
- Real-time tick data (last trade, bid, ask)
- Best bid/offer (BBO)
- Full order book / depth of market (Level 2)
- Historical tick data
- Time bars (second, minute, daily, weekly)

### Order Management
- Market orders
- Limit orders
- Stop orders
- Order modifications
- Order cancellations

### Account Data
- Position tracking
- P&L reporting
- Account balance

## API Access Request

To request API access:
- URL: https://www.rithmic.com/api-request
- Email: rapi@rithmic.com
- Developer kits and complete specifications provided upon approval

## Compatible Python Libraries

- **async_rithmic** — Modern async Python wrapper (see async_rithmic_python.md)
- **pyrithmic** — Alternative Python implementation (github.com/jacksonwoody/pyrithmic)
- **rithmic-rs** — Rust implementation (crates.io/crates/rithmic-rs)

## Links

- APIs Overview: https://www.rithmic.com/apis
- API Request Form: https://www.rithmic.com/api-request
- Firewall Config: https://www.rithmic.com/post/rithmic-posts-configuration-info-for-use-by-customer-firewalls
