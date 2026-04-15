"""Daily breakdown for all 4 strategies — PNL, DD, WR, trades per day.
Saves incrementally after each strategy completes."""
import sys, os, json
sys.path.insert(0, "metals_unified_bot")
from metals_unified_backtest import *
import numpy as np
from collections import defaultdict

mgc_df = fetch_data("results/mgc_1s_data.parquet")
sil_df = fetch_data("results/sil_1s_data.parquet")

configs = [
    ("MGC_Baseline", mgc_df, "mgc", 5, 0, 40, 35, 55),
    ("MGC_Override", mgc_df, "mgc", 5, 15, 40, 35, 55),
    ("SIL_Baseline", sil_df, "sil", 5, 0, 40, 40, 30),
    ("SIL_Override", sil_df, "sil", 5, 15, 40, 40, 30),
]

all_results = {}

for label, df, inst, entry, override, long_trail, short_trail, threshold in configs:
    print("Starting: {} ...".format(label))
    sys.stdout.flush()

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

    # Group trades by date
    daily = defaultdict(lambda: {"trades": 0, "winners": 0, "losers": 0, "pnl": 0.0,
                                  "gross_profit": 0.0, "gross_loss": 0.0,
                                  "long_trades": 0, "short_trades": 0,
                                  "long_pnl": 0.0, "short_pnl": 0.0,
                                  "biggest_win": 0.0, "biggest_lose": 0.0})

    for t in trades:
        # Extract date from entry_time (format: "MM/DD HH:MM:SS" or similar)
        # entry_time may be a Timestamp or string depending on backtest engine
        if hasattr(t.entry_time, 'strftime'):
            date_str = t.entry_time.strftime("%m/%d")
        else:
            date_str = str(t.entry_time)[:5]  # "MM/DD"
        d = daily[date_str]
        d["trades"] += 1
        d["pnl"] += t.pnl_dollars
        if t.pnl_dollars > 0:
            d["winners"] += 1
            d["gross_profit"] += t.pnl_dollars
            if t.pnl_dollars > d["biggest_win"]:
                d["biggest_win"] = t.pnl_dollars
        else:
            d["losers"] += 1
            d["gross_loss"] += abs(t.pnl_dollars)
            if t.pnl_dollars < d["biggest_lose"]:
                d["biggest_lose"] = t.pnl_dollars
        if t.direction == "LONG":
            d["long_trades"] += 1
            d["long_pnl"] += t.pnl_dollars
        else:
            d["short_trades"] += 1
            d["short_pnl"] += t.pnl_dollars

    # Calculate daily drawdown (intraday DD per day)
    for date_str in daily:
        day_trades = [t for t in trades if (t.entry_time.strftime("%m/%d") if hasattr(t.entry_time, 'strftime') else str(t.entry_time)[:5]) == date_str]
        cumulative = 0
        peak = 0
        max_dd = 0
        for t in day_trades:
            cumulative += t.pnl_dollars
            if cumulative > peak:
                peak = cumulative
            dd = peak - cumulative
            if dd > max_dd:
                max_dd = dd
        daily[date_str]["intraday_dd"] = round(max_dd, 2)
        daily[date_str]["wr"] = round(100 * daily[date_str]["winners"] / daily[date_str]["trades"], 1) if daily[date_str]["trades"] > 0 else 0

    # Overall stats
    total = len(trades)
    winners = [t for t in trades if t.pnl_dollars > 0]
    losers = [t for t in trades if t.pnl_dollars <= 0]
    raw_pnl = sum(t.pnl_dollars for t in trades)

    # Max drawdown (cumulative)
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

    strategy_result = {
        "label": label,
        "total_trades": total,
        "trades_per_day": round(total / 77, 1),
        "win_rate": round(100 * len(winners) / total, 1) if total > 0 else 0,
        "profit_factor": round(sum(t.pnl_dollars for t in winners) / abs(sum(t.pnl_dollars for t in losers)), 2) if losers else 0,
        "total_pnl": round(raw_pnl, 2),
        "daily_avg_pnl": round(raw_pnl / 77, 2),
        "avg_trade": round(raw_pnl / total, 2) if total > 0 else 0,
        "avg_winner": round(np.mean([t.pnl_dollars for t in winners]), 2) if winners else 0,
        "avg_loser": round(np.mean([t.pnl_dollars for t in losers]), 2) if losers else 0,
        "biggest_winner": round(max(t.pnl_dollars for t in trades), 2) if trades else 0,
        "biggest_loser": round(min(t.pnl_dollars for t in trades), 2) if trades else 0,
        "max_drawdown": round(max_dd, 2),
        "max_losing_streak": max_streak,
        "be_slippage_dollars": round(raw_pnl / total, 2) if total > 0 else 0,
        "be_slippage_ticks": round((raw_pnl / total) / pnl_per_tick, 1) if total > 0 else 0,
        "daily_breakdown": {k: {kk: round(vv, 2) if isinstance(vv, float) else vv for kk, vv in v.items()} for k, v in sorted(daily.items())},
    }

    all_results[label] = strategy_result

    # Save incrementally
    with open("results/all_strategies_daily.json", "w") as f:
        json.dump(all_results, f, indent=2)

    print("  DONE: {} | {} trades | ${:,.0f} | DD ${:,.0f} | streak {}".format(
        label, total, raw_pnl, max_dd, max_streak))
    sys.stdout.flush()

# Print summary
print()
print("=" * 100)
print("  ALL 4 STRATEGIES — COMPLETE COMPARISON")
print("  Data: Jan 1 - Mar 31, 2026 (77 trading days, 1-second resolution)")
print("=" * 100)

hdr = "  {:<22s} {:>12s} {:>12s} {:>12s} {:>12s}"
print(hdr.format("", "MGC Base", "MGC Override", "SIL Base", "SIL Override"))
print("  " + "-"*22 + (" " + "-"*12)*4)

labels = ["MGC_Baseline", "MGC_Override", "SIL_Baseline", "SIL_Override"]
rows = [
    ("Trades", ["{:,d}".format(all_results[l]["total_trades"]) for l in labels]),
    ("Trades/day", ["{:.0f}".format(all_results[l]["trades_per_day"]) for l in labels]),
    ("Win rate", ["{:.1f}%".format(all_results[l]["win_rate"]) for l in labels]),
    ("Profit factor", ["{:.2f}".format(all_results[l]["profit_factor"]) for l in labels]),
    ("Total P&L", ["${:,d}".format(int(all_results[l]["total_pnl"])) for l in labels]),
    ("Daily P&L", ["${:,.0f}".format(all_results[l]["daily_avg_pnl"]) for l in labels]),
    ("Avg/trade", ["${:.2f}".format(all_results[l]["avg_trade"]) for l in labels]),
    ("Avg winner", ["${:.2f}".format(all_results[l]["avg_winner"]) for l in labels]),
    ("Avg loser", ["${:.2f}".format(all_results[l]["avg_loser"]) for l in labels]),
    ("Biggest winner", ["${:,.2f}".format(all_results[l]["biggest_winner"]) for l in labels]),
    ("Biggest loser", ["${:.2f}".format(all_results[l]["biggest_loser"]) for l in labels]),
    ("Max DD", ["${:,d}".format(int(all_results[l]["max_drawdown"])) for l in labels]),
    ("Max lose streak", ["{}".format(all_results[l]["max_losing_streak"]) for l in labels]),
    ("BE slippage", ["{:.1f}t".format(all_results[l]["be_slippage_ticks"]) for l in labels]),
]

for name, vals in rows:
    print("  {:<22s} {:>12s} {:>12s} {:>12s} {:>12s}".format(name, *vals))

# Print daily breakdown for each strategy
for l in labels:
    r = all_results[l]
    print()
    print("=" * 120)
    print("  {} — DAILY BREAKDOWN".format(r["label"]))
    print("=" * 120)
    print("  {:<8s} {:>7s} {:>6s} {:>6s} {:>10s} {:>10s} {:>10s} {:>10s} {:>10s}".format(
        "Date", "Trades", "W", "L", "WR%", "P&L", "Intra DD", "Long P&L", "Short P&L"))
    print("  " + "-"*8 + " " + "-"*7 + " " + "-"*6 + " " + "-"*6 + " " + "-"*10 + " " + "-"*10 + " " + "-"*10 + " " + "-"*10 + " " + "-"*10)

    red_days = 0
    for date_str, d in sorted(r["daily_breakdown"].items()):
        marker = " " if d["pnl"] >= 0 else "X"
        if d["pnl"] < 0:
            red_days += 1
        print("  {:<8s} {:>7d} {:>6d} {:>6d} {:>9.1f}% ${:>9.2f}{} ${:>9.2f} ${:>9.2f} ${:>9.2f}".format(
            date_str, d["trades"], d["winners"], d["losers"], d["wr"],
            d["pnl"], marker, d["intraday_dd"], d["long_pnl"], d["short_pnl"]))

    total_days = len(r["daily_breakdown"])
    green_days = total_days - red_days
    print()
    print("  Green days: {}/{} ({:.0f}%) | Red days: {}/{} ({:.0f}%)".format(
        green_days, total_days, 100*green_days/total_days if total_days > 0 else 0,
        red_days, total_days, 100*red_days/total_days if total_days > 0 else 0))

print()
print("COMPLETE — Full data saved to results/all_strategies_daily.json")
