# Bug Log

## BUG-001: WebSocket Auth Format (CRITICAL — cost $992)
- **Date**: April 13, 2026
- **Impact**: Lost $992 real money, orphan positions
- **Root cause**: Code sent JSON `{"op":"auth","p":{"token":"xxx"}}` but Tradovate uses plain text `authorize\n0\n\n{token}` with id=0
- **Fix**: Changed to text protocol with id=0
- **Found by**: ChatGPT (Claude missed it)
- **File**: tradovate_trader.py

## BUG-002: Token Refresh Disconnected WebSocket
- **Date**: April 13, 2026
- **Impact**: Bot lost WebSocket mid-session, couldn't receive fills
- **Root cause**: `_reauth_websocket()` closed and reconnected WS on token refresh. Cross-thread issue with websocket-client library caused reconnect to fail
- **Fix**: Don't disconnect WS on token refresh. WS stays alive, only REST token rotates
- **File**: tradovate_trader.py

## BUG-003: Position Stacking from placeOrder Closes
- **Date**: April 13-14, 2026
- **Impact**: Multiple positions opened when only 1 should exist
- **Root cause**: Using `/order/placeOrder` with opposing direction to "close" positions. On flat accounts, this OPENS the opposite position instead of doing nothing
- **Fix**: All close operations now use `/order/liquidatePosition`
- **File**: metals_sil_tradovate.py, tradovate_trader.py
- **Note**: metals_override_tradovate.py still has old placeOrder for exits — needs fix before MGC goes live

## BUG-004: False "TRADOVATE EXIT FAILED" Logging
- **Date**: April 14, 2026
- **Impact**: Cosmetic — logged FAILED when exit actually succeeded
- **Root cause**: `exit_status = "OK" if result else "FAILED"` — liquidatePosition returns `{}` (empty dict, falsy in Python) when account is already flat
- **Fix**: Changed to `result is not None` check
- **File**: metals_sil_tradovate.py, metals_override_tradovate.py

## BUG-005: Duplicate Log Lines
- **Date**: April 14, 2026
- **Impact**: Cosmetic — every log line appeared twice
- **Root cause**: Python FileHandler writes to sil_tradovate.log AND nohup redirects stdout (StreamHandler) to same file
- **Fix**: Changed nohup to redirect to /dev/null instead of the log file
- **File**: Startup command (not code)

## BUG-006: April Backtest Data Corruption
- **Date**: April 13, 2026
- **Impact**: Inflated backtest results ($178k/day instead of real numbers)
- **Root cause**: Parent symbol MGC.FUT pulled multiple contract months creating duplicate bars
- **Fix**: Fetch with specific contract symbols (MGCM6, SILK6)
- **File**: fetch_april_data.py

## BUG-007: December 2025 Data Empty
- **Date**: April 14, 2026
- **Impact**: Missing month in backtest comparison
- **Root cause**: Fetched SILZ5/MGCZ5 (Dec expiry contracts) which had no volume in December. Front month had rolled to SILH6/MGCG6
- **Fix**: Fetch December using next-month contract symbols
- **File**: Data fetch scripts
