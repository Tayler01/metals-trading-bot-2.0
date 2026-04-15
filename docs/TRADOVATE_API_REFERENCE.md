# Tradovate API Reference — Verified Facts

## Authentication
- POST `/auth/accesstokenrequest` with: name, password, appId, appVersion, deviceId, cid, sec
- Token expires in 60-90 minutes (parse `expirationTime` from response)
- Refresh: POST `/auth/renewaccesstoken` before expiry
- Fallback refresh timer: 55 minutes if expiry parsing fails

## WebSocket
- URL: `wss://demo.tradovateapi.com/v1/websocket` (demo) or `wss://live.tradovateapi.com/v1/websocket` (live)
- Auth: send plain text `authorize\n0\n\n{accessToken}` (NOT JSON, id must be 0)
- Heartbeat: send `[]` every 2.5 seconds
- Frame types: 'o' (open), 'h' (heartbeat), 'a' (data array), 'c' (close)
- Token refresh does NOT require WS reconnect — WS stays alive, only REST token rotates

## Orders
- Entry: POST `/order/placeOrder` with accountId, contractId, action (Buy/Sell), orderQty, orderType ("Market")
- Close: POST `/order/liquidatePosition` with accountId, contractId, admin (true/false)
- NEVER use placeOrder to close — it opens opposite position on flat accounts
- Cancel: POST `/order/cancelOrder` with orderId

## Positions
- GET `/position/list` — returns all positions
- Each position has: id, accountId, contractId, netPos, netPrice
- netPos > 0 = long, netPos < 0 = short, netPos = 0 = flat

## URLs
- Demo REST: https://demo.tradovateapi.com/v1
- Live REST: https://live.tradovateapi.com/v1
- Demo WS: wss://demo.tradovateapi.com/v1/websocket
- Live WS: wss://live.tradovateapi.com/v1/websocket

## Margins (Tradovate)
- MGC day margin: $200
- SIL day margin: $1,000
- Margins switch from day to maintenance at 4:45 PM ET
- Bot closes all positions by 4:40 PM ET to avoid margin call
