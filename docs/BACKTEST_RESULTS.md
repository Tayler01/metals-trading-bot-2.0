# Backtest Results — Last Updated April 14, 2026

All results use clean single-contract data. No multi-contract inflation.

## SIL Baseline — All Periods

| Period | Market | Trades/day | WR% | PF | $/trade | $/day |
|--------|--------|-----------|-----|-----|---------|-------|
| Oct 2025 | Normal | 33.0 | 66.0% | 1.84 | $53.84 | $1,777 |
| Nov 2025 | Normal | 27.5 | 69.9% | — | $50.57 | $1,393 |
| Dec 2025 | Holiday | 38.4 | 47.1% | 1.57 | $60.51 | $2,323 |
| Jan 2026 | Pre-war | 63.0 | 25.0% | — | $118.52 | $7,467 |
| Feb 2026 | War starts 2/28 | 68.5 | 24.2% | — | $97.61 | $6,690 |
| Mar 2026 | War escalation | 59.9 | 27.0% | — | $88.46 | $5,298 |
| Apr 2026 (4/1-4/14) | War peak | 41.8 | 41.2% | 1.44 | $52.50 | $2,196 |

**SIL floor**: $50.57/trade (Nov 2025, normal market). Profitable every month tested.

## MGC Baseline — All Periods

| Period | Market | Trades/day | WR% | PF | $/trade | $/day |
|--------|--------|-----------|-----|-----|---------|-------|
| Oct 2025 | Normal | 45.5 | 30.9% | 1.38 | $10.48 | $477 |
| Nov 2025 | Normal | — | — | — | — | — |
| Dec 2025 | Holiday | 46.1 | 39.8% | 1.47 | $11.22 | $517 |
| Jan 2026 | Pre-war | 64.5 | 25.8% | — | $17.48 | $1,127 |
| Feb 2026 | War starts 2/28 | 89.5 | 16.9% | — | $9.86 | $882 |
| Mar 2026 | War escalation | 84.2 | 17.5% | — | $15.11 | $1,272 |
| Apr 2026 (4/1-4/14) | War peak | 62.8 | 22.6% | 1.41 | $12.41 | $779 |

**MGC floor**: $9.86/trade (Feb 2026). Dangerously thin for slippage.

## Slippage Tolerance
- SIL: ~20 ticks before breakeven ($50/trade / $5 per tick = 10 ticks minimum)
- MGC: ~10 ticks before breakeven ($10/trade / $1 per tick = 10 ticks, but less margin)
- Observed entry slippage from Chicago VPS: ~2-3 ticks on SIL

## Pending: Tight Trail Sweep
- Sweeping tight_trail_ticks from 10 to 40 across all 3 periods
- Current value (10) may exit too early in strong trends
- Results pending (~3 hours runtime)

## Data Sources
- Oct-Nov 2025: MGCZ5, SILZ5 (Dec 2025 expiry contracts)
- Dec 2025: MGCG6, SILH6 (Feb/Jan 2026 contracts — front month after Dec roll)
- Jan-Mar 2026: MGC.FUT, SIL.FUT parent symbol (single contract per period)
- Apr 2026: MGCM6, SILK6 (specific front month contracts)
