# Backtest Results - Last Updated April 14, 2026

These results reflect the stored backtest outputs that were in use during the April 2026 audit pass. Re-run the backtests before using these numbers for a new trading decision.

## SIL Baseline - All Periods

| Period | Market | Trades/day | WR% | PF | $/trade | $/day |
|--------|--------|-----------:|----:|---:|--------:|------:|
| Oct 2025 | Normal | 33.0 | 66.0% | 1.84 | $53.84 | $1,777 |
| Nov 2025 | Normal | 27.5 | 69.9% | n/a | $50.57 | $1,393 |
| Dec 2025 | Holiday | 38.4 | 47.1% | 1.57 | $60.51 | $2,323 |
| Jan 2026 | Pre-war | 63.0 | 25.0% | n/a | $118.52 | $7,467 |
| Feb 2026 | Regime shift late month | 68.5 | 24.2% | n/a | $97.61 | $6,690 |
| Mar 2026 | High-volatility month | 59.9 | 27.0% | n/a | $88.46 | $5,298 |
| Apr 2026 (4/1-4/14) | High-volatility month | 41.8 | 41.2% | 1.44 | $52.50 | $2,196 |

**SIL floor:** $50.57/trade (Nov 2025, normal market).

## MGC Baseline - All Periods

| Period | Market | Trades/day | WR% | PF | $/trade | $/day |
|--------|--------|-----------:|----:|---:|--------:|------:|
| Oct 2025 | Normal | 45.5 | 30.9% | 1.38 | $10.48 | $477 |
| Nov 2025 | Normal | n/a | n/a | n/a | n/a | n/a |
| Dec 2025 | Holiday | 46.1 | 39.8% | 1.47 | $11.22 | $517 |
| Jan 2026 | Pre-war | 64.5 | 25.8% | n/a | $17.48 | $1,127 |
| Feb 2026 | Regime shift late month | 89.5 | 16.9% | n/a | $9.86 | $882 |
| Mar 2026 | High-volatility month | 84.2 | 17.5% | n/a | $15.11 | $1,272 |
| Apr 2026 (4/1-4/14) | High-volatility month | 62.8 | 22.6% | 1.41 | $12.41 | $779 |

**MGC floor:** $9.86/trade (Feb 2026). This remains much thinner than SIL and is the reason MGC is still not deployed.

## Notes
- `n/a` means that metric was not captured in the stored summary, not that it was zero.
- SIL retained materially more slippage headroom than MGC in every period captured here.
- The repo's current safety stance is still to prioritize SIL for live progression and keep MGC disabled unless execution economics improve.

## Slippage Context
- SIL: roughly 10 ticks to breakeven at the recorded floor level, with better upside in stronger months.
- MGC: roughly 10 ticks to breakeven at the recorded floor level, but with less room for execution noise.
- Historical notes in this file are not a substitute for fresh broker-side fill analysis.

## Data Provenance
- Oct-Nov 2025 snapshots used the stored Q4 clean datasets already present in the repo.
- Dec 2025 snapshots used the next-front-month contract workflow after the December roll.
- Jan-Mar 2026 snapshots came from the repo's earlier dataset generation path.
- April 2026 snapshots were regenerated with explicit contract symbols (`MGCM6`, `SILK6`) after the parent-symbol corruption bug was fixed.

## Important Regeneration Rule
- If you regenerate any Databento historical datasets for backtests, use explicit month contracts with `stype_in="raw_symbol"`.
- Do not use parent symbols like `MGC.FUT` or `SIL.FUT` for backtest downloads in this repo.
