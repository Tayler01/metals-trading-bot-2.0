# Tradovate API Reference Snapshot

Reference notes for the Tradovate integration in this repo. Re-check official Tradovate documentation before relying on current endpoint behavior, authentication details, or margin policy.

## Repo Usage
- Production Tradovate logic lives in `bot/execution/tradovate_trader.py`.
- The main Tradovate entry points are:
  - `bot/production/metals_sil_tradovate.py`
  - `bot/production/metals_override_tradovate.py`
- The repo now uses contract-aware position mapping and `liquidatePosition` for close handling.

## Base URLs
| Environment | REST | WebSocket |
|-------------|------|-----------|
| Demo | `https://demo.tradovateapi.com/v1` | `wss://demo.tradovateapi.com/v1/websocket` |
| Live | `https://live.tradovateapi.com/v1` | `wss://live.tradovateapi.com/v1/websocket` |

## Authentication Notes
- Authentication is REST-first.
- Access tokens are requested via `/auth/accesstokenrequest`.
- Tokens are renewed via `/auth/renewaccesstoken`.
- The repo's verified WebSocket auth format is documented in `docs/TRADOVATE_API_REFERENCE.md`.

## REST vs WebSocket Guidance

### Use REST for
- authentication
- one-time order placement
- contract/account/entity lookups

### Use WebSocket for
- user sync and real-time fill/position events
- reactive market and account updates
- avoiding unnecessary poll loops for live order-state tracking

## Order Notes
- Entry orders can use `/order/placeOrder`.
- Close logic in this repo should use `/order/liquidatePosition`.
- Do not use an opposite-direction order as a generic close primitive.
- Position handling should be keyed by `contractId`.

## Reference Links
- API docs: https://api.tradovate.com/
- Example FAQ repo: https://github.com/tradovate/example-api-faq
- REST vs WebSocket note: https://github.com/tradovate/example-api-faq/blob/main/docs/RestApiVsWebSocketApi.md
- Community forum: https://community.tradovate.com/
