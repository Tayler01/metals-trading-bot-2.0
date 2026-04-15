# Tradovate API Reference

> Fetched: Sunday, April 12, 2026
> Sources: api.tradovate.com, github.com/tradovate/example-api-faq, community.tradovate.com

## Overview

The Tradovate API provides full programmatic access to futures trading. Every feature available in the Trader Application is built upon this API. The API is split between REST and WebSocket, each optimized for different use cases.

## Base URLs

### REST API

| Environment | Base URL |
|-------------|----------|
| Demo | `https://demo.tradovateapi.com/v1` |
| Live | `https://live.tradovateapi.com/v1` |

### WebSocket API

| Environment | WebSocket URL |
|-------------|---------------|
| Demo | `wss://demo.tradovateapi.com/v1/websocket` |
| Live | `wss://live.tradovateapi.com/v1/websocket` |

### Market Data WebSocket

| Environment | URL |
|-------------|-----|
| Demo | `wss://md.tradovateapi.com/v1/websocket` |
| Live | `wss://md.tradovateapi.com/v1/websocket` |

## Authentication

Authentication is **REST-only** — you cannot authenticate via WebSocket.

### Step 1: Get Access Token

**Endpoint:** `POST /auth/accesstokenrequest`

```json
{
    "name": "{{ACCOUNT_SPEC}}",
    "password": "{{ACCOUNT_PASSWORD}}",
    "appId": "Algo Trading",
    "appVersion": "0.0.1",
    "cid": "{{ACCOUNT_CID}}",
    "sec": "{{ACCOUNT_SEC}}"
}
```

- `cid` and `sec` are your API key credentials (obtained from Tradovate account settings)
- Token expires after **1 hour**
- Alternative: OAuth authentication is also supported

### Step 2: Renew Token

**Endpoint:** `POST /auth/renewaccesstoken`

- Must call before the 1-hour expiry
- Use `Authorization: Bearer <token>` header

### Step 3: Use Token

Include in all subsequent requests:

```
Authorization: Bearer <access_token>
```

## REST API vs WebSocket API

### Use REST For:
- **Authentication** (auth/accessTokenRequest) — REST only
- One-time requests (order placement, entity lookups, searches)
- Batch operations via `/ldeps` endpoints
- Account risk configuration changes
- OAuth authentication

### Use WebSocket For:
- **Real-time user events** — position entries, order fills, cash balance changes via `user/syncRequest`
- **Market data streaming** — quotes, DOM, charts, histograms
- **Market replay** sessions
- Reactive data updates (don't poll REST — listen on WebSocket)

**Key principle:** After placing an order via REST, listen for fill/position updates on WebSocket via `user/syncRequest` rather than polling REST endpoints.

## Order Placement

### Place Order

**Endpoint:** `POST /order/placeorder`

```json
{
    "accountSpec": "{{ACCOUNT_SPEC}}",
    "accountId": 12345,
    "action": "Buy",
    "symbol": "MGCM6",
    "orderQty": 1,
    "orderType": "Limit",
    "price": 2350.00,
    "timeInForce": "Day",
    "isAutomated": true
}
```

**CME Compliance:** Automated orders MUST include `"isAutomated": true` per CME Group regulations.

### Order Types
- `Market`
- `Limit`
- `Stop`
- `StopLimit`
- `MIT` (Market if Touched)

### Time in Force
- `Day`
- `GTC` (Good Till Cancelled)
- `IOC` (Immediate or Cancel)
- `FOK` (Fill or Kill)

### Order Actions
- `Buy`
- `Sell`

### Order Strategy (Brackets)

**Endpoint:** `POST /orderstrategy/startorderstrategy`

Used for bracket orders with profit target and stop loss.

### Modify Order

**Endpoint:** `POST /order/modifyorder`

### Cancel Order

**Endpoint:** `POST /order/cancelorder`

## Account Management

### Get Account List

**Endpoint:** `GET /account/list`

Returns account IDs needed for order placement.

## WebSocket Subscriptions

### User Sync Request

Subscribe to real-time user property events:

```
user/syncRequest
```

Events include:
- Position updates
- Order fills
- Cash balance changes
- Command executions

### Market Data Subscriptions

- Quotes
- DOM (Depth of Market)
- Charts (candlestick data)
- Histograms

## Entity System

Tradovate uses an entity-based data model. Key entities:
- Account
- Order
- Position
- Contract
- Fill
- CashBalance

Entities can be:
- Found by ID: `GET /<entity>/find?id=123`
- Searched by name: `GET /<entity>/find?name=...`
- Batch loaded via `/ldeps` endpoints

## Rate Limits

Tradovate imposes rate limits on API requests. Specific limits are documented in their FAQ but exact numbers should be verified from their current documentation.

## Device ID

Each API client should register a unique Device ID for identification purposes.

## Important Notes

- Demo accounts may occasionally return "Access is denied" errors despite correct credentials
- Live and demo environments use separate account IDs
- Demo account names format differently (e.g., "DEMO3xxx-2")
- All bracket/strategy orders should use `orderstrategy/startorderstrategy`

## Links

- API Documentation: https://api.tradovate.com/
- API FAQ & Examples: https://github.com/tradovate/example-api-faq
- REST vs WebSocket: https://github.com/tradovate/example-api-faq/blob/main/docs/RestApiVsWebSocketApi.md
- Community Forum: https://community.tradovate.com/
