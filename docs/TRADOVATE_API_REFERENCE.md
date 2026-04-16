# Tradovate API Reference - Repo-Verified Notes

This file captures the Tradovate facts that were directly validated during the repo hardening pass. It is intentionally narrower than the broader API snapshot document.

## Authentication
- `POST /auth/accesstokenrequest` requires: `name`, `password`, `appId`, `appVersion`, `deviceId`, `cid`, and `sec`.
- Token refresh uses `POST /auth/renewaccesstoken`.
- The runtime should parse `expirationTime` when available and fall back to a safe refresh interval if parsing fails.

## WebSocket
- Demo WebSocket: `wss://demo.tradovateapi.com/v1/websocket`
- Live WebSocket: `wss://live.tradovateapi.com/v1/websocket`
- Verified auth frame: plain text `authorize\n0\n\n{accessToken}`
- The auth id must be `0`.
- Heartbeat frame: `[]`
- WebSocket token refresh does not require disconnecting the socket.

## Orders
- Entry path: `POST /order/placeOrder`
- Safe close path: `POST /order/liquidatePosition`
- Do not use `placeOrder` as a generic close operation in this repo.
- Cancel path: `POST /order/cancelOrder`

## Positions
- `GET /position/list` returns open and flat position records.
- Use `contractId` plus `netPos` for reconciliation.
- `netPos > 0` means long, `netPos < 0` means short, and `netPos = 0` means flat.

## Operational Note
- Margin values and broker risk policies change over time and are intentionally not hard-coded here.
- The repo's operational stance is still to flatten before the end-of-day risk transition and to verify current margin policy directly with the broker.
