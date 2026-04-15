"""April 2026 backtest — all 4 strategies on war-era data."""
import sys, os
sys.path.insert(0, "metals_unified_bot")
from metals_unified_backtest import *
import numpy as np
from collections import defaultdict

# Load April data
mgc_df = fetch_data("results/mgc_april_1s.parquet")
sil_df = fetch_data("results/sil_april_1s.parquet")

configs = [
    ("MGC_Baseline", mgc_df, "mgc", 5, 0, 40, 35, 55),
    ("MGC_Override", mgc_df, "mgc", 5, 15, 40, 35, 55),
    ("SIL_Baseline", sil_df, "sil", 5, 0, 40, 40, 30),
    ("SIL_Override", sil_df, "sil", 5, 15, 40, 40, 30),
]

print("=" * 100)
print("  APRIL 2026 BACKTEST — ALL 4 STRATEGIES")
print("  Period: April 1-12, 2026 (war-era volatility)")
print("=" * 100)
sys.stdout.flush()

results = []

for label, df, inst, entry, override, long_trail, short_trail, threshold in configs:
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

    spec = INSTRUMENTS[inst]
    pnl_per_tick = spec["pnl_per_tick"]

    total = len(trades)
    if total == 0:
        print("  SKIP: {} | 0 trades".format(label))
        sys.stdout.flush()
        continue

    winners = [t for t in trades if t.pnl_dollars > 0]
    losers = [t for t in trades if t.pnl_dollars <= 0]
    raw_pnl = sum(t.pnl_dollars for t in trades)
    wr = round(100 * len(winners) / total, 1)
    avg_trade = round(raw_pnl / total, 2)
    avg_win = round(np.mean([t.pnl_dollars for t in winners]), 2) if winners else 0
    avg_lose = round(np.mean([t.pnl_dollars for t in losers]), 2) if losers else 0
    pf = round(sum(t.pnl_dollars for t in winners) / abs(sum(t.pnl_dollars for t in losers)), 2) if losers else 0

    # Count trading days
    dates = set()
    for t in trades:
        if hasattr(t.entry_time, 'strftime'):
            dates.add(t.entry_time.strftime("%m/%d"))
        else:
            dates.add(str(t.entry_time)[:5])
    num_days = max(len(dates), 1)

    trades_per_day = round(total / num_days, 1)
    daily_pnl = round(raw_pnl / num_days, 2)
    break_even_slip = round(raw_pnl / total, 2)
    break_even_ticks = round(break_even_slip / pnl_per_tick, 1)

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

    # Max consecutive losses
    max_streak = 0
    streak = 0
    for t in trades:
        if t.pnl_dollars <= 0:
            streak += 1
            if streak > max_streak:
                max_streak = streak
        else:
            streak = 0

    # Daily breakdown
    daily = defaultdict(lambda: {"trades": 0, "pnl": 0.0, "winners": 0, "losers": 0})
    for t in trades:
        if hasattr(t.entry_time, 'strftime'):
            d = t.entry_time.strftime("%m/%d")
        else:
            d = str(t.entry_time)[:5]
        daily[d]["trades"] += 1
        daily[d]["pnl"] += t.pnl_dollars
        if t.pnl_dollars > 0:
            daily[d]["winners"] += 1
        else:
            daily[d]["losers"] += 1

    red_days = sum(1 for d in daily.values() if d["pnl"] < 0)
    green_days = len(daily) - red_days

    results.append({
        'label': label, 'total': total, 'num_days': num_days,
        'trades_per_day': trades_per_day, 'wr': wr, 'pf': pf,
        'avg_trade': avg_trade, 'avg_win': avg_win, 'avg_lose': avg_lose,
        'raw_pnl': round(raw_pnl), 'daily_pnl': daily_pnl,
        'max_dd': round(max_dd), 'max_streak': max_streak,
        'break_even_slip': break_even_slip, 'break_even_ticks': break_even_ticks,
        'green_days': green_days, 'red_days': red_days,
        'daily': dict(sorted(daily.items())),
        'biggest_win': round(max(t.pnl_dollars for t in trades), 2),
        'biggest_lose': round(min(t.pnl_dollars for t in trades), 2),
    })

    print("  DONE: {} | {} trades | ${:,.0f} | {:.0f}s".format(
        label, total, raw_pnl, 0))
    sys.stdout.flush()

# Summary table
print()
hdr = "  {:<22s} {:>7s} {:>6s} {:>6s} {:>5s} {:>10s} {:>10s} {:>8s} {:>8s} {:>6s} {:>8s}"
print(hdr.format('Strategy', 'Trades', 'T/day', 'WR%', 'PF', 'Total PnL', '$/day', 'Max DD', 'BE tks', 'G/R', 'Streak'))
print("  " + "-"*22 + " " + "-"*7 + " " + "-"*6 + " " + "-"*6 + " " + "-"*5 + " " + "-"*10 + " " + "-"*10 + " " + "-"*8 + " " + "-"*8 + " " + "-"*6 + " " + "-"*8)

for r in results:
    gr = "{}/{}".format(r['green_days'], r['red_days'])
    row = "  {:<22s} {:>7d} {:>6.0f} {:>5.1f}% {:>5.2f} ${:>9,d} ${:>9,.0f} ${:>7,d} {:>7.1f}t {:>6s} {:>7d}"
    print(row.format(r['label'], r['total'], r['trades_per_day'], r['wr'], r['pf'],
                     r['raw_pnl'], r['daily_pnl'], r['max_dd'], r['break_even_ticks'],
                     gr, r['max_streak']))

# Daily breakdown for each
for r in results:
    print()
    print("  {} — DAILY BREAKDOWN (April 2026)".format(r['label']))
    print("  {:<8s} {:>7s} {:>6s} {:>6s} {:>10s}".format('Date', 'Trades', 'W', 'L', 'P&L'))
    print("  " + "-"*8 + " " + "-"*7 + " " + "-"*6 + " " + "-"*6 + " " + "-"*10)
    for date, d in sorted(r['daily'].items()):
        marker = " " if d["pnl"] >= 0 else "X"
        wr_d = round(100*d["winners"]/d["trades"], 0) if d["trades"] > 0 else 0
        print("  {:<8s} {:>7d} {:>6d} {:>6d} ${:>9,.2f}{}".format(
            date, d["trades"], d["winners"], d["losers"], d["pnl"], marker))

# Slippage table
print()
print("  DAILY P&L AFTER SLIPPAGE — April 2026")
slip_hdr = "  {:<22s} {:>8s} {:>8s} {:>8s} {:>8s} {:>8s} {:>9s}"
slips_mgc = [0, 1, 2, 3, 5, 7]
slips_sil = [0, 1, 2, 3, 5, 7]
print(slip_hdr.format('Strategy', '0t', '1t', '2t', '3t', '5t', '7t'))
print("  " + "-"*22 + (" " + "-"*8)*6)

for r in results:
    ppt = 1.0 if "MGC" in r['label'] else 5.0
    line = "  {:<22s}".format(r['label'])
    for slip in [0, 1, 2, 3, 5, 7]:
        adj = r['raw_pnl'] - (r['total'] * slip * ppt)
        daily = round(adj / r['num_days'], 0)
        marker = " " if daily > 0 else "X"
        line += " ${:>6,.0f}{}".format(daily, marker)
    print(line)

print("\nAPRIL BACKTEST COMPLETE")
