"""Sweep tight_trail_ticks from 10 to 40 across Q4 2025, Jan-Mar 2026, April 2026."""
import sys, os
sys.path.insert(0, "metals_unified_bot")
from metals_unified_backtest import *
import numpy as np

datasets = [
    ("Q4_2025", "results/sil_q4_2025_1s_clean.parquet"),
    ("Jan-Mar_2026", "results/sil_1s_data.parquet"),
    ("April_2026", "results/sil_april_full_1s.parquet"),
]

tight_values = [10, 15, 20, 25, 30, 35, 40]

print("=" * 110)
print("  SIL BASELINE — TIGHT TRAIL SWEEP (tight_trail_ticks = 10 to 40)")
print("=" * 110)
sys.stdout.flush()

# Header
hdr = "  {:<14s} {:>5s} {:>7s} {:>6s} {:>6s} {:>5s} {:>12s} {:>10s} {:>10s} {:>8s}"
print(hdr.format('Dataset', 'Trail', 'Trades', 'T/day', 'WR%', 'PF', 'Total PnL', '$/day', '$/trade', 'Max DD'))
print("  " + "-"*14 + " " + "-"*5 + " " + "-"*7 + " " + "-"*6 + " " + "-"*6 + " " + "-"*5 + " " + "-"*12 + " " + "-"*10 + " " + "-"*10 + " " + "-"*8)
sys.stdout.flush()

for ds_label, ds_path in datasets:
    df = fetch_data(ds_path)

    for tt in tight_values:
        p = StrategyParams(
            entry_ticks=5,
            long_trail_ticks=40, short_trail_ticks=40,
            trend_lookback=15, trend_threshold=30,
            use_live_time_filter=True, lock_override_ticks=0,
            lock_at_ticks=15, lock_stop_ticks=15,
            tight_trail_ticks=tt,
        )
        trades = run_backtest_dual(df, "sil", p)
        total = len(trades)
        if total == 0:
            print("  {:<14s} {:>5d} {:>7d}".format(ds_label, tt, 0))
            sys.stdout.flush()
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

        # Max drawdown
        cumulative = 0
        peak = 0
        max_dd = 0
        for t in trades:
            cumulative += t.pnl_dollars
            if cumulative > peak:
                peak = cumulative
            dd = peak - cumulative
            if dd > max_dd:
                max_dd = dd

        row = "  {:<14s} {:>5d} {:>7d} {:>6.1f} {:>5.1f}% {:>5.2f} ${:>11,.0f} ${:>9,.0f} ${:>9,.2f} ${:>7,.0f}"
        print(row.format(ds_label, tt, total, total/days, wr, pf, pnl, pnl/days, pnl/total, max_dd))
        sys.stdout.flush()

    print()

print("TIGHT TRAIL SWEEP COMPLETE")
