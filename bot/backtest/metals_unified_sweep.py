"""
metals_unified_sweep.py — Comprehensive parameter sweep for the Unified bot

Tests 5 improvements independently, then combines the winners:
  1. Fine-tune threshold (30-55% in 5% steps)
  2. Short trail width (20/25/30/35/40t)
  3. Lookback period (15/20/30/45/60 bars)
  4. Hysteresis (exit threshold below entry threshold)
  5. Live time filter (full session vs 6AM-10PM)

Phase 1: Independent sweeps — test each dimension while holding others at baseline
Phase 2: Combo sweep — combine top 2 values from each dimension

CRASH RECOVERY: Saves results to JSON after every single run.
If interrupted, re-run with same args and it resumes from where it left off.

Usage:
  python3 metals_unified_sweep.py --parquet ../results/mgc_1s_data.parquet --instrument mgc
  python3 metals_unified_sweep.py --parquet ../results/sil_1s_data.parquet --instrument sil
"""

import os
import sys
import json
import argparse
import logging
import pandas as pd
import numpy as np
from datetime import datetime
from zoneinfo import ZoneInfo
from itertools import product

# Import from backtest module
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from metals_unified_backtest import (
    StrategyParams, fetch_data, run_backtest_dual, calc_stats,
    INSTRUMENTS, LONG, SHORT, ET
)

logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("unified_sweep")
log.setLevel(logging.INFO)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


# ─── Checkpoint Save/Load ────────────────────────────────────────────────────

def checkpoint_path(instrument):
    return os.path.join(BASE_DIR, f"{instrument}_sweep_checkpoint.json")


def results_path(instrument):
    return os.path.join(BASE_DIR, f"{instrument}_sweep_results.json")


def save_checkpoint(instrument, completed_labels, all_results, section_bests):
    """Save progress after every run. Survives crashes."""
    # Convert StrategyParams to dict for JSON serialization
    serializable_results = []
    for r in all_results:
        r_copy = {k: v for k, v in r.items() if k != "params"}
        if "params" in r:
            p = r["params"]
            r_copy["params_dict"] = {
                "trend_lookback": p.trend_lookback,
                "trend_threshold": p.trend_threshold,
                "trend_exit_threshold": p.trend_exit_threshold,
                "short_trail_ticks": p.short_trail_ticks,
                "long_trail_ticks": p.long_trail_ticks,
                "use_live_time_filter": p.use_live_time_filter,
                "entry_ticks": p.entry_ticks,
            }
        serializable_results.append(r_copy)

    # Convert section_bests similarly
    ser_bests = {}
    for section, results_list in section_bests.items():
        ser_bests[section] = []
        for r in results_list:
            r_copy = {k: v for k, v in r.items() if k != "params"}
            if "params" in r:
                p = r["params"]
                r_copy["params_dict"] = {
                    "trend_lookback": p.trend_lookback,
                    "trend_threshold": p.trend_threshold,
                    "trend_exit_threshold": p.trend_exit_threshold,
                    "short_trail_ticks": p.short_trail_ticks,
                    "long_trail_ticks": p.long_trail_ticks,
                    "use_live_time_filter": p.use_live_time_filter,
                    "entry_ticks": p.entry_ticks,
                }
            ser_bests[section].append(r_copy)

    data = {
        "completed_labels": list(completed_labels),
        "all_results": serializable_results,
        "section_bests": ser_bests,
        "last_save": datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S ET"),
    }
    path = checkpoint_path(instrument)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
    log.info(f"  [CHECKPOINT] Saved {len(completed_labels)} completed runs to {path}")


def load_checkpoint(instrument):
    """Load previous progress if it exists."""
    path = checkpoint_path(instrument)
    if not os.path.exists(path):
        return set(), [], {}

    with open(path) as f:
        data = json.load(f)

    completed = set(data.get("completed_labels", []))

    # Reconstruct results with StrategyParams objects
    all_results = []
    for r in data.get("all_results", []):
        if "params_dict" in r:
            pd_dict = r.pop("params_dict")
            r["params"] = StrategyParams(**pd_dict)
        all_results.append(r)

    section_bests = {}
    for section, results_list in data.get("section_bests", {}).items():
        section_bests[section] = []
        for r in results_list:
            if "params_dict" in r:
                pd_dict = r.pop("params_dict")
                r["params"] = StrategyParams(**pd_dict)
            section_bests[section].append(r)

    log.info(f"  [CHECKPOINT] Resumed {len(completed)} completed runs from {path}")
    log.info(f"  [CHECKPOINT] Last save: {data.get('last_save', 'unknown')}")
    return completed, all_results, section_bests


def save_final_results(instrument, all_results, baseline_pnl):
    """Save final formatted results to a text file."""
    path = results_path(instrument)
    spec = INSTRUMENTS[instrument]
    valid = [r for r in all_results if r.get("trades", 0) > 0]

    with open(path, "w") as f:
        f.write(f"{'='*120}\n")
        f.write(f"  FINAL RANKINGS — {spec['label'].upper()}\n")
        f.write(f"  {datetime.now(ET).strftime('%Y-%m-%d %H:%M:%S ET')}\n")
        f.write(f"{'='*120}\n\n")

        by_pnl = sorted(valid, key=lambda r: r["total_pnl"], reverse=True)[:15]
        f.write(f"  TOP 15 BY P&L:\n")
        for i, s in enumerate(by_pnl, 1):
            delta = s["total_pnl"] - baseline_pnl
            f.write(f"  {i:>2}. {s['label']:<45} P&L ${s['total_pnl']:>+11,.2f} "
                    f"({delta:>+8,.0f} vs baseline) | PF {s['profit_factor']:.2f} | "
                    f"DD ${s['max_drawdown']:>9,.2f} | {s['trades']} tr\n")

        by_pf = sorted([r for r in valid if r["trades"] >= 100],
                       key=lambda r: r["profit_factor"], reverse=True)[:10]
        f.write(f"\n  TOP 10 BY PROFIT FACTOR (min 100 trades):\n")
        for i, s in enumerate(by_pf, 1):
            f.write(f"  {i:>2}. {s['label']:<45} PF {s['profit_factor']:>5.2f} | "
                    f"P&L ${s['total_pnl']:>+11,.2f} | DD ${s['max_drawdown']:>9,.2f} | {s['trades']} tr\n")

        by_dd = sorted(valid, key=lambda r: r["max_drawdown"])[:5]
        f.write(f"\n  TOP 5 LOWEST DRAWDOWN:\n")
        for i, s in enumerate(by_dd, 1):
            f.write(f"  {i:>2}. {s['label']:<45} DD ${s['max_drawdown']:>9,.2f} | "
                    f"P&L ${s['total_pnl']:>+11,.2f} | PF {s['profit_factor']:.2f}\n")

        best = by_pnl[0]
        p = best["params"]
        f.write(f"\n{'='*120}\n")
        f.write(f"  RECOMMENDED CONFIG:\n")
        f.write(f"    threshold={p.trend_threshold}%, exit_threshold={p.trend_exit_threshold}%, "
                f"lookback={p.trend_lookback}, short_trail={p.short_trail_ticks}t, "
                f"time_filter={'live' if p.use_live_time_filter else '6AM-10PM'}\n")
        f.write(f"    P&L: ${best['total_pnl']:+,.2f} | PF: {best['profit_factor']:.2f} | "
                f"DD: ${best['max_drawdown']:,.2f} | {best['trades']} trades\n")
        f.write(f"    vs baseline: {best['total_pnl'] - baseline_pnl:+,.2f} improvement\n")
        f.write(f"{'='*120}\n")

    log.info(f"  Final results saved to {path}")


# ─── Run with checkpoint ─────────────────────────────────────────────────────

def run_single(df_1s, instrument, params, label, completed, all_results):
    """Run one backtest, skip if already completed. Save checkpoint after each run."""
    if label in completed:
        log.info(f"  [SKIP] {label} (already completed)")
        # Return existing result
        for r in all_results:
            if r.get("label") == label:
                return r
        return None

    ts = datetime.now(ET).strftime("%H:%M:%S")
    log.info(f"  [{ts}] Running: {label}...")
    trades = run_backtest_dual(df_1s, instrument, params)
    tick_size = INSTRUMENTS[instrument]["tick_size"]
    stats = calc_stats(trades, tick_size)
    stats["label"] = label
    stats["params"] = params
    all_results.append(stats)
    completed.add(label)
    return stats


def print_row(s):
    """Print one result row."""
    if not s or s.get("trades", 0) == 0:
        return
    print(f"  {s['label']:<45}: {s['trades']:>5} tr | {s['win_rate']:>5.1f}% WR | "
          f"PF {s['profit_factor']:>5.2f} | P&L ${s['total_pnl']:>+11,.2f} | "
          f"DD ${s['max_drawdown']:>9,.2f} | "
          f"L:{s['long_trades']} S:{s['short_trades']}")


def main():
    parser = argparse.ArgumentParser(description="Unified Bot Parameter Sweep")
    parser.add_argument("--parquet", type=str, required=True)
    parser.add_argument("--instrument", type=str, required=True, choices=["mgc", "sil"])
    args = parser.parse_args()

    spec = INSTRUMENTS[args.instrument]
    ts_start = datetime.now(ET)

    print(f"\n{'='*120}")
    print(f"  {spec['label'].upper()} — COMPREHENSIVE PARAMETER SWEEP")
    print(f"  {ts_start.strftime('%Y-%m-%d %H:%M:%S ET')}")
    print(f"  Checkpoint file: {checkpoint_path(args.instrument)}")
    print(f"{'='*120}")

    # Load checkpoint (resume from crash)
    completed, all_results, section_bests = load_checkpoint(args.instrument)

    df_1s = fetch_data(args.parquet)

    # ═══════════════════════════════════════════════════════════════════
    # BASELINE
    # ═══════════════════════════════════════════════════════════════════
    print(f"\n  --- BASELINE ---")
    baseline_params = StrategyParams(trend_lookback=30, trend_threshold=999)
    s = run_single(df_1s, args.instrument, baseline_params, "BASELINE (no filter)", completed, all_results)
    print_row(s)
    save_checkpoint(args.instrument, completed, all_results, section_bests)
    baseline_pnl = s["total_pnl"] if s else 0

    # ═══════════════════════════════════════════════════════════════════
    # 1. THRESHOLD SWEEP
    # ═══════════════════════════════════════════════════════════════════
    print(f"\n  --- 1. THRESHOLD SWEEP (lookback=30, trail L:40/S:20) ---")
    thresh_results = []
    for thresh in [30, 35, 40, 45, 50, 55]:
        label = f"threshold={thresh}%"
        p = StrategyParams(trend_lookback=30, trend_threshold=thresh)
        s = run_single(df_1s, args.instrument, p, label, completed, all_results)
        print_row(s)
        if s:
            thresh_results.append(s)
        save_checkpoint(args.instrument, completed, all_results, section_bests)

    if thresh_results:
        best_thresh = sorted(thresh_results, key=lambda r: r["total_pnl"], reverse=True)
        section_bests["threshold"] = best_thresh[:2]
        print(f"  >> BEST: {best_thresh[0]['label']} — ${best_thresh[0]['total_pnl']:+,.2f}")
        save_checkpoint(args.instrument, completed, all_results, section_bests)

    # ═══════════════════════════════════════════════════════════════════
    # 2. SHORT TRAIL SWEEP
    # ═══════════════════════════════════════════════════════════════════
    best_t = section_bests.get("threshold", [{}])[0].get("params", StrategyParams()).trend_threshold
    if best_t == 999 or best_t == 0:
        best_t = 40  # fallback

    print(f"\n  --- 2. SHORT TRAIL SWEEP (threshold={best_t}%) ---")
    trail_results = []
    for trail in [20, 25, 30, 35, 40]:
        label = f"short_trail={trail}t (T={best_t}%)"
        p = StrategyParams(trend_lookback=30, trend_threshold=best_t, short_trail_ticks=trail)
        s = run_single(df_1s, args.instrument, p, label, completed, all_results)
        print_row(s)
        if s:
            trail_results.append(s)
        save_checkpoint(args.instrument, completed, all_results, section_bests)

    if trail_results:
        best_trail = sorted(trail_results, key=lambda r: r["total_pnl"], reverse=True)
        section_bests["short_trail"] = best_trail[:2]
        print(f"  >> BEST: {best_trail[0]['label']} — ${best_trail[0]['total_pnl']:+,.2f}")
        save_checkpoint(args.instrument, completed, all_results, section_bests)

    # ═══════════════════════════════════════════════════════════════════
    # 3. LOOKBACK SWEEP
    # ═══════════════════════════════════════════════════════════════════
    best_st = section_bests.get("short_trail", [{}])[0].get("params", StrategyParams()).short_trail_ticks
    if best_st == 0:
        best_st = 20

    print(f"\n  --- 3. LOOKBACK SWEEP (threshold={best_t}%, short_trail={best_st}t) ---")
    lookback_results = []
    for lb in [15, 20, 30, 45, 60]:
        label = f"lookback={lb}bars (T={best_t}% S={best_st}t)"
        p = StrategyParams(trend_lookback=lb, trend_threshold=best_t, short_trail_ticks=best_st)
        s = run_single(df_1s, args.instrument, p, label, completed, all_results)
        print_row(s)
        if s:
            lookback_results.append(s)
        save_checkpoint(args.instrument, completed, all_results, section_bests)

    if lookback_results:
        best_lb = sorted(lookback_results, key=lambda r: r["total_pnl"], reverse=True)
        section_bests["lookback"] = best_lb[:2]
        print(f"  >> BEST: {best_lb[0]['label']} — ${best_lb[0]['total_pnl']:+,.2f}")
        save_checkpoint(args.instrument, completed, all_results, section_bests)

    # ═══════════════════════════════════════════════════════════════════
    # 4. HYSTERESIS SWEEP
    # ═══════════════════════════════════════════════════════════════════
    best_l = section_bests.get("lookback", [{}])[0].get("params", StrategyParams()).trend_lookback
    if best_l == 0:
        best_l = 30

    print(f"\n  --- 4. HYSTERESIS SWEEP (T={best_t}%, LB={best_l}, S={best_st}t) ---")
    hyst_results = []
    for exit_t in [0, 20, 25, 30, 35, 40]:
        if exit_t >= best_t and exit_t != 0:
            continue
        label = f"hysteresis exit={exit_t}% (T={best_t}% LB={best_l} S={best_st}t)" if exit_t > 0 else f"no hysteresis (T={best_t}% LB={best_l} S={best_st}t)"
        p = StrategyParams(
            trend_lookback=best_l, trend_threshold=best_t,
            short_trail_ticks=best_st, trend_exit_threshold=exit_t,
        )
        s = run_single(df_1s, args.instrument, p, label, completed, all_results)
        print_row(s)
        if s:
            hyst_results.append(s)
        save_checkpoint(args.instrument, completed, all_results, section_bests)

    if hyst_results:
        best_hyst = sorted(hyst_results, key=lambda r: r["total_pnl"], reverse=True)
        section_bests["hysteresis"] = best_hyst[:2]
        print(f"  >> BEST: {best_hyst[0]['label']} — ${best_hyst[0]['total_pnl']:+,.2f}")
        save_checkpoint(args.instrument, completed, all_results, section_bests)

    # ═══════════════════════════════════════════════════════════════════
    # 5. TIME FILTER
    # ═══════════════════════════════════════════════════════════════════
    best_h = section_bests.get("hysteresis", [{}])[0].get("params", StrategyParams()).trend_exit_threshold

    print(f"\n  --- 5. TIME FILTER (T={best_t}%, LB={best_l}, S={best_st}t, H={best_h}%) ---")
    time_results = []
    for use_live, tf_label in [(False, "6AM-10PM"), (True, "Full session")]:
        label = f"{tf_label} (T={best_t}% LB={best_l} S={best_st}t H={best_h}%)"
        p = StrategyParams(
            trend_lookback=best_l, trend_threshold=best_t,
            short_trail_ticks=best_st, trend_exit_threshold=best_h,
            use_live_time_filter=use_live,
        )
        s = run_single(df_1s, args.instrument, p, label, completed, all_results)
        print_row(s)
        if s:
            time_results.append(s)
        save_checkpoint(args.instrument, completed, all_results, section_bests)

    if time_results:
        best_time = sorted(time_results, key=lambda r: r["total_pnl"], reverse=True)
        section_bests["time_filter"] = [best_time[0]]
        print(f"  >> BEST: {best_time[0]['label']} — ${best_time[0]['total_pnl']:+,.2f}")
        save_checkpoint(args.instrument, completed, all_results, section_bests)

    # ═══════════════════════════════════════════════════════════════════
    # PHASE 2: COMBO SWEEP
    # ═══════════════════════════════════════════════════════════════════
    best_use_live = section_bests.get("time_filter", [{}])[0].get("params", StrategyParams()).use_live_time_filter

    top_thresholds = list(set(r["params"].trend_threshold for r in section_bests.get("threshold", []) if "params" in r))
    top_trails = list(set(r["params"].short_trail_ticks for r in section_bests.get("short_trail", []) if "params" in r))
    top_lookbacks = list(set(r["params"].trend_lookback for r in section_bests.get("lookback", []) if "params" in r))
    top_hysteresis = list(set(r["params"].trend_exit_threshold for r in section_bests.get("hysteresis", []) if "params" in r))

    # Ensure we have values
    if not top_thresholds:
        top_thresholds = [40]
    if not top_trails:
        top_trails = [20]
    if not top_lookbacks:
        top_lookbacks = [30]
    if not top_hysteresis:
        top_hysteresis = [0]

    combos = list(product(top_thresholds, top_trails, top_lookbacks, top_hysteresis))
    print(f"\n  --- PHASE 2: COMBO SWEEP ({len(combos)} combos, time={best_use_live}) ---")

    combo_results = []
    for thresh, trail, lb, hyst in combos:
        label = f"COMBO T={thresh}% S={trail}t LB={lb} H={hyst}% TF={best_use_live}"
        p = StrategyParams(
            trend_lookback=lb, trend_threshold=thresh,
            short_trail_ticks=trail, trend_exit_threshold=hyst,
            use_live_time_filter=best_use_live,
        )
        s = run_single(df_1s, args.instrument, p, label, completed, all_results)
        print_row(s)
        if s:
            combo_results.append(s)
        save_checkpoint(args.instrument, completed, all_results, section_bests)

    # ═══════════════════════════════════════════════════════════════════
    # FINAL RANKINGS
    # ═══════════════════════════════════════════════════════════════════
    valid = [r for r in all_results if r.get("trades", 0) > 0]
    ts_end = datetime.now(ET)
    elapsed = (ts_end - ts_start).total_seconds()

    print(f"\n{'='*120}")
    print(f"  FINAL RANKINGS — {spec['label'].upper()} (ran {len(all_results)} configs in {elapsed/60:.1f} min)")
    print(f"  {ts_end.strftime('%Y-%m-%d %H:%M:%S ET')}")
    print(f"{'='*120}")

    by_pnl = sorted(valid, key=lambda r: r["total_pnl"], reverse=True)[:15]
    print(f"\n  TOP 15 BY P&L:")
    for i, s in enumerate(by_pnl, 1):
        delta = s["total_pnl"] - baseline_pnl
        print(f"  {i:>2}. {s['label']:<55} P&L ${s['total_pnl']:>+11,.2f} "
              f"({delta:>+8,.0f} vs baseline) | PF {s['profit_factor']:.2f} | "
              f"DD ${s['max_drawdown']:>9,.2f} | {s['trades']} tr")

    by_pf = sorted([r for r in valid if r["trades"] >= 100],
                   key=lambda r: r["profit_factor"], reverse=True)[:10]
    print(f"\n  TOP 10 BY PROFIT FACTOR (min 100 trades):")
    for i, s in enumerate(by_pf, 1):
        print(f"  {i:>2}. {s['label']:<55} PF {s['profit_factor']:>5.2f} | "
              f"P&L ${s['total_pnl']:>+11,.2f} | DD ${s['max_drawdown']:>9,.2f} | {s['trades']} tr")

    by_dd = sorted(valid, key=lambda r: r["max_drawdown"])[:5]
    print(f"\n  TOP 5 LOWEST DRAWDOWN:")
    for i, s in enumerate(by_dd, 1):
        print(f"  {i:>2}. {s['label']:<55} DD ${s['max_drawdown']:>9,.2f} | "
              f"P&L ${s['total_pnl']:>+11,.2f} | PF {s['profit_factor']:.2f}")

    best = by_pnl[0]
    p = best["params"]
    print(f"\n{'='*120}")
    print(f"  RECOMMENDED CONFIG:")
    print(f"    threshold={p.trend_threshold}%, exit_threshold={p.trend_exit_threshold}%, "
          f"lookback={p.trend_lookback}, short_trail={p.short_trail_ticks}t, "
          f"time_filter={'live' if p.use_live_time_filter else '6AM-10PM'}")
    print(f"    P&L: ${best['total_pnl']:+,.2f} | PF: {best['profit_factor']:.2f} | "
          f"DD: ${best['max_drawdown']:,.2f} | {best['trades']} trades")
    print(f"    vs baseline: {best['total_pnl'] - baseline_pnl:+,.2f} improvement")
    print(f"{'='*120}")

    # Save final results to file
    save_final_results(args.instrument, all_results, baseline_pnl)
    print(f"\n  Results saved to: {results_path(args.instrument)}")
    print(f"  Checkpoint: {checkpoint_path(args.instrument)}")


if __name__ == "__main__":
    main()
