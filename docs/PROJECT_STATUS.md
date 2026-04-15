# Project Status — Last Updated April 14, 2026

## What We're Building
Automated futures trading bots for Micro Silver (SIL) and Micro Gold (MGC) using:
- Databento for 1-second market data streaming
- Tradovate for DMA order execution (direct to CME)
- Chicago VPS for low-latency (<1ms to CME)
- Elephant bar breakout strategy with trend filter

## Current State

### SIL Baseline Bot (PRIMARY)
- **Status**: Running on demo on Chicago VPS
- **Execution**: Tradovate REST + WebSocket
- **Strategy**: 5-tick entry, 40-tick trail, 15-tick profit lock, 10-tick tight trail
- **Edge**: $50-$118/trade depending on market regime
- **Slippage tolerance**: ~20 ticks before breakeven
- **Next step**: Stable demo session, then live with small size

### MGC Baseline Bot
- **Status**: Backtested, not deployed
- **Edge**: $10-$17/trade — too thin for live with current slippage
- **Next step**: Monitor, may deploy if slippage improves

### Rithmic Integration
- **Status**: Code written, waiting on API approval (submitted April 10)
- **Purpose**: Alternative to Tradovate, potentially lower latency

## Architecture
```
Databento (1s OHLCV) → Bot Logic (elephant detection + trend filter) → Tradovate API (market orders)
                                                                     ↓
                                                              Discord alerts
                                                              Paper tracker
```

## Key Parameters (SIL Baseline)
- entry_ticks: 5 (minimum elephant bar size)
- long_trail_ticks: 40 (initial trailing stop)
- short_trail_ticks: 40
- be_at_ticks: 10 (breakeven trigger)
- lock_at_ticks: 15 (profit lock trigger)
- lock_stop_ticks: 15 (minimum profit locked)
- tight_trail_ticks: 10 (trail tightens after profit lock)
- trend_lookback: 15 (minutes for trend calculation)
- trend_threshold: 30% (score needed for directional filter)

## Key Parameters (MGC Baseline)
- Same as SIL except:
- short_trail_ticks: 35
- trend_threshold: 55%
