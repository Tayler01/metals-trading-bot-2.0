# CME Micro Silver (SIL) Futures Contract Specifications

> Fetched: Sunday, April 12, 2026
> Sources: cmegroup.com, ampfutures.com, quantvps.com

## Contract Overview

| Specification | Value |
|---------------|-------|
| **Symbol** | SIL |
| **Exchange** | COMEX (CME Group) |
| **Contract Size** | 1,000 troy ounces of silver |
| **Relative Size** | 1/5th of standard Silver (SI) futures |
| **Minimum Price Fluctuation (Tick Size)** | $0.005 per troy ounce |
| **Tick Value** | $5.00 per contract |
| **Settlement** | Physical delivery |

**Note on tick size discrepancy:** AMP Futures lists tick size as $0.01 ($10.00/tick). CME official spec shows $0.005 ($5.00/tick). Verify with CME directly for the authoritative value.

## Trading Hours

| Session | Hours (Eastern Time) |
|---------|---------------------|
| Electronic (Globex) | Sunday 6:00 PM - Friday 5:00 PM ET |
| Daily Break | 5:00 PM - 6:00 PM ET (1 hour) |
| Trading nearly 24 hours | Yes, Sunday-Friday |

## Contract Months (Trading Months)

**Month codes:** F, H, K, N, U, V, X, Z

| Code | Month |
|------|-------|
| F | January |
| H | March |
| K | May |
| N | July |
| U | September |
| V | October |
| X | November |
| Z | December |

## Margin Requirements

**NOTE:** Margin requirements change frequently with market volatility. Always verify current margins with your broker.

| Type | Approximate Amount |
|------|-------------------|
| **Initial Margin** | ~$4,400 |
| **Maintenance Margin** | ~$4,000 |
| **Day Trade Margin** | Varies by broker (often lower) |

*Margins from web search results — verify current levels with your broker.*

## Symbology

| Platform | Symbol Format |
|----------|--------------|
| CME Globex | SIL |
| Databento | `SIL.FUT` (parent) or specific month |
| Tradovate | `SILN6` (product + month + year) |
| Rithmic | `SIL` with exchange `CME` |

### Month Codes for Symbol Construction

| Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec |
|-----|-----|-----|-----|-----|-----|-----|-----|-----|-----|-----|-----|
| F | G | H | J | K | M | N | Q | U | V | X | Z |

Example: `SILN6` = Micro Silver, July 2026

## Key Characteristics

- Designed for traders wanting smaller silver exposure
- 1/5th the size of standard Silver (SI) futures (5,000 oz, $25/tick)
- Physically settled on COMEX
- Good liquidity during regular trading hours

## Related Contracts

| Contract | Symbol | Size | Tick Value |
|----------|--------|------|------------|
| Standard Silver | SI | 5,000 oz | $25.00 |
| **Micro Silver** | **SIL** | **1,000 oz** | **$5.00** |

## Links

- CME Product Page: https://www.cmegroup.com/markets/metals/precious/1000-oz-silver.html
- Contract Specs: https://www.cmegroup.com/markets/metals/precious/1000-oz-silver.contractSpecs.html
- Micro Gold & Silver Overview: https://www.cmegroup.com/education/lessons/micro-gold-and-micro-silver-futures-product-overview
