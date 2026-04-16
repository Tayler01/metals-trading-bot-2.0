# CME Micro Gold (MGC) Reference Snapshot

Reference notes for the MGC contract used in this repo. Use CME and your broker as the authority for current tradability, hours, and margin policy.

## Core Contract Facts
| Specification | Value |
|---------------|-------|
| Symbol | MGC |
| Exchange | COMEX (CME Group) |
| Contract size | 10 troy ounces of gold |
| Relative size | 1/10 of standard Gold (`GC`) |
| Minimum tick | $0.10 per troy ounce |
| Tick value | $1.00 per contract |
| Settlement | Physical delivery |

## Trading Session Notes
- Electronic trading runs nearly 24 hours during the standard CME weekly cycle.
- There is a daily maintenance break.
- Re-check the CME product page for the current schedule and holiday treatment.

## Contract Months
- Main cycle used in this repo: February, April, June, August, October, December.
- Example month code mapping:
  - `G` = February
  - `J` = April
  - `M` = June
  - `Q` = August
  - `V` = October
  - `Z` = December

## Repo Symbology Notes
| Platform | Format |
|----------|--------|
| CME/Globex | `MGC` root |
| Databento | explicit month contracts such as `MGCM6` |
| Tradovate | month contract such as `MGCM6` |
| Rithmic | root plus exchange mapping in the runtime |

## Important Repo Rule
- For Databento historical downloads in this repo, use explicit month contracts.
- Do not use parent symbols like `MGC.FUT` for backtest regeneration.

## Reference Links
- CME product page: https://www.cmegroup.com/markets/metals/precious/e-micro-gold.html
- CME contract specs: https://www.cmegroup.com/markets/metals/precious/e-micro-gold.contractSpecs.html
