# Decision Log

## 2026-04-14: All exits use liquidatePosition
- Why: opposite-direction `placeOrder` can open a new position on a flat account instead of safely flattening.
- Impact: removed the position-stacking/orphan risk from the Tradovate close path.

## 2026-04-14: Market orders for entries, not limits
- Why: limit entries were underfilling badly in the observed SIL runtime from the Chicago VPS path.
- Impact: accepted some entry slippage in exchange for materially better fill reliability.

## 2026-04-14: SIL baseline goes first
- Why: SIL has materially more slippage headroom than MGC in the stored backtest results.
- Impact: MGC remains backtested but not deployed.

## 2026-04-13: Chicago VPS over Oracle Cloud
- Why: lower latency to CME and a Linux environment that works cleanly with the market-data/runtime stack.
- Impact: operational focus shifted to Linux-host deployment instead of the older Windows VPS path.

## 2026-04-13: Tradovate is the source of truth for live position state
- Why: paper state alone can drift from broker reality and create orphans.
- Impact: Tradovate position checks now gate entries and reconciliation.

## 2026-04-10: Tradovate over Webull for the primary live path
- Why: direct futures-focused execution fit the repo's live goals better than the earlier Webull path.
- Impact: Tradovate became the primary live progression target, while Webull remains supported.

## 2026-03-28: Elephant bar strategy chosen
- Why: it produced the strongest stored results across the instruments being tracked here.
- Impact: the production and backtest surfaces all center on the same breakout-plus-trend-filter model.

## Current Strategy Notes
- `tight_trail_ticks=10` is still under review for trend-following behavior.
- More strategy regression coverage and stricter data validation remain on the active backlog.
