# CME Micro Silver (SIL) Reference Snapshot

Reference notes for the SIL contract used in this repo. Use CME and your broker as the authority for current tradability, hours, and margin policy.

## Core Contract Facts
| Specification | Value |
|---------------|-------|
| Symbol | SIL |
| Exchange | COMEX (CME Group) |
| Contract size | 1,000 troy ounces of silver |
| Relative size | 1/5 of standard Silver (`SI`) |
| Minimum tick | $0.005 per troy ounce |
| Tick value | $5.00 per contract |
| Settlement | Physical delivery |

## Trading Session Notes
- Electronic trading runs nearly 24 hours during the standard CME weekly cycle.
- There is a daily maintenance break.
- Re-check the CME product page for the current schedule and holiday treatment.

## Contract Months
- Main cycle used in this repo includes January, March, May, July, September, October, November, and December.
- Example month code mapping:
  - `F` = January
  - `H` = March
  - `K` = May
  - `N` = July
  - `U` = September
  - `V` = October
  - `X` = November
  - `Z` = December

## Repo Symbology Notes
| Platform | Format |
|----------|--------|
| CME/Globex | `SIL` root |
| Databento | explicit month contracts such as `SILK6` |
| Tradovate | month contract such as `SILN6` or the current front month |
| Rithmic | root plus exchange mapping in the runtime |

## Important Repo Rule
- For Databento historical downloads in this repo, use explicit month contracts.
- Do not use parent symbols like `SIL.FUT` for backtest regeneration.

## Reference Links
- CME product page: https://www.cmegroup.com/markets/metals/precious/1000-oz-silver.html
- CME contract specs: https://www.cmegroup.com/markets/metals/precious/1000-oz-silver.contractSpecs.html
- CME overview: https://www.cmegroup.com/education/lessons/micro-gold-and-micro-silver-futures-product-overview
