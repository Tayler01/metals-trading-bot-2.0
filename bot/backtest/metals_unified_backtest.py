"""
metals_unified_backtest.py — Metals Elephant Bar UNIFIED Backtest (Long + Short + Trend Score)

Dual-resolution backtest: 1-minute candles for signals/trend, 1-second bars for stops.
Uses rolling trend score to switch between LONG_ONLY, SHORT_ONLY, and BOTH modes.

No look-ahead bias:
  - Trend score calculated from completed 1-minute candles only
  - Mode updated BEFORE entry check on each new candle
  - Stop checks use 1-second bars within each minute

Trend Score Logic:
  score = abs(close - open_N_bars_ago) / (highest_high - lowest_low) * 100
  score > threshold AND trending DOWN → SHORT_ONLY
  score > threshold AND trending UP   → LONG_ONLY
  score <= threshold                  → BOTH (trade both directions)

Direction-specific trails: LONG=40t, SHORT=20t (configurable)

Usage:
  # MGC backtest (default: 30-bar lookback, 60% threshold)
  python3 metals_unified_backtest.py --parquet ../results/mgc_1s_data.parquet --instrument mgc

  # SIL backtest
  python3 metals_unified_backtest.py --parquet ../results/sil_1s_data.parquet --instrument sil

  # Custom trend parameters
  python3 metals_unified_backtest.py --parquet ../results/mgc_1s_data.parquet --instrument mgc \
    --lookback 30 --threshold 60

  # Compare threshold levels
  python3 metals_unified_backtest.py --parquet ../results/mgc_1s_data.parquet --instrument mgc --compare

  # Daily running balance
  python3 metals_unified_backtest.py --parquet ../results/mgc_1s_data.parquet --instrument mgc --balance

  # Debug mode (verbose trend/entry/exit)
  python3 metals_unified_backtest.py --parquet ../results/mgc_1s_data.parquet --instrument mgc --debug
"""

import os
import argparse
import logging
import pandas as pd
import numpy as np
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

# ─── Logging ─────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("unified_backtest")

ET = ZoneInfo("America/New_York")

# ─── Direction / Mode Constants ──────────────────────────────────────────────
LONG = "LONG"
SHORT = "SHORT"
MODE_LONG_ONLY = "LONG_ONLY"
MODE_SHORT_ONLY = "SHORT_ONLY"
MODE_BOTH = "BOTH"

# ─── Instrument Specs ────────────────────────────────────────────────────────
INSTRUMENTS = {
    "mgc": {
        "label": "Micro Gold (MGC)",
        "tick_size": 0.10,
        "point_value": 10.0,
        "pnl_per_tick": 1.00,
        "commission_rt": 2.18,  # $1.09/side verified from Webull
        "price_fmt": ".2f",
    },
    "sil": {
        "label": "Micro Silver (SIL)",
        "tick_size": 0.005,
        "point_value": 1000.0,
        "pnl_per_tick": 5.00,
        "commission_rt": 2.98,  # $1.49/side verified from Webull
        "price_fmt": ".3f",
    },
}


@dataclass
class Trade:
    entry_bar: int
    entry_time: object
    entry_price: float
    direction: str                # "LONG" or "SHORT"
    extreme_since_entry: float    # highest high (long) or lowest low (short)
    initial_stop: float
    lock_until_time: object
    signal_type: str
    entry_body_ticks: float
    mode_at_entry: str = MODE_BOTH  # mode when trade was opened
    trend_score_at_entry: float = 0.0
    bars_held_1m: int = 0
    exit_bar: Optional[int] = None
    exit_time: Optional[object] = None
    exit_price: Optional[float] = None
    pnl_dollars: Optional[float] = None

    def calc_pnl_ticks(self, tick_size: float) -> float:
        if self.exit_price is None:
            return 0.0
        if self.direction == LONG:
            return (self.exit_price - self.entry_price) / tick_size
        else:
            return (self.entry_price - self.exit_price) / tick_size

    @property
    def is_winner(self) -> bool:
        return (self.pnl_dollars or 0) > 0


@dataclass
class StrategyParams:
    # Entry
    entry_ticks: int = 5
    # Stops — direction-specific trails
    long_trail_ticks: int = 40
    short_trail_ticks: int = 20
    be_at_ticks: int = 10
    be_stop_ticks: int = 3
    lock_at_ticks: int = 15
    lock_stop_ticks: int = 15
    tight_trail_ticks: int = 10
    lock_bar_small: int = 30
    lock_bar_large: int = 45
    lock_body_threshold: int = 8
    lock_override_ticks: int = 0  # Override bar lock when profit exceeds this (0 = no override)
    # Trend score
    trend_lookback: int = 30
    trend_threshold: int = 60
    trend_exit_threshold: int = 0  # Hysteresis: switch back to BOTH when score drops below this (0 = same as trend_threshold)
    mode_cooldown_bars: int = 0  # Skip N bars after a mode change before taking signals (0 = no cooldown)
    # Time filter
    use_live_time_filter: bool = False  # True = match live bot (only block 4:31-5:59 PM), False = 6AM-10PM only
    # Other
    elephant_only: bool = False
    contracts: int = 1

    def entry_price_threshold(self, tick_size: float) -> float:
        return self.entry_ticks * tick_size

    def trail_price(self, direction: str, tick_size: float) -> float:
        ticks = self.long_trail_ticks if direction == LONG else self.short_trail_ticks
        return ticks * tick_size

    def tight_trail_price(self, tick_size: float) -> float:
        return self.tight_trail_ticks * tick_size

    def be_stop_price(self, tick_size: float) -> float:
        return self.be_stop_ticks * tick_size

    def lock_stop_price(self, tick_size: float) -> float:
        return self.lock_stop_ticks * tick_size


# ─── Data Loading ────────────────────────────────────────────────────────────

def fetch_data(parquet: str) -> pd.DataFrame:
    ts_now = datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S ET")
    log.info(f"[{ts_now}] Loading data from {parquet}...")
    df = pd.read_parquet(parquet)
    col_map = {c: c.capitalize() for c in df.columns}
    df.rename(columns=col_map, inplace=True)

    if len(df) > 2:
        delta = (df.index[1] - df.index[0]).total_seconds()
        interval = "1s" if delta <= 2 else f"{int(delta)}s"
    else:
        interval = "unknown"

    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC").tz_convert(ET)
    elif str(df.index.tz) != "America/New_York":
        df.index = df.index.tz_convert(ET)

    log.info(f"  Loaded {len(df):,} bars ({interval})")
    log.info(f"  Date range: {df.index[0]} to {df.index[-1]}")
    log.info(f"  Price range: ${df['Close'].min():.4f} - ${df['Close'].max():.4f}")

    null_count = df[["Open", "High", "Low", "Close"]].isnull().sum().sum()
    if null_count > 0:
        log.warning(f"  Found {null_count} null values — dropping")
        df.dropna(subset=["Open", "High", "Low", "Close"], inplace=True)

    return df


def resample_to_1m(df: pd.DataFrame) -> pd.DataFrame:
    cols = {c: c.lower() for c in df.columns}
    df_low = df.rename(columns=cols)
    df_1m = df_low.resample("1min").agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    }).dropna()
    df_1m = df_1m[df_1m["volume"] > 0]
    col_map = {c: c.capitalize() for c in df_1m.columns}
    df_1m.rename(columns=col_map, inplace=True)
    return df_1m


# ─── Trend Score ─────────────────────────────────────────────────────────────

def calc_trend_score(recent_opens: list, recent_highs: list, recent_lows: list,
                     recent_closes: list, current_h: float, current_l: float,
                     current_c: float, lookback: int) -> Tuple[float, str, str]:
    """
    Calculate rolling trend score from completed candles.
    Returns: (score, direction, mode)
    """
    if len(recent_closes) < lookback:
        return 0.0, "FLAT", MODE_BOTH

    lb_open = recent_opens[-lookback]
    lb_high = max(recent_highs[-lookback:] + [current_h])
    lb_low = min(recent_lows[-lookback:] + [current_l])
    lb_range = lb_high - lb_low

    if lb_range <= 0:
        return 0.0, "FLAT", MODE_BOTH

    net_move = current_c - lb_open
    score = abs(net_move) / lb_range * 100

    if net_move > 0:
        direction = "UP"
    elif net_move < 0:
        direction = "DOWN"
    else:
        direction = "FLAT"

    return score, direction, MODE_BOTH  # mode determined by caller with threshold


# ─── Dual-Resolution Backtest ────────────────────────────────────────────────

def run_backtest_dual(df_1s: pd.DataFrame, instrument: str,
                      params: StrategyParams = None) -> List[Trade]:
    """
    Unified backtest with DUAL resolution — matches live bot logic:
      - Entry signals checked on completed 1-MINUTE candles
      - Trend score updated on completed 1-MINUTE candles (no look-ahead)
      - Mode determined BEFORE entry check
      - Stop losses checked on every 1-SECOND bar
    """
    if params is None:
        params = StrategyParams()

    spec = INSTRUMENTS[instrument]
    tick_size = spec["tick_size"]
    point_value = spec["point_value"]
    commission = spec["commission_rt"]
    fmt = spec["price_fmt"]

    ts_start = datetime.now(ET)
    log.info(f"[{ts_start.strftime('%Y-%m-%d %H:%M:%S ET')}] Starting UNIFIED dual-resolution backtest...")
    log.info(f"  Instrument: {spec['label']}")
    log.info(f"  Params: entry={params.entry_ticks}t long_trail={params.long_trail_ticks}t "
             f"short_trail={params.short_trail_ticks}t BE@{params.be_at_ticks}t "
             f"lock@{params.lock_at_ticks}t")
    log.info(f"  Trend: lookback={params.trend_lookback} threshold={params.trend_threshold}%")

    df_1m = resample_to_1m(df_1s)
    log.info(f"  1-second bars: {len(df_1s):,}")
    log.info(f"  1-minute bars: {len(df_1m):,}")

    bars_1m = df_1m.reset_index()

    trades: List[Trade] = []
    open_trades: List[Trade] = []

    # Track both green and red consecutive candles simultaneously
    consec_green_count = 0
    consec_green_start_open = None
    consec_red_count = 0
    consec_red_start_open = None

    # Rolling candle buffers for trend score (completed candles only)
    recent_opens: list = []
    recent_highs: list = []
    recent_lows: list = []
    recent_closes: list = []

    # Current mode
    current_mode = MODE_BOTH
    current_trend_score = 0.0
    current_trend_direction = "FLAT"

    # Stats tracking
    mode_changes = 0
    bars_since_mode_change = 999  # Start high so no cooldown on first bar
    blocked_long = 0
    blocked_short = 0

    entry_threshold = params.entry_price_threshold(tick_size)

    for m_idx in range(len(bars_1m)):
        m_row = bars_1m.iloc[m_idx]
        m_ts = m_row.iloc[0]
        et_hour = m_ts.hour
        m_o, m_h, m_l, m_c = m_row["Open"], m_row["High"], m_row["Low"], m_row["Close"]

        is_green = m_c > m_o
        is_red = m_c < m_o
        candle_body = abs(m_o - m_c)

        # ── Get 1-second bars for stop checking ──────────────────────────
        minute_start = m_ts.floor("min")
        minute_end = minute_start + pd.Timedelta(minutes=1)
        mask = (df_1s.index >= minute_start) & (df_1s.index < minute_end)
        second_bars = df_1s.loc[mask]

        # ── Check stops on every 1-second bar ────────────────────────────
        still_open = []
        for trade in open_trades:
            trade.bars_held_1m += 1
            stopped_out = False

            for s_idx in range(len(second_bars)):
                s_row = second_bars.iloc[s_idx]
                s_ts = second_bars.index[s_idx]
                s_h, s_l = s_row["High"], s_row["Low"]

                if trade.direction == LONG:
                    if s_h > trade.extreme_since_entry:
                        trade.extreme_since_entry = s_h
                    unrealized_ticks = (trade.extreme_since_entry - trade.entry_price) / tick_size
                    trail = params.trail_price(LONG, tick_size)
                else:
                    if s_l < trade.extreme_since_entry:
                        trade.extreme_since_entry = s_l
                    unrealized_ticks = (trade.entry_price - trade.extreme_since_entry) / tick_size
                    trail = params.trail_price(SHORT, tick_size)

                # 4-layer stop logic
                # Lock override: break lock early if profit exceeds threshold
                lock_active = s_ts < trade.lock_until_time
                if lock_active and params.lock_override_ticks > 0:
                    if unrealized_ticks >= params.lock_override_ticks:
                        lock_active = False  # Override — let trailing/profit logic take over

                if lock_active:
                    stop_price = trade.initial_stop
                else:
                    if trade.direction == LONG:
                        if unrealized_ticks >= params.lock_at_ticks:
                            stop_price = trade.extreme_since_entry - params.tight_trail_price(tick_size)
                        else:
                            stop_price = trade.extreme_since_entry - trail

                        if unrealized_ticks >= params.be_at_ticks:
                            be_stop = trade.entry_price + params.be_stop_price(tick_size)
                            stop_price = max(stop_price, be_stop)

                        # Layer 2: profit lock floor (capped at extreme to prevent phantom prices)
                        if unrealized_ticks >= params.lock_at_ticks:
                            lock_stop = min(trade.entry_price + params.lock_stop_price(tick_size), trade.extreme_since_entry)
                            stop_price = max(stop_price, lock_stop)

                        # Safety clamp: stop can NEVER exceed the highest price actually traded
                        stop_price = min(stop_price, trade.extreme_since_entry)
                    else:
                        if unrealized_ticks >= params.lock_at_ticks:
                            stop_price = trade.extreme_since_entry + params.tight_trail_price(tick_size)
                        else:
                            stop_price = trade.extreme_since_entry + trail

                        if unrealized_ticks >= params.be_at_ticks:
                            be_stop = trade.entry_price - params.be_stop_price(tick_size)
                            stop_price = min(stop_price, be_stop)

                        # Layer 2: profit lock floor (capped at extreme to prevent phantom prices)
                        if unrealized_ticks >= params.lock_at_ticks:
                            lock_stop = max(trade.entry_price - params.lock_stop_price(tick_size), trade.extreme_since_entry)
                            stop_price = min(stop_price, lock_stop)

                        # Safety clamp: stop can NEVER be below the lowest price actually traded
                        stop_price = max(stop_price, trade.extreme_since_entry)

                # Check stop hit
                stop_hit = False
                if trade.direction == LONG and s_l <= stop_price:
                    stop_hit = True
                elif trade.direction == SHORT and s_h >= stop_price:
                    stop_hit = True

                if stop_hit:
                    trade.exit_bar = m_idx
                    trade.exit_time = s_ts
                    trade.exit_price = stop_price
                    if trade.direction == LONG:
                        trade.pnl_dollars = ((stop_price - trade.entry_price) * point_value - commission) * params.contracts
                    else:
                        trade.pnl_dollars = ((trade.entry_price - stop_price) * point_value - commission) * params.contracts
                    trades.append(trade)
                    log.debug(f"  EXIT [{s_ts}] #{len(trades)} {trade.direction} "
                              f"stop={stop_price:{fmt}} pnl=${trade.pnl_dollars:+.2f} "
                              f"bars_1m={trade.bars_held_1m} extreme={trade.extreme_since_entry:{fmt}}")
                    stopped_out = True
                    break

            if not stopped_out:
                still_open.append(trade)

        open_trades = still_open

        # ── Track consecutive candles (always, both directions) ──────────
        if is_green:
            if consec_green_count == 0:
                consec_green_start_open = m_o
            consec_green_count += 1
            consec_red_count = 0
            consec_red_start_open = None
        elif is_red:
            if consec_red_count == 0:
                consec_red_start_open = m_o
            consec_red_count += 1
            consec_green_count = 0
            consec_green_start_open = None
        else:
            consec_green_count = 0
            consec_green_start_open = None
            consec_red_count = 0
            consec_red_start_open = None

        # ── Store completed candle + update trend score (NO LOOK-AHEAD) ──
        recent_opens.append(m_o)
        recent_highs.append(m_h)
        recent_lows.append(m_l)
        recent_closes.append(m_c)
        if len(recent_closes) > 100:
            recent_opens = recent_opens[-100:]
            recent_highs = recent_highs[-100:]
            recent_lows = recent_lows[-100:]
            recent_closes = recent_closes[-100:]

        # Calculate trend score
        old_mode = current_mode
        if params.trend_lookback > 0 and len(recent_closes) >= params.trend_lookback:
            score, direction, _ = calc_trend_score(
                recent_opens, recent_highs, recent_lows, recent_closes,
                m_h, m_l, m_c, params.trend_lookback,
            )
            current_trend_score = score
            current_trend_direction = direction

            # Hysteresis: use exit_threshold to switch BACK to BOTH (reduces whipsaw)
            exit_thresh = params.trend_exit_threshold if params.trend_exit_threshold > 0 else params.trend_threshold

            if score > params.trend_threshold and direction == "DOWN":
                current_mode = MODE_SHORT_ONLY
            elif score > params.trend_threshold and direction == "UP":
                current_mode = MODE_LONG_ONLY
            elif current_mode != MODE_BOTH and score < exit_thresh:
                # Hysteresis: only return to BOTH when score drops below exit threshold
                current_mode = MODE_BOTH
            elif current_mode == MODE_BOTH:
                pass  # Stay in BOTH
            # else: stay in current directional mode (score between exit and entry thresholds)

            if current_mode != old_mode:
                mode_changes += 1
                bars_since_mode_change = 0  # Reset cooldown counter
                log.debug(f"  MODE [{m_ts}] {old_mode} -> {current_mode} "
                          f"(score={score:.1f}% {direction})")

        # ── Mode change cooldown ────────────────────────────────────────
        if params.mode_cooldown_bars > 0:
            bars_since_mode_change += 1
            if bars_since_mode_change <= params.mode_cooldown_bars:
                continue  # Skip entries during cooldown

        # ── Time filter for entries ──────────────────────────────────────
        if params.use_live_time_filter:
            # Match live bot: block only 4:31 PM - 5:59 PM ET (maintenance break)
            et_min = m_ts.minute
            in_break = (et_hour == 16 and et_min > 30) or (et_hour == 17)
            if in_break:
                continue
        else:
            # Original backtest filter: 6 AM - 10 PM ET only
            if not (6 <= et_hour < 22):
                continue

        # ── Already at max positions ─────────────────────────────────────
        if len(open_trades) >= 1:  # MAX_POSITIONS = 1
            continue

        # ── Check LONG signals ───────────────────────────────────────────
        long_allowed = current_mode in (MODE_LONG_ONLY, MODE_BOTH)
        long_signal = False
        long_type = ""

        if long_allowed:
            elephant_long = is_green and candle_body >= entry_threshold
            consec_long = False
            if not params.elephant_only and consec_green_count >= 2 and consec_green_start_open is not None:
                cumulative_move = m_c - consec_green_start_open
                if cumulative_move >= entry_threshold:
                    consec_long = True

            if elephant_long:
                long_signal = True
                long_type = "ELEPHANT"
            elif consec_long:
                long_signal = True
                long_type = f"CONSEC_{consec_green_count}"

        # Log blocked long signals
        if not long_allowed and is_green and candle_body >= entry_threshold:
            blocked_long += 1
            log.debug(f"  BLOCKED [{m_ts}] LONG ELEPHANT {candle_body/tick_size:.0f}t "
                      f"by {current_mode}")

        # ── Check SHORT signals ──────────────────────────────────────────
        short_allowed = current_mode in (MODE_SHORT_ONLY, MODE_BOTH)
        short_signal = False
        short_type = ""

        if short_allowed:
            elephant_short = is_red and candle_body >= entry_threshold
            consec_short = False
            if not params.elephant_only and consec_red_count >= 2 and consec_red_start_open is not None:
                cumulative_move = consec_red_start_open - m_c
                if cumulative_move >= entry_threshold:
                    consec_short = True

            if elephant_short:
                short_signal = True
                short_type = "ELEPHANT"
            elif consec_short:
                short_signal = True
                short_type = f"CONSEC_{consec_red_count}"

        # Log blocked short signals
        if not short_allowed and is_red and candle_body >= entry_threshold:
            blocked_short += 1
            log.debug(f"  BLOCKED [{m_ts}] SHORT ELEPHANT {candle_body/tick_size:.0f}t "
                      f"by {current_mode}")

        # ── Execute signal (long priority if both fire) ──────────────────
        if long_signal:
            body_ticks = candle_body / tick_size
            lock_minutes = params.lock_bar_large if body_ticks >= params.lock_body_threshold else params.lock_bar_small
            lock_until = m_ts + pd.Timedelta(minutes=lock_minutes)
            trail = params.trail_price(LONG, tick_size)

            trade = Trade(
                entry_bar=m_idx,
                entry_time=m_ts,
                entry_price=m_c,
                direction=LONG,
                extreme_since_entry=m_h,
                initial_stop=m_c - trail,
                lock_until_time=lock_until,
                signal_type=long_type,
                entry_body_ticks=body_ticks,
                mode_at_entry=current_mode,
                trend_score_at_entry=current_trend_score,
            )
            open_trades.append(trade)
            log.debug(f"  ENTRY [{m_ts}] LONG {long_type} price={m_c:{fmt}} "
                      f"body={body_ticks:.0f}t stop={trade.initial_stop:{fmt}} "
                      f"mode={current_mode} trend={current_trend_score:.0f}%")
            consec_green_count = 0
            consec_green_start_open = None

        elif short_signal:
            body_ticks = candle_body / tick_size
            lock_minutes = params.lock_bar_large if body_ticks >= params.lock_body_threshold else params.lock_bar_small
            lock_until = m_ts + pd.Timedelta(minutes=lock_minutes)
            trail = params.trail_price(SHORT, tick_size)

            trade = Trade(
                entry_bar=m_idx,
                entry_time=m_ts,
                entry_price=m_c,
                direction=SHORT,
                extreme_since_entry=m_l,
                initial_stop=m_c + trail,
                lock_until_time=lock_until,
                signal_type=short_type,
                entry_body_ticks=body_ticks,
                mode_at_entry=current_mode,
                trend_score_at_entry=current_trend_score,
            )
            open_trades.append(trade)
            log.debug(f"  ENTRY [{m_ts}] SHORT {short_type} price={m_c:{fmt}} "
                      f"body={body_ticks:.0f}t stop={trade.initial_stop:{fmt}} "
                      f"mode={current_mode} trend={current_trend_score:.0f}%")
            consec_red_count = 0
            consec_red_start_open = None

    # Close remaining at end of data
    for trade in open_trades:
        last_ts = df_1s.index[-1]
        last_close = df_1s.iloc[-1]["Close"]
        trade.exit_bar = len(bars_1m) - 1
        trade.exit_time = last_ts
        trade.exit_price = last_close
        if trade.direction == LONG:
            trade.pnl_dollars = ((last_close - trade.entry_price) * point_value - commission) * params.contracts
        else:
            trade.pnl_dollars = ((trade.entry_price - last_close) * point_value - commission) * params.contracts
        trades.append(trade)

    trades.sort(key=lambda t: t.entry_time)

    ts_end = datetime.now(ET)
    elapsed = (ts_end - ts_start).total_seconds()
    log.info(f"[{ts_end.strftime('%Y-%m-%d %H:%M:%S ET')}] Backtest complete: "
             f"{len(trades)} trades in {elapsed:.1f}s")
    log.info(f"  Mode changes: {mode_changes} | Blocked: {blocked_long} long, {blocked_short} short")

    return trades


# ─── Stats ───────────────────────────────────────────────────────────────────

def calc_stats(trades: List[Trade], tick_size: float = 0.10) -> dict:
    if not trades:
        return {"trades": 0}

    pnls = [t.pnl_dollars for t in trades]
    winners = [p for p in pnls if p > 0]
    losers = [p for p in pnls if p <= 0]

    total_pnl = sum(pnls)
    win_rate = len(winners) / len(pnls) * 100
    gross_win = sum(winners) if winners else 0
    gross_loss = abs(sum(losers)) if losers else 0.001
    pf = gross_win / gross_loss
    avg_win = np.mean(winners) if winners else 0
    avg_loss = np.mean([abs(x) for x in losers]) if losers else 0

    equity = np.cumsum(pnls)
    peak = np.maximum.accumulate(equity)
    dd = equity - peak
    max_dd = abs(dd.min())

    # Direction breakdown
    long_trades = [t for t in trades if t.direction == LONG]
    short_trades = [t for t in trades if t.direction == SHORT]
    long_pnl = sum(t.pnl_dollars for t in long_trades)
    short_pnl = sum(t.pnl_dollars for t in short_trades)
    long_winners = sum(1 for t in long_trades if t.is_winner)
    short_winners = sum(1 for t in short_trades if t.is_winner)

    return {
        "trades": len(trades),
        "winners": len(winners),
        "losers": len(losers),
        "win_rate": win_rate,
        "total_pnl": total_pnl,
        "gross_profit": gross_win,
        "gross_loss": gross_loss,
        "profit_factor": pf,
        "max_drawdown": max_dd,
        "avg_winner": avg_win,
        "avg_loser": avg_loss,
        "long_trades": len(long_trades),
        "long_pnl": long_pnl,
        "long_winners": long_winners,
        "long_wr": 100 * long_winners / len(long_trades) if long_trades else 0,
        "short_trades": len(short_trades),
        "short_pnl": short_pnl,
        "short_winners": short_winners,
        "short_wr": 100 * short_winners / len(short_trades) if short_trades else 0,
    }


# ─── Output ──────────────────────────────────────────────────────────────────

def print_results(trades: List[Trade], params: StrategyParams, instrument: str):
    ts_now = datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S ET")
    spec = INSTRUMENTS[instrument]
    tick_size = spec["tick_size"]

    if not trades:
        print(f"\n  [{ts_now}] No trades generated.")
        return

    stats = calc_stats(trades, tick_size)

    print(f"\n  [{ts_now}]")
    print("=" * 90)
    print(f"  {spec['label'].upper()} ELEPHANT BAR UNIFIED — BACKTEST RESULTS")
    print("=" * 90)
    print(f"  Data range:       {trades[0].entry_time} to {trades[-1].exit_time}")
    print(f"  Entry threshold:  {params.entry_ticks} ticks (${params.entry_ticks * tick_size:.4f})")
    print(f"  Long trail:       {params.long_trail_ticks} ticks (${params.long_trail_ticks * tick_size:.4f})")
    print(f"  Short trail:      {params.short_trail_ticks} ticks (${params.short_trail_ticks * tick_size:.4f})")
    print(f"  Breakeven at:     +{params.be_at_ticks}t, floor entry+/-{params.be_stop_ticks}t")
    print(f"  Profit lock at:   +{params.lock_at_ticks}t, floor entry+/-{params.lock_stop_ticks}t, trail {params.tight_trail_ticks}t")
    print(f"  Bar lock:         {params.lock_bar_small}/{params.lock_bar_large} min (body </>={params.lock_body_threshold}t)")
    print(f"  Trend:            {params.trend_lookback}-bar lookback, >{params.trend_threshold}% threshold")
    print(f"  Contracts:        {params.contracts}")
    print("-" * 90)
    print(f"  Total trades:     {stats['trades']}")
    print(f"  Winners:          {stats['winners']}  ({stats['win_rate']:.1f}%)")
    print(f"  Losers:           {stats['losers']}  ({100-stats['win_rate']:.1f}%)")
    print(f"  Total P&L:        ${stats['total_pnl']:,.2f}")
    print(f"  Profit factor:    {stats['profit_factor']:.2f}")
    print(f"  Max drawdown:     ${stats['max_drawdown']:,.2f}")
    if stats['winners'] > 0:
        print(f"  Avg winner:       ${stats['avg_winner']:,.2f}")
    if stats['losers'] > 0:
        print(f"  Avg loser:        ${stats['avg_loser']:,.2f}")
    print(f"  Commission:       ${stats['trades'] * spec['commission_rt']:,.2f}")
    print("-" * 90)
    print(f"  LONG:   {stats['long_trades']:>5} trades | {stats['long_wr']:>5.1f}% WR | ${stats['long_pnl']:>+10,.2f}")
    print(f"  SHORT:  {stats['short_trades']:>5} trades | {stats['short_wr']:>5.1f}% WR | ${stats['short_pnl']:>+10,.2f}")

    sig_types = {}
    for t in trades:
        key = f"{t.direction}_{t.signal_type}"
        sig_types[key] = sig_types.get(key, 0) + 1
    print(f"\n  Signal types:")
    for st, cnt in sorted(sig_types.items()):
        print(f"    {st}: {cnt}")

    # Mode breakdown
    mode_counts = {}
    for t in trades:
        mode_counts[t.mode_at_entry] = mode_counts.get(t.mode_at_entry, 0) + 1
    print(f"\n  Mode at entry:")
    for mode, cnt in sorted(mode_counts.items()):
        mode_pnl = sum(t.pnl_dollars for t in trades if t.mode_at_entry == mode)
        print(f"    {mode}: {cnt} trades, ${mode_pnl:+,.2f}")

    fmt = spec["price_fmt"]
    print("\n" + "-" * 130)
    print(f"  {'#':>4}  {'Dir':<5} {'Entry Time':<22} {'Exit Time':<22} {'Entry':>10} {'Exit':>10} "
          f"{'Ticks':>7} {'P&L':>10} {'Signal':<15} {'Mode':<11} {'Bars':>4}")
    print("-" * 130)
    for i, t in enumerate(trades, 1):
        entry_str = t.entry_time.strftime("%m/%d %H:%M:%S") if hasattr(t.entry_time, 'strftime') else str(t.entry_time)[:19]
        exit_str = t.exit_time.strftime("%m/%d %H:%M:%S") if hasattr(t.exit_time, 'strftime') else str(t.exit_time)[:19]
        ticks = t.calc_pnl_ticks(tick_size)
        print(f"  {i:>4}  {t.direction:<5} {entry_str:<22} {exit_str:<22} {t.entry_price:>10{fmt}} "
              f"{t.exit_price:>10{fmt}} {ticks:>+7.0f} ${t.pnl_dollars:>+9.2f} "
              f"{t.signal_type:<15} {t.mode_at_entry:<11} {t.bars_held_1m:>4}")
    print("-" * 130)
    print(f"  {'':>4}  {'':>5} {'TOTAL':<22} {'':>22} {'':>10} {'':>10} {'':>7} ${stats['total_pnl']:>+9.2f}")
    print("=" * 90)


def print_running_balance(trades: List[Trade], label: str, instrument: str, account: float = 5000):
    if not trades:
        return

    spec = INSTRUMENTS[instrument]
    ts_now = datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S ET")
    print(f"\n  [{ts_now}] RUNNING BALANCE: {label} (starting ${account:,.0f})")
    print(f"  {'Date':<12} {'Tr':>3} {'L/S':>5} {'W/L':>5} {'Day P&L':>10} {'Balance':>10} "
          f"{'Peak':>10} {'DD':>9} {'DD%':>6}")
    print("  " + "-" * 80)

    equity = account
    peak = account
    max_dd = 0
    max_dd_date = None
    green_days = 0
    red_days = 0
    pnls_by_day = {}

    for t in trades:
        d = str(t.entry_time.date()) if hasattr(t.entry_time, 'date') else str(t.entry_time)[:10]
        pnls_by_day.setdefault(d, []).append(t)

    for day in sorted(pnls_by_day.keys()):
        day_trades = pnls_by_day[day]
        day_total = sum(t.pnl_dollars for t in day_trades)
        day_w = sum(1 for t in day_trades if t.is_winner)
        day_l = len(day_trades) - day_w
        day_long = sum(1 for t in day_trades if t.direction == LONG)
        day_short = len(day_trades) - day_long
        equity += day_total
        if equity > peak:
            peak = equity
        dd = peak - equity
        dd_pct = dd / peak * 100 if peak > 0 else 0
        if dd > max_dd:
            max_dd = dd
            max_dd_date = day
        if day_total >= 0:
            green_days += 1
        else:
            red_days += 1
        marker = " << MAX DD" if day == max_dd_date and dd > 0 else ""
        print(f"  {day:<12} {len(day_trades):>3} {day_long:>2}/{day_short:<2} {day_w:>2}/{day_l:<2} "
              f"${day_total:>+9,.2f} ${equity:>9,.2f} "
              f"${peak:>9,.2f} ${dd:>8,.2f} {dd_pct:>5.1f}%{marker}")

    total_days = green_days + red_days
    print(f"\n  Final: ${equity:,.2f} | Peak: ${peak:,.2f} | Max DD: ${max_dd:,.2f}")
    print(f"  Days: {green_days} green / {red_days} red ({100*green_days/total_days:.0f}% green)")


def run_comparison(df_1s: pd.DataFrame, instrument: str, thresholds: List[int]):
    """Compare different trend score thresholds."""
    ts_now = datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S ET")
    spec = INSTRUMENTS[instrument]
    tick_size = spec["tick_size"]

    print(f"\n  [{ts_now}] Comparing trend thresholds for {spec['label']}: {thresholds}")
    print(f"\n  Also comparing: LONG_ONLY, SHORT_ONLY, and NO_FILTER baselines\n")

    results = []

    # Baseline: long-only (no trend, no shorts)
    p_long = StrategyParams(trend_lookback=0, long_trail_ticks=40, short_trail_ticks=20)
    # Hack: run with lookback=0 means MODE_BOTH always, so we need a separate approach
    # Instead, use a very high threshold so it never triggers
    p_long_only = StrategyParams(trend_lookback=30, trend_threshold=999)
    trades_both = run_backtest_dual(df_1s, instrument, p_long_only)
    # Filter to only long trades for comparison
    long_only_trades = [t for t in trades_both if t.direction == LONG]
    s = calc_stats(long_only_trades, tick_size)
    s["label"] = "LONG ONLY (no filter)"
    results.append(s)
    print(f"  {'LONG ONLY (no filter)':<30}: {s['trades']:>5} trades | {s['win_rate']:>5.1f}% WR | "
          f"PF {s['profit_factor']:>5.2f} | P&L ${s['total_pnl']:>+10,.2f} | DD ${s['max_drawdown']:>8,.2f}")

    # Baseline: short-only
    short_only_trades = [t for t in trades_both if t.direction == SHORT]
    s = calc_stats(short_only_trades, tick_size)
    s["label"] = "SHORT ONLY (no filter)"
    results.append(s)
    print(f"  {'SHORT ONLY (no filter)':<30}: {s['trades']:>5} trades | {s['win_rate']:>5.1f}% WR | "
          f"PF {s['profit_factor']:>5.2f} | P&L ${s['total_pnl']:>+10,.2f} | DD ${s['max_drawdown']:>8,.2f}")

    # Baseline: both (no filter)
    s = calc_stats(trades_both, tick_size)
    s["label"] = "BOTH (no filter)"
    results.append(s)
    print(f"  {'BOTH (no filter)':<30}: {s['trades']:>5} trades | {s['win_rate']:>5.1f}% WR | "
          f"PF {s['profit_factor']:>5.2f} | P&L ${s['total_pnl']:>+10,.2f} | DD ${s['max_drawdown']:>8,.2f}")

    print()

    # Trend score thresholds
    for thresh in thresholds:
        p = StrategyParams(trend_lookback=30, trend_threshold=thresh)
        trades = run_backtest_dual(df_1s, instrument, p)
        s = calc_stats(trades, tick_size)
        s["label"] = f"Unified threshold={thresh}%"
        results.append(s)
        print(f"  {'Unified thresh=' + str(thresh) + '%':<30}: {s['trades']:>5} trades | {s['win_rate']:>5.1f}% WR | "
              f"PF {s['profit_factor']:>5.2f} | P&L ${s['total_pnl']:>+10,.2f} | DD ${s['max_drawdown']:>8,.2f} | "
              f"L:{s['long_trades']} S:{s['short_trades']}")

    # Find best by P&L
    valid = [r for r in results if r["trades"] > 0]
    if valid:
        best = max(valid, key=lambda r: r["total_pnl"])
        print(f"\n  BEST BY P&L: {best['label']} — ${best['total_pnl']:+,.2f}")


def export_html(trades: List[Trade], params: StrategyParams, instrument: str,
                filepath: str = None):
    """Export trades to interactive HTML report."""
    if not trades:
        return

    spec = INSTRUMENTS[instrument]
    tick_size = spec["tick_size"]
    fmt = spec["price_fmt"]
    stats = calc_stats(trades, tick_size)

    equity_curve = []
    equity = 0
    for t in trades:
        equity += t.pnl_dollars
        equity_curve.append(equity)

    rows = ""
    for i, t in enumerate(trades, 1):
        pnl_class = "winner" if t.is_winner else "loser"
        dir_class = "long" if t.direction == LONG else "short"
        entry_str = t.entry_time.strftime('%m/%d %H:%M:%S') if hasattr(t.entry_time, 'strftime') else str(t.entry_time)[:19]
        exit_str = t.exit_time.strftime('%m/%d %H:%M:%S') if hasattr(t.exit_time, 'strftime') else str(t.exit_time)[:19]
        ticks = t.calc_pnl_ticks(tick_size)
        rows += f"""<tr class="{pnl_class}">
            <td>{i}</td>
            <td class="{dir_class}">{t.direction}</td>
            <td>{entry_str}</td>
            <td>{exit_str}</td>
            <td>${t.entry_price:{fmt}}</td>
            <td>${t.exit_price:{fmt}}</td>
            <td>{ticks:+.0f}</td>
            <td>${t.pnl_dollars:+.2f}</td>
            <td>${equity_curve[i-1]:+.2f}</td>
            <td>{t.signal_type}</td>
            <td>{t.mode_at_entry}</td>
            <td>{t.bars_held_1m}</td>
        </tr>\n"""

    total_pnl = stats["total_pnl"]
    ts_now = datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S ET")

    if filepath is None:
        filepath = f"{instrument}_unified_trades.html"

    html = f"""<!DOCTYPE html>
<html>
<head>
<title>{spec['label']} Unified Backtest</title>
<style>
    * {{ margin: 0; padding: 0; box-sizing: border-box; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, monospace; background: #0d1117; color: #c9d1d9; padding: 20px; }}
    h1 {{ color: #f0f6fc; margin-bottom: 8px; font-size: 22px; }}
    .params {{ color: #8b949e; font-size: 12px; margin-bottom: 16px; }}
    .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; margin: 16px 0 24px; }}
    .stat {{ background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 14px; }}
    .stat .label {{ color: #8b949e; font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; }}
    .stat .value {{ font-size: 18px; font-weight: 700; margin-top: 4px; }}
    .stat .value.green {{ color: #3fb950; }}
    .stat .value.red {{ color: #f85149; }}
    .stat .value.neutral {{ color: #f0f6fc; }}
    .stat .value.blue {{ color: #58a6ff; }}
    table {{ width: 100%; border-collapse: collapse; background: #161b22; border-radius: 8px; overflow: hidden; }}
    th {{ background: #21262d; color: #8b949e; font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; padding: 10px 12px; text-align: left; position: sticky; top: 0; }}
    td {{ padding: 8px 12px; border-top: 1px solid #21262d; font-size: 13px; font-family: 'SF Mono', 'Fira Code', monospace; }}
    tr.winner td:nth-child(8), tr.winner td:nth-child(9) {{ color: #3fb950; }}
    tr.loser td:nth-child(8), tr.loser td:nth-child(9) {{ color: #f85149; }}
    td.long {{ color: #3fb950; font-weight: 700; }}
    td.short {{ color: #f85149; font-weight: 700; }}
    tr:hover {{ background: #1c2128; }}
    .totals {{ background: #21262d; font-weight: 700; margin-top: 16px; padding: 12px; border-radius: 8px; text-align: right; font-size: 15px; }}
    canvas {{ width: 100%; height: 200px; margin: 16px 0; background: #161b22; border: 1px solid #30363d; border-radius: 8px; }}
</style>
</head>
<body>
<h1>{spec['label']} Elephant Bar Unified — Backtest Results</h1>
<p class="params">Generated: {ts_now} | Entry: {params.entry_ticks}t | Long trail: {params.long_trail_ticks}t | Short trail: {params.short_trail_ticks}t | Trend: {params.trend_lookback}-bar &gt;{params.trend_threshold}% | {stats['trades']} trades</p>

<div class="stats">
    <div class="stat"><div class="label">Total P&L</div><div class="value {'green' if total_pnl >= 0 else 'red'}">${total_pnl:+,.2f}</div></div>
    <div class="stat"><div class="label">Win Rate</div><div class="value neutral">{stats['win_rate']:.1f}%</div></div>
    <div class="stat"><div class="label">Profit Factor</div><div class="value {'green' if stats['profit_factor'] >= 1 else 'red'}">{stats['profit_factor']:.2f}</div></div>
    <div class="stat"><div class="label">Total Trades</div><div class="value neutral">{stats['trades']}</div></div>
    <div class="stat"><div class="label">Long</div><div class="value green">{stats['long_trades']} (${stats['long_pnl']:+,.0f})</div></div>
    <div class="stat"><div class="label">Short</div><div class="value red">{stats['short_trades']} (${stats['short_pnl']:+,.0f})</div></div>
    <div class="stat"><div class="label">Max Drawdown</div><div class="value red">${stats['max_drawdown']:,.2f}</div></div>
    <div class="stat"><div class="label">Avg Winner</div><div class="value green">${stats['avg_winner']:,.2f}</div></div>
    <div class="stat"><div class="label">Avg Loser</div><div class="value red">${stats['avg_loser']:,.2f}</div></div>
</div>

<canvas id="equityChart"></canvas>

<table>
<thead>
    <tr><th>#</th><th>Dir</th><th>Entry Time</th><th>Exit Time</th><th>Entry</th><th>Exit</th><th>Ticks</th><th>P&L</th><th>Equity</th><th>Signal</th><th>Mode</th><th>Bars</th></tr>
</thead>
<tbody>
{rows}
</tbody>
</table>

<div class="totals">
    Total P&L: <span style="color: {'#3fb950' if total_pnl >= 0 else '#f85149'}">${total_pnl:+,.2f}</span>
</div>

<script>
const data = {[f'{e:.2f}' for e in equity_curve]};
const canvas = document.getElementById('equityChart');
const ctx = canvas.getContext('2d');
canvas.width = canvas.offsetWidth * 2;
canvas.height = 400;
const w = canvas.width, h = canvas.height;
const pad = 40;
const mn = Math.min(...data), mx = Math.max(...data);
const range = mx - mn || 1;

ctx.fillStyle = '#161b22';
ctx.fillRect(0, 0, w, h);

ctx.strokeStyle = '#21262d';
ctx.lineWidth = 1;
for (let i = 0; i <= 4; i++) {{
    const y = pad + (h - 2*pad) * i / 4;
    ctx.beginPath(); ctx.moveTo(pad, y); ctx.lineTo(w-pad, y); ctx.stroke();
    ctx.fillStyle = '#8b949e'; ctx.font = '18px monospace';
    const val = mx - range * i / 4;
    ctx.fillText('$' + val.toFixed(0), 2, y + 5);
}}

const zeroY = pad + (mx / range) * (h - 2*pad);
ctx.strokeStyle = '#30363d'; ctx.lineWidth = 2;
ctx.beginPath(); ctx.moveTo(pad, zeroY); ctx.lineTo(w-pad, zeroY); ctx.stroke();

ctx.beginPath();
ctx.strokeStyle = data[data.length-1] >= 0 ? '#3fb950' : '#f85149';
ctx.lineWidth = 2.5;
for (let i = 0; i < data.length; i++) {{
    const x = pad + (w - 2*pad) * i / (data.length - 1);
    const y = pad + (mx - data[i]) / range * (h - 2*pad);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
}}
ctx.stroke();
</script>
</body>
</html>"""

    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), filepath)
    with open(out, "w") as f:
        f.write(html)
    log.info(f"  HTML report saved to: {out}")
    return out


# ─── CLI ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Metals Elephant Bar UNIFIED Backtest")
    parser.add_argument("--parquet", type=str, required=True, help="Path to 1s parquet data")
    parser.add_argument("--instrument", type=str, required=True, choices=["mgc", "sil"],
                        help="Instrument: mgc or sil")
    parser.add_argument("--lookback", type=int, default=30, help="Trend lookback bars (default: 30)")
    parser.add_argument("--threshold", type=int, default=60, help="Trend threshold %% (default: 60)")
    parser.add_argument("--long-trail", type=int, default=40, help="Long trailing stop ticks (default: 40)")
    parser.add_argument("--short-trail", type=int, default=20, help="Short trailing stop ticks (default: 20)")
    parser.add_argument("--entry", type=int, default=5, help="Entry threshold ticks (default: 5)")
    parser.add_argument("--contracts", type=int, default=1, help="Contracts per trade")
    parser.add_argument("--elephant-only", action="store_true", help="Only single elephant bars")
    parser.add_argument("--live-time", action="store_true", help="Use live bot time filter (full session, block 4:31-5:59 PM only)")
    parser.add_argument("--lock-override", type=int, default=0, help="Override bar lock when profit exceeds N ticks (0=no override)")
    parser.add_argument("--cooldown", type=int, default=0, help="Skip N bars after mode change before taking signals (0=no cooldown)")
    parser.add_argument("--compare", action="store_true", help="Compare trend thresholds")
    parser.add_argument("--thresholds", type=str, default="40,50,60,70,80",
                        help="Comma-separated thresholds for --compare")
    parser.add_argument("--balance", action="store_true", help="Show daily running balance")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    parser.add_argument("--no-html", action="store_true", help="Skip HTML export")
    args = parser.parse_args()

    if args.debug:
        log.setLevel(logging.DEBUG)

    ts_now = datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S ET")
    log.info(f"[{ts_now}] Metals Unified Backtest starting...")

    df = fetch_data(args.parquet)

    # Verify 1-second resolution
    if len(df) > 2:
        delta = (df.index[1] - df.index[0]).total_seconds()
        if delta > 2:
            log.warning(f"  Data is {delta:.0f}s resolution — expected 1s for accurate stops")
    log.info(f"  Using 1-SECOND resolution: stops checked every second, entries on 1-min close")

    params = StrategyParams(
        entry_ticks=args.entry,
        long_trail_ticks=args.long_trail,
        short_trail_ticks=args.short_trail,
        trend_lookback=args.lookback,
        trend_threshold=args.threshold,
        contracts=args.contracts,
        elephant_only=args.elephant_only,
        use_live_time_filter=args.live_time,
        lock_override_ticks=args.lock_override,
        mode_cooldown_bars=args.cooldown,
    )

    if args.compare:
        thresholds = [int(x) for x in args.thresholds.split(",")]
        run_comparison(df, args.instrument, thresholds)
    else:
        trades = run_backtest_dual(df, args.instrument, params)
        print_results(trades, params, args.instrument)

        if not args.no_html:
            export_html(trades, params, args.instrument)

        if args.balance:
            spec = INSTRUMENTS[args.instrument]
            print_running_balance(trades, f"{spec['label']} Unified", args.instrument)


if __name__ == "__main__":
    main()
