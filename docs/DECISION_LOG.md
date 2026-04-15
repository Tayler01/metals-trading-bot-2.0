# Decision Log

## 2026-04-14: All exits use liquidatePosition
- **Why**: placeOrder opens opposite positions on flat accounts, creating orphans
- **Impact**: Eliminated position stacking bug

## 2026-04-14: Market orders for entries (not limit)
- **Why**: Limit orders only fill 64% of the time on SIL from Chicago VPS
- **Impact**: Accept ~2-3 tick entry slippage for 100% fill rate

## 2026-04-14: SIL baseline goes live first
- **Why**: $50-118/trade vs MGC's $10-17/trade — much more slippage headroom
- **Impact**: MGC on hold until execution improves

## 2026-04-13: Chicago VPS over Oracle Cloud
- **Why**: <1ms to CME vs ~15ms from Oracle. Databento doesn't work on Windows.
- **Impact**: Switched from Windows VPS to Ubuntu on TradingVPS

## 2026-04-13: Tradovate as single source of truth
- **Why**: Paper tracker diverged from reality, causing orphan positions
- **Impact**: Bot checks Tradovate position before every entry

## 2026-04-10: Tradovate over Webull for execution
- **Why**: Tradovate offers DMA to CME, Webull routes through market makers
- **Impact**: Lower slippage potential, direct exchange access

## 2026-03-28: Elephant bar strategy chosen
- **Why**: Backtested across multiple instruments, strongest edge on SIL and MGC
- **Impact**: All bots use elephant bar breakout with trend filter

## Strategy Parameters (current)
- Arrived at through extensive sweeps across Jan-Mar 2026 data
- tight_trail_ticks=10 may be too aggressive in strong trends (under investigation)
- Sweep running: tight_trail 10-40 across Q4 2025, Jan-Mar 2026, April 2026
