"""Q4 2025 backtest — SIL and MGC baseline on pre-war data."""
import sys, os
from metals_unified_backtest import *
from collections import defaultdict
import numpy as np

configs = [
    ("SIL_Baseline_Q4", "results/sil_q4_2025_1s_clean.parquet", "sil", 5, 0, 40, 40, 30),
    ("MGC_Baseline_Q4", "results/mgc_q4_2025_1s_clean.parquet", "mgc", 5, 0, 40, 35, 55),
]

for label, path, inst, entry, override, long_trail, short_trail, threshold in configs:
    df = fetch_data(path)
    lock_at = max(override, 15)
    p = StrategyParams(
        entry_ticks=entry,
        long_trail_ticks=long_trail, short_trail_ticks=short_trail,
        trend_lookback=15, trend_threshold=threshold,
        use_live_time_filter=True, lock_override_ticks=override,
        lock_at_ticks=lock_at, lock_stop_ticks=lock_at,
        tight_trail_ticks=10,
    )
    trades = run_backtest_dual(df, inst, p)
    total = len(trades)
    if total == 0:
        print("  SKIP: {} | 0 trades".format(label))
        continue

    pnl = sum(t.pnl_dollars for t in trades)
    winners = [t for t in trades if t.pnl_dollars > 0]
    losers = [t for t in trades if t.pnl_dollars <= 0]
    wr = round(100 * len(winners) / total, 1)
    pf = round(sum(t.pnl_dollars for t in winners) / abs(sum(t.pnl_dollars for t in losers)), 2) if losers else 0

    dates = set()
    for t in trades:
        if hasattr(t.entry_time, 'strftime'):
            dates.add(t.entry_time.strftime("%Y-%m-%d"))
    days = max(len(dates), 1)

    # Monthly breakdown
    monthly = defaultdict(lambda: {"trades": 0, "pnl": 0.0, "winners": 0, "losers": 0, "days": set()})
    for t in trades:
        if hasattr(t.entry_time, 'strftime'):
            m = t.entry_time.strftime("%Y-%m")
            d = t.entry_time.strftime("%Y-%m-%d")
        else:
            m = str(t.entry_time)[:7]
            d = str(t.entry_time)[:10]
        monthly[m]["trades"] += 1
        monthly[m]["pnl"] += t.pnl_dollars
        monthly[m]["days"].add(d)
        if t.pnl_dollars > 0:
            monthly[m]["winners"] += 1
        else:
            monthly[m]["losers"] += 1

    print("")
    print("=== {} ===".format(label))
    print("  Trades: {}, Days: {}".format(total, days))
    print("  Total PnL: ${:,.2f}".format(pnl))
    print("  Avg/trade: ${:,.2f}".format(pnl / total))
    print("  Avg/day: ${:,.2f}".format(pnl / days))
    print("  Trades/day: {:.1f}".format(total / days))
    print("  WR: {}%, PF: {}".format(wr, pf))

    print("")
    print("  Monthly Breakdown:")
    hdr = "  {:<10s} {:>7s} {:>6s} {:>6s} {:>12s} {:>10s} {:>10s}"
    print(hdr.format('Month', 'Trades', 'T/day', 'WR%', 'PnL', '$/day', '$/trade'))
    print("  " + "-"*10 + " " + "-"*7 + " " + "-"*6 + " " + "-"*6 + " " + "-"*12 + " " + "-"*10 + " " + "-"*10)
    for m in sorted(monthly.keys()):
        md = monthly[m]
        md_days = len(md["days"])
        md_wr = round(100 * md["winners"] / md["trades"], 1) if md["trades"] > 0 else 0
        md_tpd = round(md["trades"] / md_days, 1) if md_days > 0 else 0
        md_dpd = round(md["pnl"] / md_days, 2) if md_days > 0 else 0
        md_dpt = round(md["pnl"] / md["trades"], 2) if md["trades"] > 0 else 0
        row = "  {:<10s} {:>7d} {:>6.1f} {:>5.1f}% ${:>11,.2f} ${:>9,.2f} ${:>9,.2f}"
        print(row.format(m, md["trades"], md_tpd, md_wr, md["pnl"], md_dpd, md_dpt))

    sys.stdout.flush()

print("\nQ4 2025 BACKTEST COMPLETE")
