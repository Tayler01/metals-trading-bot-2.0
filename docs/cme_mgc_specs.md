# CME Micro Gold (MGC) Futures Contract Specifications

> Fetched: Sunday, April 12, 2026
> Sources: cmegroup.com, ampfutures.com, quantvps.com, ironbeam.com

## Contract Overview

| Specification | Value |
|---------------|-------|
| **Symbol** | MGC |
| **Exchange** | COMEX (CME Group) |
| **Contract Size** | 10 troy ounces of gold |
| **Relative Size** | 1/10th of standard Gold (GC) futures |
| **Minimum Price Fluctuation (Tick Size)** | $0.10 per troy ounce |
| **Tick Value** | $1.00 per contract |
| **Settlement** | Physical delivery |

## Trading Hours

| Session | Hours (Eastern Time) |
|---------|---------------------|
| Electronic (Globex) | Sunday 6:00 PM - Friday 5:00 PM ET |
| Daily Break | 5:00 PM - 6:00 PM ET |
| Trading nearly 24 hours | Yes, Sunday-Friday |

## Contract Months (Trading Months)

**Month codes:** G, J, M, Q, V, Z

| Code | Month |
|------|-------|
| G | February |
| J | April |
| M | June |
| Q | August |
| V | October |
| Z | December |

## Margin Requirements

**NOTE:** Margin requirements change frequently with market volatility. Always verify current margins with your broker.

| Type | Approximate Amount |
|------|-------------------|
| **Initial Margin** | ~$1,870 (broker-dependent) |
| **Maintenance Margin** | ~$1,700 (exchange minimum) |
| **Day Trade Margin** | Varies by broker (often lower) |

*Margins as of late 2025 data — verify current levels with your broker.*

## Symbology

| Platform | Symbol Format |
|----------|--------------|
| CME Globex | MGC |
| Databento | `MGC.FUT` (parent) or specific month like `MGCM6` |
| Tradovate | `MGCM6` (product + month + year) |
| Rithmic | `MGC` with exchange `CME` |

### Month Codes for Symbol Construction

| Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec |
|-----|-----|-----|-----|-----|-----|-----|-----|-----|-----|-----|-----|
| F | G | H | J | K | M | N | Q | U | V | X | Z |

Example: `MGCM6` = Micro Gold, June 2026

## Key Characteristics

- Designed for traders wanting smaller gold exposure
- 1/10th the size of standard Gold (GC) futures ($100/tick for GC vs $1/tick for MGC)
- Physically settled on COMEX
- Options available (OMG — Options on Micro Gold)
- Highly liquid during regular trading hours

## Related Contracts

| Contract | Symbol | Size | Tick Value |
|----------|--------|------|------------|
| Standard Gold | GC | 100 oz | $10.00 |
| **Micro Gold** | **MGC** | **10 oz** | **$1.00** |
| Micro Gold Options | OMG | 1 MGC | Varies |

## Links

- CME Product Page: https://www.cmegroup.com/markets/metals/precious/e-micro-gold.html
- Contract Specs: https://www.cmegroup.com/markets/metals/precious/e-micro-gold.contractSpecs.html
