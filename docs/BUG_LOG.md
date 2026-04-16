# Bug Log

## BUG-001: WebSocket Auth Format (CRITICAL - cost $992)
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
- **Date**: April 13-15, 2026
- **Impact**: Multiple positions opened when only 1 should exist
- **Root cause**: Using `/order/placeOrder` with opposing direction to "close" positions. On flat accounts, this opens the opposite position instead of doing nothing
- **Fix**: All close operations now use `/order/liquidatePosition`
- **File**: metals_sil_tradovate.py, metals_override_tradovate.py, tradovate_trader.py

## BUG-004: False "TRADOVATE EXIT FAILED" Logging
- **Date**: April 14, 2026
- **Impact**: Cosmetic - logged FAILED when exit actually succeeded
- **Root cause**: `exit_status = "OK" if result else "FAILED"` - `liquidatePosition` returns `{}` (empty dict, falsy in Python) when account is already flat
- **Fix**: Changed to `result is not None` check
- **File**: metals_sil_tradovate.py, metals_override_tradovate.py

## BUG-005: Duplicate Log Lines
- **Date**: April 14, 2026
- **Impact**: Cosmetic - every log line appeared twice
- **Root cause**: Python FileHandler writes to `sil_tradovate.log` and `nohup` redirects stdout (StreamHandler) to the same file
- **Fix**: Changed `nohup` to redirect to `/dev/null` instead of the log file
- **File**: Startup command (not code)

## BUG-006: April Backtest Data Corruption
- **Date**: April 13, 2026
- **Impact**: Inflated backtest results ($178k/day instead of real numbers)
- **Root cause**: Parent symbol `MGC.FUT` pulled multiple contract months creating duplicate bars
- **Fix**: Fetch with specific contract symbols (`MGCM6`, `SILK6`)
- **File**: fetch_april_data.py

## BUG-007: December 2025 Data Empty
- **Date**: April 14, 2026
- **Impact**: Missing month in backtest comparison
- **Root cause**: Fetched `SILZ5`/`MGCZ5` (Dec expiry contracts) which had no volume in December. Front month had rolled to `SILH6`/`MGCG6`
- **Fix**: Fetch December using next-month contract symbols
- **File**: Data fetch scripts

## BUG-008: Tradovate Position Cache Misattributed Instruments
- **Date**: April 15, 2026
- **Impact**: Flat-account verification and entry gating could read the wrong instrument's `netPos`
- **Root cause**: The SIL Tradovate bot matched non-zero positions to the first tracked instrument instead of mapping by `contractId`
- **Fix**: Added contract-aware position mapping in `tradovate_trader.py` and updated the SIL bot cache to use it
- **File**: tradovate_trader.py, metals_sil_tradovate.py

## BUG-009: Emergency Close Could Fall Back to Unsafe placeOrder
- **Date**: April 15, 2026
- **Impact**: An emergency close without `contractId` could still open the opposite side on a flat account
- **Root cause**: `_emergency_close()` used `placeOrder` as a fallback when contract lookup failed
- **Fix**: Emergency close now refuses that fallback and halts safely instead
- **File**: tradovate_trader.py

## BUG-010: Live Bots Silently Fell Back to Paper Mode on Import Failure
- **Date**: April 15, 2026
- **Impact**: Clean checkouts could appear to start normally while live broker execution was actually disabled
- **Root cause**: Production entry points imported sibling broker modules without bootstrapping `bot/execution`, then treated `ImportError` as "module not available" and continued in paper mode
- **Fix**: Added shared execution bootstrap logic and explicit fail-fast errors for live runs unless `--paper-only` is set
- **File**: execution_bootstrap.py, metals_*_tradovate.py, metals_*_rithmic.py, metals_*_production.py, metals_unified_paper.py

## BUG-011: Webull SIL and Unified Bots Still Required the Removed Legacy Module
- **Date**: April 15, 2026
- **Impact**: SIL and unified Webull entry points could not start on a clean checkout because they still depended on `webull_metals_trade`, which is not present in this repo
- **Root cause**: MGC had already moved to `webull_metals_trade_v2`, but SIL and unified entry points still imported and called the older interface
- **Fix**: Standardized both bots on `webull_metals_trade_v2`, added V2 stop guards, started the Webull event stream at startup sync, and removed the remaining legacy `place_order()` calls
- **File**: metals_sil_production.py, metals_unified_paper.py

## BUG-012: April Data Fetch Script Reintroduced Parent-Symbol Corruption
- **Date**: April 15, 2026
- **Impact**: Re-running the April fetch could recreate duplicate or mixed-contract backtest data
- **Root cause**: `fetch_april_data.py` still used `MGC.FUT` and `SIL.FUT` with `stype_in="parent"` and looked for a non-existent env file path
- **Fix**: Switched the script to explicit contract symbols (`MGCM6`, `SILK6`), repo-level env discovery, and explicit output directory creation
- **File**: fetch_april_data.py

## BUG-013: Deploy Scripts Drifted Away From the Current Runtime Layout
- **Date**: April 15, 2026
- **Impact**: Oracle deploy scripts copied deleted files, missed `execution_bootstrap.py`, and no longer matched the current bot import path
- **Root cause**: The scripts were still written for the old flat deploy layout and legacy Webull file names
- **Fix**: Reworked deploy scripts to copy the current `bot/production` and `bot/execution` structure, use a single systemd `EnvironmentFile`, and default to safe live settings
- **File**: metals_mgc_prod_deploy.sh, metals_sil_prod_deploy.sh, metals_override_deploy.sh

## BUG-014: Live Tick Routing Still Relied on Price Thresholds
- **Date**: April 15, 2026
- **Impact**: A bad tick or future instrument expansion could route market data to the wrong tracker
- **Root cause**: Several live bots still used `c > 500` / `c < 500` as a routing fallback instead of the subscribed symbol mapping
- **Fix**: Added shared runtime helpers and switched Databento routing to the client symbology map from `instrument_id` to raw symbol; removed the Rithmic price fallback
- **File**: runtime_helpers.py, metals_*_tradovate.py, metals_*_production.py, metals_*_rithmic.py, metals_unified_paper.py

## BUG-015: Windows Status Commands Could Crash on CP1252 Consoles
- **Date**: April 15, 2026
- **Impact**: `--status` and other CLI inspection commands could fail with `UnicodeEncodeError` on default Windows terminals
- **Root cause**: The production entry points printed emoji directly to stdout without handling non-UTF-8 console encodings
- **Fix**: Added shared console-safe printing that replaces unsupported characters instead of crashing
- **File**: runtime_helpers.py, metals_*_tradovate.py, metals_*_production.py, metals_*_rithmic.py, metals_unified_paper.py
