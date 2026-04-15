"""
metals_sil_tradovate.py — SIL Elephant Bar PRODUCTION Bot (Tradovate DMA execution)

Dual-instrument paper trader streaming real-time 1-second data from Databento.
Merges long and short strategies into a single bot that uses a rolling trend score
to determine trade direction per instrument.

Execution: Tradovate DMA (bracket orders with exchange-side stops).
Market data: Databento GLBX.MDP3 (1-second OHLCV).

Trend Score Logic (evaluated on each completed 1-minute candle):
  - score = abs(close - open_N_bars_ago) / (highest_high - lowest_low) * 100
  - score > threshold AND trending DOWN → SHORT_ONLY mode
  - score > threshold AND trending UP   → LONG_ONLY mode
  - score <= threshold (choppy/volatile) → BOTH mode (long + short signals)

Direction-specific parameters:
  LONG:  trail=40t, stop below entry, extreme=highest high, P&L=(exit-entry)
  SHORT: trail=20t, stop above entry, extreme=lowest low,   P&L=(entry-exit)

Architecture:
  - Single Databento GLBX.MDP3 live stream → MGC + SIL
  - 1-second ticks build 1-minute candles per instrument
  - Trend score + mode updated on completed 1-minute candles (no look-ahead bias)
  - Entry signals checked on completed 1-minute candles, filtered by current mode
  - Stop losses checked every 1-second tick (4-layer logic, direction-aware)
  - Tradovate bracket orders: market entry + exchange-side stop loss
  - Tradovate WebSocket for real-time fill notifications
  - Discord webhook for alerts (entries, exits, mode changes, status, daily summary)
  - State persistence per instrument (JSON crash recovery)
  - Scheduler thread for periodic status + daily summary
  - File + console logging with DEBUG-level trend/mode tracking

Usage:
  python3 metals_sil_tradovate.py                # Run live (Databento data + Tradovate execution)
  python3 metals_sil_tradovate.py --test-discord  # Test webhook
  python3 metals_sil_tradovate.py --test-summary  # Test daily summary
  python3 metals_sil_tradovate.py --status        # Show current state
  python3 metals_sil_tradovate.py --mgc-only      # Only trade MGC
  python3 metals_sil_tradovate.py --sil-only      # Only trade SIL
  python3 metals_sil_tradovate.py --paper-only    # Force paper mode (no Tradovate orders)
"""

import os
import sys
import time
import json
import logging
import argparse
import requests
import traceback
import threading
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, field, asdict
from typing import Optional, List, Dict
from pathlib import Path
from zoneinfo import ZoneInfo
from logging.handlers import TimedRotatingFileHandler

# Tradovate trading module
try:
    from tradovate_trader import TradovateTrader
    TRADOVATE_AVAILABLE = True
except ImportError:
    TRADOVATE_AVAILABLE = False

ET = ZoneInfo("America/New_York")

# ─── Load .env ────────────────────────────────────────────────────────────────
_env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_env_path):
    with open(_env_path) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _key, _val = _line.split("=", 1)
                os.environ.setdefault(_key.strip(), _val.strip())

DISCORD_WEBHOOK_URL = os.getenv("SIL_PROD_DISCORD_WEBHOOK_URL", "")
MGC_DISCORD_WEBHOOK_URL = ""  # SIL only — no MGC
SIL_DISCORD_WEBHOOK_URL = os.getenv("SIL_PROD_DISCORD_WEBHOOK_URL", "")
DATABENTO_API_KEY = os.getenv("DATABENTO_API_KEY", "")

# ─── Logging ──────────────────────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)

log = logging.getLogger("metals_sil_tradovate")
log.setLevel(logging.DEBUG)

# Console handler (INFO level)
_console = logging.StreamHandler()
_console.setLevel(logging.INFO)
_console.setFormatter(logging.Formatter(
    "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
))
log.addHandler(_console)

# File handler (DEBUG level, rotates daily, keeps 7 days)
_file_handler = TimedRotatingFileHandler(
    os.path.join(LOG_DIR, "sil_tradovate.log"),
    when="midnight", backupCount=7, encoding="utf-8",
)
_file_handler.setLevel(logging.DEBUG)
_file_handler.setFormatter(logging.Formatter(
    "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
))
log.addHandler(_file_handler)

logging.getLogger("databento").setLevel(logging.WARNING)
logging.getLogger("databento_dbn").setLevel(logging.WARNING)
logging.getLogger("tradovate").setLevel(logging.WARNING)


# ─── Trade Direction / Mode ──────────────────────────────────────────────────
LONG = "LONG"
SHORT = "SHORT"
MODE_LONG_ONLY = "LONG_ONLY"
MODE_SHORT_ONLY = "SHORT_ONLY"
MODE_BOTH = "BOTH"


# ─── Instrument Configurations ────────────────────────────────────────────────
@dataclass(frozen=True)
class InstrumentConfig:
    name: str               # "MGC" or "SIL"
    label: str              # Display name
    emoji: str              # Discord emoji
    color: int              # Discord embed color
    databento_symbol: str   # Databento front-month symbol
    tick_size: float
    point_value: float
    pnl_per_tick: float
    commission_rt: float
    price_fmt: str          # Format string for prices
    # Strategy parameters — shared between long and short
    entry_ticks: int
    be_at_ticks: int
    be_stop_ticks: int
    lock_at_ticks: int
    lock_stop_ticks: int
    tight_trail_ticks: int
    lock_bar_small: int     # Lock duration (minutes) for small body
    lock_bar_large: int     # Lock duration (minutes) for large body
    lock_override_ticks: int  # Override bar lock when profit exceeds this (0 = no override)
    lock_body_threshold: int  # Body threshold for extended lock
    max_positions: int
    # Direction-specific trail widths
    long_trail_ticks: int
    short_trail_ticks: int
    # Rolling trend score config
    trend_lookback: int     # N bars to look back (0 = disabled)
    trend_threshold: int    # Score above which direction is enforced

    @property
    def entry_threshold(self):
        return self.entry_ticks * self.tick_size

    def trail_price(self, direction: str) -> float:
        ticks = self.long_trail_ticks if direction == LONG else self.short_trail_ticks
        return ticks * self.tick_size

    @property
    def tight_trail_price(self):
        return self.tight_trail_ticks * self.tick_size

    @property
    def be_stop_price(self):
        return self.be_stop_ticks * self.tick_size

    @property
    def lock_stop_price(self):
        return self.lock_stop_ticks * self.tick_size


# Optimized via 3-month sweep (Jan-Mar 2026, 1-second dual resolution)
# MGC: T=55%, S=35t, LB=15 → $87,246 P&L, PF 1.45, DD $2,693 (vs $52,306 baseline)
MGC_CONFIG = InstrumentConfig(
    name="MGC", label="Micro Gold", emoji="\U0001f947", color=0xFFD700,
    databento_symbol="MGCM6",   # Jun 2026 front month — update on roll
    tick_size=0.10, point_value=10.0, pnl_per_tick=1.00, commission_rt=2.18,  # $1.09/side — update for Tradovate
    price_fmt=".2f",
    entry_ticks=5, be_at_ticks=10, be_stop_ticks=3,
    lock_at_ticks=15, lock_stop_ticks=15, tight_trail_ticks=10,
    lock_bar_small=30, lock_bar_large=45, lock_override_ticks=0, lock_body_threshold=8,
    max_positions=1,
    long_trail_ticks=40, short_trail_ticks=35,   # was 20 → 35 (sweep winner)
    trend_lookback=15, trend_threshold=55,        # was 30/60 → 15/55 (sweep winner)
)

# SIL: T=30%, S=40t, LB=15 → $503,623 P&L, PF 1.68, DD $7,570 (vs $268,566 baseline)
SIL_CONFIG = InstrumentConfig(
    name="SIL", label="Micro Silver", emoji="\U0001f948", color=0xC0C0C0,
    databento_symbol="SILK6",   # May 2026 front month — update on roll
    tick_size=0.005, point_value=1000.0, pnl_per_tick=5.00, commission_rt=2.98,  # $1.49/side — update for Tradovate
    price_fmt=".3f",
    entry_ticks=5, be_at_ticks=10, be_stop_ticks=3,
    lock_at_ticks=15, lock_stop_ticks=15, tight_trail_ticks=10,
    lock_bar_small=30, lock_bar_large=45, lock_override_ticks=0, lock_body_threshold=8,
    max_positions=1,
    long_trail_ticks=40, short_trail_ticks=40,   # was 20 → 40 (sweep winner)
    trend_lookback=15, trend_threshold=30,        # was 30/60 → 15/30 (sweep winner)
)


# ─── Discord ──────────────────────────────────────────────────────────────────
def discord_send(title: str, message: str, color: int = 0x2196F3, instrument: str = None):
    """Send Discord alert. Routes to instrument-specific webhook if configured.
    Falls back to METALS_DISCORD_WEBHOOK_URL for general alerts."""
    # Pick the right webhook
    webhook = DISCORD_WEBHOOK_URL  # default
    if instrument == "MGC" and MGC_DISCORD_WEBHOOK_URL:
        webhook = MGC_DISCORD_WEBHOOK_URL
    elif instrument == "SIL" and SIL_DISCORD_WEBHOOK_URL:
        webhook = SIL_DISCORD_WEBHOOK_URL

    if not webhook:
        log.warning("No Discord webhook configured — skipping alert")
        return
    try:
        payload = {
            "embeds": [{
                "title": title,
                "description": message,
                "color": color,
                "footer": {"text": f"SIL Tradovate Bot \u2022 {datetime.now(ET).strftime('%I:%M:%S %p ET')}"},
            }]
        }
        resp = requests.post(webhook, json=payload, timeout=10)
        if resp.status_code >= 400:
            log.warning(f"Discord HTTP {resp.status_code}: {resp.text[:200]}")
    except Exception as e:
        log.warning(f"Discord send failed: {e}")


# ─── Paper Trade ──────────────────────────────────────────────────────────────
@dataclass
class PaperTrade:
    id: int
    instrument: str           # "MGC" or "SIL"
    direction: str            # "LONG" or "SHORT"
    entry_time: str
    entry_price: float
    extreme_since_entry: float  # highest high (long) or lowest low (short)
    signal_type: str
    bars_held: int = 0        # 1-second ticks held
    exit_time: Optional[str] = None
    exit_price: Optional[float] = None
    pnl_ticks: Optional[float] = None
    pnl_dollars: Optional[float] = None
    status: str = "OPEN"
    lock_until_ts: Optional[float] = None  # Unix timestamp when lock expires
    initial_stop: float = 0.0
    entry_body_ticks: float = 0
    # Shadow limit tracking — records what a limit order would have done
    market_fill_price: Optional[float] = None     # actual market order fill price
    market_slippage_ticks: Optional[float] = None  # slippage vs signal price (ticks)
    shadow_limit_would_fill: Optional[bool] = None # would a limit at signal price have filled?
    shadow_limit_fill_time_ms: Optional[int] = None # how quickly would it have filled (ms)


@dataclass
class DayStats:
    date: str = ""
    signals_fired: int = 0
    trades_opened: int = 0
    trades_closed: int = 0
    winners: int = 0
    losers: int = 0
    pnl: float = 0.0
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    long_trades: int = 0
    long_pnl: float = 0.0
    short_trades: int = 0
    short_pnl: float = 0.0


# ─── Per-Instrument Tracker ──────────────────────────────────────────────────
class InstrumentTracker:
    def __init__(self, config: InstrumentConfig):
        self.cfg = config
        self.state_file = os.path.join(BASE_DIR, f"{config.name.lower()}_tradovate_state.json")

        # Signal detection — track both directions simultaneously
        self.consec_green_count = 0
        self.consec_green_start_open: Optional[float] = None
        self.consec_red_count = 0
        self.consec_red_start_open: Optional[float] = None

        # 1-minute candle builder
        self.candle = None  # {o, h, l, c, v, minute}
        self._pre_compute = None  # Pre-computed order details (elephant detected mid-candle)

        # Rolling trend score tracking (completed candles only — no look-ahead)
        self.recent_opens: List[float] = []
        self.recent_highs: List[float] = []
        self.recent_lows: List[float] = []
        self.recent_closes: List[float] = []

        # Current trading mode (based on trend score)
        self.current_mode = MODE_BOTH
        self.current_trend_score = 0.0
        self.current_trend_direction = "FLAT"

        # Paper trades
        self.open_trades: List[PaperTrade] = []
        self.closed_trades: List[PaperTrade] = []
        self.next_trade_id = 1

        # Stats
        self.today = DayStats(date=datetime.now(ET).strftime("%Y-%m-%d"))
        self.all_time_pnl = 0.0
        self.all_time_trades = 0
        self.all_time_winners = 0

        self._load_state()

    # ─── State Persistence ────────────────────────────────────────────

    def _save_state(self):
        state = {
            "all_time_pnl": self.all_time_pnl,
            "all_time_trades": self.all_time_trades,
            "all_time_winners": self.all_time_winners,
            "next_trade_id": self.next_trade_id,
            "today": asdict(self.today),
            "open_trades": [asdict(t) for t in self.open_trades],
            "closed_today": [asdict(t) for t in self.closed_trades[-50:]],
            "current_mode": self.current_mode,
            "current_trend_score": self.current_trend_score,
            "current_trend_direction": self.current_trend_direction,
        }
        try:
            with open(self.state_file, "w") as f:
                json.dump(state, f, indent=2)
            log.debug(f"[{self.cfg.name}] State saved: {len(self.open_trades)} open, "
                      f"mode={self.current_mode}")
        except Exception as e:
            log.warning(f"[{self.cfg.name}] Failed to save state: {e}")

    def _load_state(self):
        try:
            with open(self.state_file) as f:
                state = json.load(f)
            self.all_time_pnl = state.get("all_time_pnl", 0.0)
            self.all_time_trades = state.get("all_time_trades", 0)
            self.all_time_winners = state.get("all_time_winners", 0)
            self.next_trade_id = state.get("next_trade_id", 1)
            self.current_mode = state.get("current_mode", MODE_BOTH)
            self.current_trend_score = state.get("current_trend_score", 0.0)
            self.current_trend_direction = state.get("current_trend_direction", "FLAT")
            for td in state.get("open_trades", []):
                self.open_trades.append(PaperTrade(**td))
            saved_today = state.get("today", {})
            if saved_today.get("date") == self.today.date:
                self.today = DayStats(**saved_today)
                log.info(f"[{self.cfg.name}] Resumed today: {self.today.trades_closed} closed, "
                         f"${self.today.pnl:+.2f}, mode={self.current_mode}")
            log.info(f"[{self.cfg.name}] Loaded state: {self.all_time_trades} trades, "
                     f"${self.all_time_pnl:+,.2f}, {len(self.open_trades)} open, "
                     f"mode={self.current_mode}")
        except FileNotFoundError:
            log.info(f"[{self.cfg.name}] No prior state — starting fresh")
        except Exception as e:
            log.warning(f"[{self.cfg.name}] Failed to load state: {e}")

    # ─── Day Management ───────────────────────────────────────────────

    def check_new_day(self):
        today_str = datetime.now(ET).strftime("%Y-%m-%d")
        if today_str != self.today.date:
            log.info(f"[{self.cfg.name}] New day: {today_str}")
            self.today = DayStats(date=today_str)
            self.closed_trades.clear()
            self._save_state()

    # ─── Trend Score Calculation ─────────────────────────────────────

    def update_trend_score(self, current_h: float, current_l: float, current_c: float):
        """
        Calculate rolling trend score from completed 1-minute candles.
        Called AFTER storing the just-completed candle in recent_* buffers.
        No look-ahead: uses only completed bars + current bar's H/L for range.
        """
        cfg = self.cfg
        if cfg.trend_lookback <= 0:
            return  # Trend filter disabled

        lb = cfg.trend_lookback
        if len(self.recent_closes) < lb:
            log.debug(f"[{cfg.name}] TREND: warming up ({len(self.recent_closes)}/{lb} bars)")
            return

        lookback_open = self.recent_opens[-lb]
        lookback_high = max(self.recent_highs[-lb:] + [current_h])
        lookback_low = min(self.recent_lows[-lb:] + [current_l])
        lookback_range = lookback_high - lookback_low

        if lookback_range <= 0:
            return

        net_move = current_c - lookback_open
        score = abs(net_move) / lookback_range * 100

        if net_move > 0:
            direction = "UP"
        elif net_move < 0:
            direction = "DOWN"
        else:
            direction = "FLAT"

        # Determine mode
        old_mode = self.current_mode
        if score > cfg.trend_threshold and direction == "DOWN":
            new_mode = MODE_SHORT_ONLY
        elif score > cfg.trend_threshold and direction == "UP":
            new_mode = MODE_LONG_ONLY
        else:
            new_mode = MODE_BOTH

        self.current_trend_score = round(score, 1)
        self.current_trend_direction = direction
        self.current_mode = new_mode

        log.debug(f"[{cfg.name}] TREND: score={score:.1f}% dir={direction} mode={new_mode}")

        if new_mode != old_mode:
            log.info(f"[{cfg.name}] MODE CHANGE: {old_mode} -> {new_mode} "
                     f"(score={score:.1f}% {direction})")

    # ─── Trade Management ─────────────────────────────────────────────

    def open_trade(self, direction: str, entry_price: float, extreme: float,
                   signal_type: str, ts_str: str, body_ticks: float,
                   lock_until_ts: float):
        cfg = self.cfg
        trail = cfg.trail_price(direction)
        if direction == LONG:
            initial_stop = entry_price - trail
        else:
            initial_stop = entry_price + trail

        trade = PaperTrade(
            id=self.next_trade_id,
            instrument=cfg.name,
            direction=direction,
            entry_time=ts_str,
            entry_price=entry_price,
            extreme_since_entry=extreme,
            signal_type=signal_type,
            initial_stop=initial_stop,
            entry_body_ticks=body_ticks,
            lock_until_ts=lock_until_ts,
        )
        self.open_trades.append(trade)
        self.next_trade_id += 1
        self.today.trades_opened += 1
        self.today.signals_fired += 1
        self._save_state()
        return trade

    def close_trade(self, trade: PaperTrade, exit_price: float, ts_str: str):
        cfg = self.cfg
        trade.exit_time = ts_str
        trade.exit_price = exit_price

        if trade.direction == LONG:
            trade.pnl_ticks = (exit_price - trade.entry_price) / cfg.tick_size
        else:
            trade.pnl_ticks = (trade.entry_price - exit_price) / cfg.tick_size

        trade.pnl_dollars = trade.pnl_ticks * cfg.tick_size * cfg.point_value - cfg.commission_rt
        trade.status = "CLOSED"

        self.closed_trades.append(trade)
        self.today.trades_closed += 1
        self.today.pnl += trade.pnl_dollars
        if trade.pnl_dollars > 0:
            self.today.winners += 1
            self.today.gross_profit += trade.pnl_dollars
        else:
            self.today.losers += 1
            self.today.gross_loss += abs(trade.pnl_dollars)

        # Track long/short breakdown
        if trade.direction == LONG:
            self.today.long_trades += 1
            self.today.long_pnl += trade.pnl_dollars
        else:
            self.today.short_trades += 1
            self.today.short_pnl += trade.pnl_dollars

        self.all_time_trades += 1
        self.all_time_pnl += trade.pnl_dollars
        if trade.pnl_dollars > 0:
            self.all_time_winners += 1
        self._save_state()
        return trade

    # ─── EOD Forced Close ───────────────────────────────────────────────

    def force_close_all(self, close_price: float, ts_str: str, reason: str = "EOD_CLOSE"):
        """Force close all open trades (end of day). Returns list of closed trades."""
        closed = []
        for trade in self.open_trades:
            trade.exit_time = ts_str
            trade.exit_price = close_price

            if trade.direction == LONG:
                trade.pnl_ticks = (close_price - trade.entry_price) / self.cfg.tick_size
            else:
                trade.pnl_ticks = (trade.entry_price - close_price) / self.cfg.tick_size

            trade.pnl_dollars = trade.pnl_ticks * self.cfg.tick_size * self.cfg.point_value - self.cfg.commission_rt
            trade.status = reason

            self.closed_trades.append(trade)
            self.today.trades_closed += 1
            self.today.pnl += trade.pnl_dollars
            if trade.pnl_dollars > 0:
                self.today.winners += 1
                self.today.gross_profit += trade.pnl_dollars
            else:
                self.today.losers += 1
                self.today.gross_loss += abs(trade.pnl_dollars)

            if trade.direction == LONG:
                self.today.long_trades += 1
                self.today.long_pnl += trade.pnl_dollars
            else:
                self.today.short_trades += 1
                self.today.short_pnl += trade.pnl_dollars

            self.all_time_trades += 1
            self.all_time_pnl += trade.pnl_dollars
            if trade.pnl_dollars > 0:
                self.all_time_winners += 1
            closed.append(trade)

        self.open_trades = []
        if closed:
            self._save_state()
        return closed

    # ─── Stop Check (every 1-second tick) ─────────────────────────────

    def check_stops(self, h: float, l: float, ts_unix: float, ts_str: str):
        """Check stops on every 1-second tick. Returns list of closed trades."""
        cfg = self.cfg
        closed = []
        still_open = []

        for trade in self.open_trades:
            trade.bars_held += 1

            if trade.direction == LONG:
                # Track highest high since entry
                if h > trade.extreme_since_entry:
                    trade.extreme_since_entry = h
                unrealized_ticks = (trade.extreme_since_entry - trade.entry_price) / cfg.tick_size
                trail = cfg.trail_price(LONG)
            else:
                # Track lowest low since entry
                if l < trade.extreme_since_entry:
                    trade.extreme_since_entry = l
                unrealized_ticks = (trade.entry_price - trade.extreme_since_entry) / cfg.tick_size
                trail = cfg.trail_price(SHORT)

            # 4-layer stop logic
            # Lock override: break lock early if profit exceeds threshold
            lock_active = trade.lock_until_ts and ts_unix < trade.lock_until_ts
            if lock_active and cfg.lock_override_ticks > 0:
                if unrealized_ticks >= cfg.lock_override_ticks:
                    lock_active = False  # Override — let trailing/profit logic take over

            if lock_active:
                # Layer 1: bar lock — fixed stop
                stop_price = trade.initial_stop
            else:
                if trade.direction == LONG:
                    # Layer 4 (base): trailing or tightened trail
                    if unrealized_ticks >= cfg.lock_at_ticks:
                        stop_price = trade.extreme_since_entry - cfg.tight_trail_price
                    else:
                        stop_price = trade.extreme_since_entry - trail

                    # Layer 3: breakeven+ floor
                    if unrealized_ticks >= cfg.be_at_ticks:
                        stop_price = max(stop_price, trade.entry_price + cfg.be_stop_price)

                    # Layer 2: profit lock floor (capped at extreme to prevent phantom prices)
                    if unrealized_ticks >= cfg.lock_at_ticks:
                        lock_floor = min(trade.entry_price + cfg.lock_stop_price, trade.extreme_since_entry)
                        stop_price = max(stop_price, lock_floor)

                    # Safety clamp: stop can NEVER exceed the highest price actually traded
                    stop_price = min(stop_price, trade.extreme_since_entry)
                else:
                    # Layer 4 (base): trailing or tightened trail ABOVE extreme low
                    if unrealized_ticks >= cfg.lock_at_ticks:
                        stop_price = trade.extreme_since_entry + cfg.tight_trail_price
                    else:
                        stop_price = trade.extreme_since_entry + trail

                    # Layer 3: breakeven+ floor (stop moves DOWN toward entry for shorts)
                    if unrealized_ticks >= cfg.be_at_ticks:
                        stop_price = min(stop_price, trade.entry_price - cfg.be_stop_price)

                    # Layer 2: profit lock floor (capped at extreme to prevent phantom prices)
                    if unrealized_ticks >= cfg.lock_at_ticks:
                        lock_floor = max(trade.entry_price - cfg.lock_stop_price, trade.extreme_since_entry)
                        stop_price = min(stop_price, lock_floor)

                    # Safety clamp: stop can NEVER be below the lowest price actually traded
                    stop_price = max(stop_price, trade.extreme_since_entry)

            # Check if stop is hit
            stop_hit = False
            if trade.direction == LONG and l <= stop_price:
                stop_hit = True
            elif trade.direction == SHORT and h >= stop_price:
                stop_hit = True

            if stop_hit:
                # Determine which layer triggered for logging
                layer = "TRAIL"
                if trade.lock_until_ts and ts_unix < trade.lock_until_ts:
                    layer = "BAR_LOCK"
                elif unrealized_ticks >= cfg.lock_at_ticks:
                    layer = "PROFIT_LOCK"
                elif unrealized_ticks >= cfg.be_at_ticks:
                    layer = "BREAKEVEN+"

                log.debug(f"[{cfg.name}] STOP #{trade.id}: layer={layer} "
                          f"price={stop_price:{cfg.price_fmt}} "
                          f"({trade.direction}, extreme={trade.extreme_since_entry:{cfg.price_fmt}})")

                self.close_trade(trade, stop_price, ts_str)
                closed.append(trade)
            else:
                still_open.append(trade)

        if closed:
            self.open_trades = still_open
            self._save_state()

        return closed

    # ─── Entry Signal Check (on completed 1-minute candle) ────────────

    def check_entry_signal(self, o: float, h: float, l: float, c: float,
                           ts_str: str, ts_unix: float):
        """
        Check a completed 1-minute candle for entry signals.
        Respects current_mode: LONG_ONLY, SHORT_ONLY, or BOTH.
        Returns trade or None.
        """
        cfg = self.cfg
        is_green = c > o
        is_red = c < o
        candle_body = abs(o - c)

        # Time filter: full session except 4:31 PM - 5:59 PM ET
        now_et = datetime.now(ET)
        et_hour = now_et.hour
        et_minute = now_et.minute
        in_break = (et_hour == 16 and et_minute > 30) or (et_hour == 17)

        # Always track consecutive candles (even during break for continuity)
        if is_green:
            if self.consec_green_count == 0:
                self.consec_green_start_open = o
            self.consec_green_count += 1
            # Reset red streak
            self.consec_red_count = 0
            self.consec_red_start_open = None
        elif is_red:
            if self.consec_red_count == 0:
                self.consec_red_start_open = o
            self.consec_red_count += 1
            # Reset green streak
            self.consec_green_count = 0
            self.consec_green_start_open = None
        else:
            # Doji — reset both
            self.consec_green_count = 0
            self.consec_green_start_open = None
            self.consec_red_count = 0
            self.consec_red_start_open = None

        if in_break:
            return None

        # Already at max positions
        if len(self.open_trades) >= cfg.max_positions:
            return None

        # ── Check LONG signals ──
        long_allowed = self.current_mode in (MODE_LONG_ONLY, MODE_BOTH)
        long_signal = False
        long_type = ""

        if long_allowed:
            elephant_long = is_green and candle_body >= cfg.entry_threshold
            consec_long = False
            if self.consec_green_count >= 2 and self.consec_green_start_open is not None:
                cumulative_move = c - self.consec_green_start_open
                if cumulative_move >= cfg.entry_threshold:
                    consec_long = True

            if elephant_long:
                long_signal = True
                long_type = "ELEPHANT"
            elif consec_long:
                long_signal = True
                long_type = f"CONSEC {self.consec_green_count} GREEN"

        # ── Check SHORT signals ──
        short_allowed = self.current_mode in (MODE_SHORT_ONLY, MODE_BOTH)
        short_signal = False
        short_type = ""

        if short_allowed:
            elephant_short = is_red and candle_body >= cfg.entry_threshold
            consec_short = False
            if self.consec_red_count >= 2 and self.consec_red_start_open is not None:
                cumulative_move = self.consec_red_start_open - c  # downward is positive
                if cumulative_move >= cfg.entry_threshold:
                    consec_short = True

            if elephant_short:
                short_signal = True
                short_type = "ELEPHANT"
            elif consec_short:
                short_signal = True
                short_type = f"CONSEC {self.consec_red_count} RED"

        # Log blocked signals
        if not long_allowed and is_green and candle_body >= cfg.entry_threshold:
            log.debug(f"[{cfg.name}] SIGNAL: ELEPHANT GREEN {candle_body/cfg.tick_size:.1f}t "
                      f"-- blocked by {self.current_mode} mode")
        if not short_allowed and is_red and candle_body >= cfg.entry_threshold:
            log.debug(f"[{cfg.name}] SIGNAL: ELEPHANT RED {candle_body/cfg.tick_size:.1f}t "
                      f"-- blocked by {self.current_mode} mode")

        # Execute signal (long takes priority if both fire on same candle — shouldn't happen)
        if long_signal:
            body_ticks = candle_body / cfg.tick_size
            lock_minutes = cfg.lock_bar_large if body_ticks >= cfg.lock_body_threshold else cfg.lock_bar_small
            lock_until_ts = ts_unix + (lock_minutes * 60)
            trade = self.open_trade(LONG, c, h, long_type, ts_str, body_ticks, lock_until_ts)
            self.consec_green_count = 0
            self.consec_green_start_open = None
            return trade

        if short_signal:
            body_ticks = candle_body / cfg.tick_size
            lock_minutes = cfg.lock_bar_large if body_ticks >= cfg.lock_body_threshold else cfg.lock_bar_small
            lock_until_ts = ts_unix + (lock_minutes * 60)
            trade = self.open_trade(SHORT, c, l, short_type, ts_str, body_ticks, lock_until_ts)
            self.consec_red_count = 0
            self.consec_red_start_open = None
            return trade

        return None

    # ─── Process 1-second tick ────────────────────────────────────────

    def process_tick(self, o: float, h: float, l: float, c: float, v: int,
                     current_minute: str, ts_unix: float, ts_str: str):
        """
        Process a 1-second tick:
          1. Check stops on every tick
          2. Build 1-minute candle + pre-compute elephant detection
          3. On candle completion: store candle, update trend score, check entries
        Returns: (closed_trades, new_trade_or_none)
        """
        # Check stops first
        closed = self.check_stops(h, l, ts_unix, ts_str)

        # Build 1-minute candle
        new_trade = None
        if self.candle is None or current_minute != self.candle["minute"]:
            # New minute — process completed candle
            if self.candle is not None:
                # Store completed candle for trend score (no look-ahead: only closed bars)
                self.recent_opens.append(self.candle["o"])
                self.recent_highs.append(self.candle["h"])
                self.recent_lows.append(self.candle["l"])
                self.recent_closes.append(self.candle["c"])
                # Keep only last 100 bars to limit memory
                if len(self.recent_closes) > 100:
                    self.recent_opens = self.recent_opens[-100:]
                    self.recent_highs = self.recent_highs[-100:]
                    self.recent_lows = self.recent_lows[-100:]
                    self.recent_closes = self.recent_closes[-100:]

                # Update trend score BEFORE checking entries (no look-ahead)
                self.update_trend_score(
                    self.candle["h"], self.candle["l"], self.candle["c"]
                )

                self.check_new_day()
                new_trade = self.check_entry_signal(
                    self.candle["o"], self.candle["h"],
                    self.candle["l"], self.candle["c"],
                    ts_str, ts_unix,
                )
            # Start new candle — reset pre-compute state
            self.candle = {"o": o, "h": h, "l": l, "c": c, "v": v,
                           "minute": current_minute}
            self._pre_compute = None
        else:
            # Update current candle
            if h > self.candle["h"]:
                self.candle["h"] = h
            if l < self.candle["l"]:
                self.candle["l"] = l
            self.candle["c"] = c
            self.candle["v"] += v

            # ── Pre-compute: detect elephant mid-candle ──
            # If body already exceeds threshold, prepare order details
            # so we fire instantly on candle close instead of computing then
            if len(self.open_trades) < self.cfg.max_positions:
                candle_o = self.candle["o"]
                body = abs(candle_o - c)
                if body >= self.cfg.entry_threshold:
                    if c > candle_o:
                        # Green candle — potential LONG
                        if self.current_mode in (MODE_LONG_ONLY, MODE_BOTH):
                            self._pre_compute = {
                                "direction": LONG,
                                "price": c,
                                "extreme": self.candle["h"],
                                "body_ticks": body / self.cfg.tick_size,
                                "signal_type": "ELEPHANT",
                            }
                    elif c < candle_o:
                        # Red candle — potential SHORT
                        if self.current_mode in (MODE_SHORT_ONLY, MODE_BOTH):
                            self._pre_compute = {
                                "direction": SHORT,
                                "price": c,
                                "extreme": self.candle["l"],
                                "body_ticks": body / self.cfg.tick_size,
                                "signal_type": "ELEPHANT",
                            }
                    else:
                        self._pre_compute = None
                else:
                    self._pre_compute = None

        return closed, new_trade


# ─── Main Bot ─────────────────────────────────────────────────────────────────
class MetalsUnifiedBot:
    def __init__(self, instruments: List[str] = None, paper_only: bool = False):
        if instruments is None:
            instruments = ["SIL"]  # Production: SIL only (baseline, no lock override)

        self.trackers: Dict[str, InstrumentTracker] = {}

        configs = {"MGC": MGC_CONFIG, "SIL": SIL_CONFIG}
        for name in instruments:
            self.trackers[name] = InstrumentTracker(configs[name])

        self.daily_summary_sent = False
        self.eod_closed = False
        self.bar_count = 0

        # Position cache — Tradovate is source of truth
        # Pre-polled during candle to avoid latency at trade time
        self._position_cache = {}        # {instrument: netPos}
        self._position_cache_time = 0.0  # Unix timestamp of last poll
        self._position_cache_max_age = 5.0  # Max age in seconds before considered stale

        # Tradovate trading integration
        if TRADOVATE_AVAILABLE and not paper_only:
            self.tradovate = TradovateTrader()
            log.info(f"Tradovate trading: {self.tradovate.status()}")
        else:
            self.tradovate = None
            if paper_only:
                log.info("Tradovate trading: DISABLED (--paper-only flag)")
            else:
                log.info("Tradovate trading: DISABLED (module not available)")

    def send_status_update(self):
        """Send periodic status showing open positions for all instruments."""
        lines = []
        total_pnl = 0.0

        for name, tracker in self.trackers.items():
            cfg = tracker.cfg
            total_pnl += tracker.today.pnl

            mode_emoji = {"LONG_ONLY": "\u2B06\uFE0F", "SHORT_ONLY": "\u2B07\uFE0F", "BOTH": "\u21C5"}
            mode_str = f"{mode_emoji.get(tracker.current_mode, '')} {tracker.current_mode}"
            trend_str = f"trend={tracker.current_trend_score:.0f}% {tracker.current_trend_direction}"

            if not tracker.open_trades:
                lines.append(f"\n**{cfg.emoji} {cfg.label}:** No positions | {mode_str} | {trend_str}")
                continue

            lines.append(f"\n**{cfg.emoji} {cfg.label}:** {mode_str} | {trend_str}")
            for t in tracker.open_trades:
                if t.direction == LONG:
                    unrealized = (t.extreme_since_entry - t.entry_price) / cfg.tick_size
                else:
                    unrealized = (t.entry_price - t.extreme_since_entry) / cfg.tick_size

                if t.lock_until_ts and time.time() < t.lock_until_ts:
                    remaining = int(t.lock_until_ts - time.time())
                    lock_str = f"\U0001F512 {remaining//60}m{remaining%60}s locked"
                elif unrealized >= cfg.lock_at_ticks:
                    lock_str = "\U0001F4B0 profit locked"
                elif unrealized >= cfg.be_at_ticks:
                    lock_str = "\U0001F6E1\uFE0F breakeven+"
                else:
                    lock_str = "trailing"

                dir_arrow = "\u2B06" if t.direction == LONG else "\u2B07"
                fmt = cfg.price_fmt
                extreme_label = "High" if t.direction == LONG else "Low"
                lines.append(
                    f"  {dir_arrow} #{t.id}: ${t.entry_price:{fmt}} | "
                    f"{extreme_label}: ${t.extreme_since_entry:{fmt}} | "
                    f"+{unrealized:.0f}t | {lock_str}"
                )

        if not any(t.open_trades for t in self.trackers.values()):
            return

        discord_send(
            "\U0001F4CA METALS UNIFIED \u2014 OPEN POSITIONS",
            "\n".join(lines) + f"\n\n**Combined Day P&L: ${total_pnl:+,.2f}**",
            0x2196F3,
        )

    def send_daily_summary(self):
        """Send end-of-day performance summary for all instruments."""
        sections = []
        combined_pnl = 0.0
        combined_trades = 0
        combined_winners = 0

        for name, tracker in self.trackers.items():
            cfg = tracker.cfg
            d = tracker.today
            combined_pnl += d.pnl
            combined_trades += d.trades_closed
            combined_winners += d.winners

            if d.trades_closed == 0 and d.signals_fired == 0:
                sections.append(f"**{cfg.emoji} {cfg.label}:** No activity")
                continue

            wr = 100 * d.winners / d.trades_closed if d.trades_closed > 0 else 0
            pf = d.gross_profit / d.gross_loss if d.gross_loss > 0 else float("inf")
            pf_str = f"{pf:.2f}" if pf != float("inf") else "\u221E"

            sections.append(
                f"**{cfg.emoji} {cfg.label}**\n"
                f"Signals: {d.signals_fired} | Closed: {d.trades_closed}\n"
                f"W/L: {d.winners}/{d.losers} ({wr:.1f}%) | PF: {pf_str}\n"
                f"\u2B06 Long: {d.long_trades} trades | ${d.long_pnl:+,.2f}\n"
                f"\u2B07 Short: {d.short_trades} trades | ${d.short_pnl:+,.2f}\n"
                f"**Day P&L: ${d.pnl:+,.2f}**\n"
                f"All-time: {tracker.all_time_trades} trades | ${tracker.all_time_pnl:+,.2f}"
            )

        combined_wr = 100 * combined_winners / combined_trades if combined_trades > 0 else 0
        summary = "\n\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n".join(sections)

        # Shadow limit analysis
        shadow_section = ""
        all_closed = []
        for tracker in self.trackers.values():
            all_closed.extend(tracker.closed_trades)

        trades_with_shadow = [t for t in all_closed if t.market_slippage_ticks is not None]
        if trades_with_shadow:
            total_slippage_ticks = sum(abs(t.market_slippage_ticks) for t in trades_with_shadow)
            avg_slippage = total_slippage_ticks / len(trades_with_shadow)
            limit_fills = sum(1 for t in trades_with_shadow if t.shadow_limit_would_fill)
            limit_rate = 100 * limit_fills / len(trades_with_shadow)
            total_slippage_dollars = sum(
                abs(t.market_slippage_ticks) * t.entry_body_ticks * 0  # placeholder
                for t in trades_with_shadow
            )
            # Calculate actual dollar cost of slippage
            slippage_cost = 0
            for t in trades_with_shadow:
                cfg_name = t.instrument
                cfg = self.trackers[cfg_name].cfg if cfg_name in self.trackers else None
                if cfg:
                    slippage_cost += abs(t.market_slippage_ticks) * cfg.tick_size * cfg.point_value

            shadow_section = (
                f"\n\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
                f"\U0001F50D **SHADOW LIMIT ANALYSIS**\n"
                f"Trades with fill data: {len(trades_with_shadow)}\n"
                f"Avg market slippage: {avg_slippage:.1f} ticks\n"
                f"Total slippage cost: ${slippage_cost:,.2f}\n"
                f"Limit would have filled: {limit_fills}/{len(trades_with_shadow)} ({limit_rate:.0f}%)\n"
                f"**Savings if using limits: ${slippage_cost:,.2f}**"
            )

        discord_send(
            f"\U0001F4CA METALS DAILY SUMMARY (TRADOVATE) \u2014 {datetime.now(ET).strftime('%Y-%m-%d')}",
            (
                f"{summary}\n"
                f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
                f"**COMBINED:** {combined_trades} trades | "
                f"{combined_wr:.1f}% WR | "
                f"**${combined_pnl:+,.2f}**"
                f"{shadow_section}"
            ),
            0x3FB950 if combined_pnl >= 0 else 0xF85149,
        )
        log.info(f"Daily summary sent: {combined_trades} trades, ${combined_pnl:+,.2f}")

    def _start_scheduler_thread(self):
        """Background thread for periodic tasks."""
        def scheduler():
            last_status_hour = -1
            while True:
                try:
                    now = datetime.now(ET)
                    half_hour = now.hour * 2 + (1 if now.minute >= 30 else 0)
                    if half_hour != last_status_hour:
                        has_open = any(t.open_trades for t in self.trackers.values())
                        if has_open:
                            self.send_status_update()
                        last_status_hour = half_hour

                    # EOD forced close at 4:40 PM ET (before 4:45 initial margin switch)
                    if now.hour == 16 and 40 <= now.minute <= 59 and not self.eod_closed:
                        for name, tracker in self.trackers.items():
                            if tracker.open_trades:
                                close_price = tracker.candle["c"] if tracker.candle else 0
                                if close_price > 0:
                                    closed = tracker.force_close_all(
                                        close_price,
                                        now.strftime("%m/%d %H:%M:%S"),
                                        "EOD_CLOSE",
                                    )
                                    for trade in closed:
                                        self._send_exit_alert(tracker, trade)
                                        log.info(
                                            f"[{name}] EOD CLOSE #{trade.id} "
                                            f"({trade.direction}) @ "
                                            f"{close_price:{tracker.cfg.price_fmt}} | "
                                            f"{trade.pnl_ticks:+.0f}t | "
                                            f"${trade.pnl_dollars:+.2f}"
                                        )
                                        # Tradovate: cancel stop + exit position
                                        if self.tradovate:
                                            self._tradovate_exit(tracker, trade)
                                            self.tradovate.record_pnl(trade.pnl_dollars)
                        self.eod_closed = True
                        discord_send(
                            "\U0001F514 EOD \u2014 ALL POSITIONS CLOSED",
                            f"Forced flat at 4:40 PM ET before initial margin switch at 4:45.\n"
                            f"Entries resume at 6:00 PM ET.",
                            0xF0883E,
                        )
                        log.info("EOD: All positions force-closed at 4:40 PM ET")

                    # Daily summary at 5:05 PM ET
                    if now.hour == 17 and 5 <= now.minute <= 7 and not self.daily_summary_sent:
                        self.send_daily_summary()
                        self.daily_summary_sent = True

                    # Reset flags after 6 PM for next session
                    if now.hour == 18:
                        self.daily_summary_sent = False
                        self.eod_closed = False
                        # Tradovate daily reset
                        if self.tradovate:
                            self.tradovate.reset_daily()

                except Exception as e:
                    log.error(f"Scheduler error: {e}")

                time.sleep(60)

        t = threading.Thread(target=scheduler, daemon=True)
        t.start()
        log.info("Scheduler thread started (status updates + daily summary)")

    def _send_entry_alert(self, tracker: InstrumentTracker, trade: PaperTrade):
        cfg = tracker.cfg
        fmt = cfg.price_fmt
        lock_min = int((trade.lock_until_ts - time.time()) / 60) if trade.lock_until_ts else 0
        dir_label = "LONG" if trade.direction == LONG else "SHORT"
        dir_arrow = "\u2B06\uFE0F" if trade.direction == LONG else "\u2B07\uFE0F"

        discord_send(
            f"{cfg.emoji} {dir_arrow} {dir_label} SIGNAL \u2014 {cfg.label} \u2014 {trade.signal_type}",
            (
                f"**{cfg.name} {dir_label} @ ${trade.entry_price:{fmt}}**\n"
                f"Body: ${trade.entry_body_ticks * cfg.tick_size:{fmt}} "
                f"({trade.entry_body_ticks:.0f} ticks)\n"
                f"Stop: ${trade.initial_stop:{fmt}} (locked {lock_min}min)\n"
                f"Mode: {tracker.current_mode} | "
                f"Trend: {tracker.current_trend_score:.0f}% {tracker.current_trend_direction}\n"
                f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
                f"Paper trade #{trade.id} opened\n"
                f"Positions: {len(tracker.open_trades)}/{cfg.max_positions}\n"
                f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
                f"\U0001F4CA **{cfg.label} Today:**\n"
                f"Trades: {tracker.today.trades_closed} | "
                f"Winners: {tracker.today.winners} | "
                f"P&L: ${tracker.today.pnl:+,.2f}\n"
                f"All-time: ${tracker.all_time_pnl:+,.2f}"
            ),
            cfg.color,
            instrument=cfg.name,
        )

    def _send_exit_alert(self, tracker: InstrumentTracker, trade: PaperTrade):
        cfg = tracker.cfg
        fmt = cfg.price_fmt
        result_emoji = "\u2705" if trade.pnl_dollars > 0 else "\u274C"
        color = 0x00E676 if trade.pnl_dollars > 0 else 0xF85149
        dir_label = "LONG" if trade.direction == LONG else "SHORT"

        discord_send(
            f"{cfg.emoji} {dir_label} CLOSED {result_emoji} \u2014 {cfg.label}",
            (
                f"**Trade #{trade.id} ({dir_label})**\n"
                f"Entry: ${trade.entry_price:{fmt}} \u2192 Exit: ${trade.exit_price:{fmt}}\n"
                f"Result: {trade.pnl_ticks:+.0f} ticks (${trade.pnl_dollars:+.2f})\n"
                f"Held: {trade.bars_held}s\n"
                f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
                f"**{cfg.label} Today:** {tracker.today.winners}W/{tracker.today.losers}L | "
                f"${tracker.today.pnl:+,.2f}\n"
                f"\u2B06 Long: {tracker.today.long_trades} | ${tracker.today.long_pnl:+,.2f} | "
                f"\u2B07 Short: {tracker.today.short_trades} | ${tracker.today.short_pnl:+,.2f}\n"
                f"**All-time:** ${tracker.all_time_pnl:+,.2f} "
                f"({tracker.all_time_trades} trades)"
            ),
            color,
            instrument=cfg.name,
        )

    def _adjust_fill_price(self, tracker: InstrumentTracker, trade: PaperTrade,
                           actual_fill: float):
        """After a Tradovate fill, adjust trade entry price and stops using the
        actual fill price returned directly from enter_trade()."""
        cfg = tracker.cfg
        fmt = cfg.price_fmt

        if actual_fill <= 0:
            log.warning(f"[{cfg.name}] FILL ADJUST: invalid fill price {actual_fill}")
            return

        old_entry = trade.entry_price
        slippage_ticks = (actual_fill - old_entry) / cfg.tick_size

        # Update entry price
        trade.entry_price = actual_fill

        # Recalculate initial stop based on actual fill
        trail = cfg.trail_price(trade.direction)
        if trade.direction == LONG:
            trade.initial_stop = actual_fill - trail
        else:
            trade.initial_stop = actual_fill + trail
            # For shorts, slippage is reversed (lower fill = better)
            slippage_ticks = -slippage_ticks

        # Shadow limit tracking — record what happened
        trade.market_fill_price = actual_fill
        trade.market_slippage_ticks = slippage_ticks

        # Would a limit order at the signal price have filled?
        # For LONG: limit buy at signal_price → fills if price dips to or below signal_price
        # For SHORT: limit sell at signal_price → fills if price rises to or above signal_price
        # Since the market order filled, the price WAS at this level — a limit would have filled
        # if the fill price was at or better than signal price
        if trade.direction == LONG:
            trade.shadow_limit_would_fill = actual_fill <= old_entry + (2 * cfg.tick_size)
        else:
            trade.shadow_limit_would_fill = actual_fill >= old_entry - (2 * cfg.tick_size)

        tracker._save_state()
        log.info(f"[{cfg.name}] FILL ADJUSTED: signal={old_entry:{fmt}} -> "
                 f"fill={actual_fill:{fmt}} (slippage: {slippage_ticks:+.0f}t) | "
                 f"new stop={trade.initial_stop:{fmt}} | "
                 f"limit_would_fill={trade.shadow_limit_would_fill}")

    def _poll_tradovate_position(self, instrument: str) -> int:
        """Poll Tradovate for actual position. Returns netPos (0=flat, +N=long, -N=short).
        Caches result for up to _position_cache_max_age seconds."""
        import time as _time
        now = _time.time()

        # Return cached value if fresh enough
        if instrument in self._position_cache and (now - self._position_cache_time) < self._position_cache_max_age:
            return self._position_cache[instrument]

        # Poll Tradovate
        if not self.tradovate or not self.tradovate.access_token:
            return self._position_cache.get(instrument, 0)

        positions = self.tradovate.get_positions()
        # Reset all cached positions to 0
        for name in self.trackers:
            self._position_cache[name] = 0

        if positions:
            from tradovate_trader import SYMBOLS as TV_SYMBOLS
            for pos in positions:
                net_pos = pos.get("netPos", 0)
                if net_pos == 0:
                    continue
                # Match position to instrument by checking all symbols
                for inst_name, symbol in TV_SYMBOLS.items():
                    if inst_name in self.trackers:
                        # We can't easily match by contractId without a lookup,
                        # so set the first non-zero position we find for each instrument
                        self._position_cache[inst_name] = net_pos
                        break

        self._position_cache_time = now
        cached = self._position_cache.get(instrument, 0)
        log.debug(f"[{instrument}] Position poll: netPos={cached}")
        return cached

    def _tradovate_exit(self, tracker: InstrumentTracker, trade: PaperTrade):
        """Close position using Tradovate's liquidatePosition endpoint.
        This guarantees the position is closed — no risk of accidentally
        opening the opposite direction like opposing market orders do."""
        cfg = tracker.cfg
        name = cfg.name

        # Cancel the exchange-side stop order if we have one
        active_trade = self.tradovate.active_trades.get(name)
        if active_trade and active_trade.stop_order_id:
            cancel_result = self.tradovate.cancel_order(active_trade.stop_order_id)
            log.info(f"[{name}] TRADOVATE: cancel stop #{active_trade.stop_order_id} -> "
                     f"{cancel_result['status']}")
            if active_trade.tp_order_id:
                self.tradovate.cancel_order(active_trade.tp_order_id)

        # Use liquidatePosition to close — Tradovate handles direction and qty
        # Requires contractId — look it up or use cached value from preflight
        from tradovate_trader import SYMBOLS as TV_SYMBOLS
        symbol = TV_SYMBOLS.get(name)
        contract_id = 0
        if symbol and self.tradovate.account_id:
            # Get contractId from Tradovate
            contract = self.tradovate._api_call("GET", f"/contract/find?name={symbol}")
            if contract:
                contract_id = contract.get("id", 0)

        if contract_id and self.tradovate.account_id:
            result = self.tradovate._api_call("POST", "/order/liquidatePosition", {
                "accountId": self.tradovate.account_id,
                "contractId": contract_id,
                "admin": False,
            })
            exit_status = "OK" if result is not None else "FAILED"
            log.info(f"[{name}] TRADOVATE EXIT (liquidatePosition): {exit_status}")

            if exit_status == "OK":
                # Verify position is actually flat
                import time as _time
                _time.sleep(0.5)
                net = self._poll_tradovate_position(name)
                if net != 0:
                    log.warning(f"[{name}] TRADOVATE: position NOT flat after liquidate — "
                                f"netPos={net} — retrying with contractId={contract_id}")
                    self.tradovate._api_call("POST", "/order/liquidatePosition", {
                        "accountId": self.tradovate.account_id,
                        "contractId": contract_id,
                        "admin": False,
                    })
                    _time.sleep(0.5)
                    net = self._poll_tradovate_position(name)
                    if net != 0:
                        log.error(f"[{name}] TRADOVATE: STILL NOT FLAT after retry — netPos={net}")
                    else:
                        log.info(f"[{name}] TRADOVATE: flat after retry liquidate")
                else:
                    log.info(f"[{name}] TRADOVATE: position confirmed flat after liquidate")
            else:
                log.error(f"[{name}] TRADOVATE EXIT FAILED — position may still be open!")

        # Clear Tradovate active trade tracking
        self.tradovate.active_trades[name] = None
        self.tradovate.positions[name] = 0

    def _send_mode_change_alert(self, tracker: InstrumentTracker, old_mode: str, new_mode: str):
        cfg = tracker.cfg
        mode_emoji = {"LONG_ONLY": "\u2B06\uFE0F", "SHORT_ONLY": "\u2B07\uFE0F", "BOTH": "\u21C5"}

        discord_send(
            f"{cfg.emoji} MODE CHANGE \u2014 {cfg.label}",
            (
                f"{mode_emoji.get(old_mode, '')} {old_mode} \u2192 "
                f"{mode_emoji.get(new_mode, '')} {new_mode}\n"
                f"Trend: {tracker.current_trend_score:.0f}% {tracker.current_trend_direction}"
            ),
            0xF0883E,
            instrument=cfg.name,
        )

    def _sync_tradovate_positions(self):
        """Sync Tradovate positions with internal tracker state on startup/reconnect."""
        if not self.tradovate:
            return

        for name, tracker in self.trackers.items():
            has_paper = len(tracker.open_trades) > 0
            has_tv, net_pos = self.tradovate.has_open_position(name)

            if has_paper and not has_tv:
                log.warning(f"[{name}] SYNC: paper has {len(tracker.open_trades)} open but "
                            f"Tradovate has NO position — closing paper trades")
                if tracker.candle and tracker.candle.get("c", 0) > 0:
                    closed = tracker.force_close_all(
                        tracker.candle["c"],
                        datetime.now(ET).strftime("%m/%d %H:%M:%S"),
                        "TV_SYNC_CLOSE",
                    )
                    for trade in closed:
                        self._send_exit_alert(tracker, trade)
                        self.tradovate.record_pnl(trade.pnl_dollars)
            elif not has_paper and has_tv:
                log.warning(f"[{name}] SYNC: paper has NO trades but Tradovate has "
                            f"net_pos={net_pos} — needs manual reconciliation")
                discord_send(
                    f"\U0001F6A8 POSITION MISMATCH \u2014 {tracker.cfg.label}",
                    f"Paper: 0 open trades\nTradovate: net_pos={net_pos}\n"
                    f"Manual reconciliation needed!",
                    0xF85149,
                    instrument=name,
                )
            elif has_paper and has_tv:
                log.info(f"[{name}] SYNC: paper={len(tracker.open_trades)} open, "
                         f"Tradovate net_pos={net_pos} — OK")

    # ─── Databento Live Streaming + Tradovate Execution ──────────────

    def run_databento(self):
        import databento as db

        symbols = [t.cfg.databento_symbol for t in self.trackers.values()]
        instrument_names = [t.cfg.name for t in self.trackers.values()]

        log.info("=" * 60)
        log.info("  Metals Elephant Bar UNIFIED Bot (Tradovate DMA)")
        log.info("=" * 60)
        log.info(f"  Instruments: {', '.join(instrument_names)}")
        for name, tracker in self.trackers.items():
            cfg = tracker.cfg
            log.info(f"  {cfg.emoji} {cfg.label}: entry={cfg.entry_ticks}t "
                     f"long_trail={cfg.long_trail_ticks}t short_trail={cfg.short_trail_ticks}t "
                     f"BE@{cfg.be_at_ticks}t lock@{cfg.lock_at_ticks}t")
            log.info(f"     Trend: lookback={cfg.trend_lookback} threshold={cfg.trend_threshold}%")
            log.info(f"     All-time: {tracker.all_time_trades} trades, "
                     f"${tracker.all_time_pnl:+,.2f}, {len(tracker.open_trades)} open, "
                     f"mode={tracker.current_mode}")
        log.info("=" * 60)

        # Startup Discord alert
        instrument_lines = []
        for name, tracker in self.trackers.items():
            cfg = tracker.cfg
            instrument_lines.append(
                f"{cfg.emoji} **{cfg.label}**: {cfg.entry_ticks}t entry, "
                f"L:{cfg.long_trail_ticks}t/S:{cfg.short_trail_ticks}t trail, "
                f"${cfg.pnl_per_tick:.2f}/tick\n"
                f"   Trend: {cfg.trend_lookback}-bar lookback, "
                f">{cfg.trend_threshold}% threshold\n"
                f"   All-time: {tracker.all_time_trades} trades | "
                f"${tracker.all_time_pnl:+,.2f} | "
                f"{len(tracker.open_trades)} open | mode={tracker.current_mode}"
            )

        tv_status = self.tradovate.status() if self.tradovate else "DISABLED"
        discord_send(
            "\U0001F7E2 METALS UNIFIED BOT STARTED (TRADOVATE)",
            (
                f"**Elephant Bar Unified \u2014 Tradovate DMA**\n"
                f"Data: **Databento LIVE** (real-time 1s)\n"
                f"Execution: **Tradovate** ({tv_status})\n"
                f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
                + "\n".join(instrument_lines)
            ),
            0x2196F3,
        )

        self._start_scheduler_thread()

        # Tradovate startup: authenticate + start WebSocket
        if self.tradovate:
            if self.tradovate.startup():
                log.info(f"Tradovate startup OK: account={self.tradovate.account_spec} "
                         f"ws={self.tradovate.ws_connected}")
            else:
                log.error("Tradovate startup FAILED — running paper-only")
                discord_send(
                    "\U0001F6A8 TRADOVATE STARTUP FAILED",
                    "Authentication or WebSocket failed.\nRunning in paper-only mode.",
                    0xF85149,
                )
                self.tradovate = None

        # Sync Tradovate positions with paper tracker
        self._sync_tradovate_positions()

        tick_count = 0

        while True:
            try:
                log.info(f"Connecting to Databento live stream: {symbols}...")

                # Re-sync Tradovate positions on every reconnect
                self._sync_tradovate_positions()

                client = db.Live(key=DATABENTO_API_KEY)
                client.subscribe(
                    dataset="GLBX.MDP3",
                    symbols=symbols,
                    schema="ohlcv-1s",
                    stype_in="raw_symbol",
                )
                log.info("Databento 1s stream connected")

                for record in client:
                    rec_type = type(record).__name__

                    if rec_type == "SystemMsg":
                        continue
                    if not hasattr(record, 'open'):
                        continue

                    try:
                        o = record.open / 1e9
                        h = record.high / 1e9
                        l = record.low / 1e9
                        c = record.close / 1e9
                        v = record.volume

                        if o <= 0 or h <= 0 or l <= 0 or c <= 0:
                            continue

                        ts_ns = record.ts_event
                        ts_unix = ts_ns / 1e9
                        ts_dt = datetime.fromtimestamp(ts_unix, tz=ET)
                        current_minute = ts_dt.strftime("%Y-%m-%d %H:%M")
                        ts_str = ts_dt.strftime("%m/%d %H:%M:%S")
                        tick_count += 1

                    except Exception as e:
                        log.error(f"Tick parse error: {e}")
                        continue

                    # Route tick to correct instrument tracker by price range
                    tracker = None
                    if c > 500 and "MGC" in self.trackers:
                        tracker = self.trackers["MGC"]
                    elif c < 500 and "SIL" in self.trackers:
                        tracker = self.trackers["SIL"]

                    if tracker is None:
                        continue

                    # Track mode before processing (for mode change alerts)
                    old_mode = tracker.current_mode

                    # Process tick
                    closed, new_trade = tracker.process_tick(
                        o, h, l, c, v, current_minute, ts_unix, ts_str
                    )

                    # Mode change alert
                    if tracker.current_mode != old_mode:
                        self._send_mode_change_alert(tracker, old_mode, tracker.current_mode)

                    # Send Discord alerts + Tradovate orders for exits
                    for trade in closed:
                        self._send_exit_alert(tracker, trade)
                        log.info(f"[{tracker.cfg.name}] EXIT #{trade.id} ({trade.direction}) @ "
                                 f"{trade.exit_price:{tracker.cfg.price_fmt}} | "
                                 f"{trade.pnl_ticks:+.0f}t | ${trade.pnl_dollars:+.2f}")
                        # Tradovate: cancel stop + market exit
                        if self.tradovate:
                            self._tradovate_exit(tracker, trade)
                            self.tradovate.record_pnl(trade.pnl_dollars)

                    # POSITION SYNC: Before any new entry, verify Tradovate position
                    # The _tradovate_exit already called liquidatePosition and verified flat.
                    # This is a final safety check using the position cache.
                    if new_trade and self.tradovate and self.tradovate.status() == "LIVE":
                        cfg = tracker.cfg
                        net_pos = self._poll_tradovate_position(cfg.name)
                        if net_pos != 0:
                            log.warning(f"[{cfg.name}] POSITION NOT FLAT before entry: netPos={net_pos} — "
                                        f"BLOCKING entry, running reconciliation")
                            tracker.open_trades = [t for t in tracker.open_trades if t.id != new_trade.id]
                            tracker.next_trade_id -= 1
                            tracker.today.trades_opened -= 1
                            tracker.today.signals_fired -= 1
                            tracker._save_state()
                            new_trade = None
                            self.tradovate.reconcile_positions()

                    # Send Discord alert + Tradovate order for entry
                    if new_trade:
                        # Tradovate: attempt to open position FIRST
                        tradovate_ok = True
                        if self.tradovate and self.tradovate.status() == "LIVE":
                            entry_side = "BUY" if new_trade.direction == LONG else "SELL"
                            cfg = tracker.cfg
                            # Use direction-specific trail ticks as initial stop distance
                            stop_ticks = cfg.long_trail_ticks if new_trade.direction == LONG else cfg.short_trail_ticks
                            result = self.tradovate.enter_trade(
                                cfg.name, entry_side, cfg.tick_size,
                                stop_ticks=stop_ticks,
                            )
                            log.info(f"[{cfg.name}] TRADOVATE ENTRY: {entry_side} -> {result['status']}")

                            if result["status"] == "FILLED":
                                # Adjust entry price and stops using actual fill price
                                fill_price = result.get("fill_price", 0)
                                if fill_price > 0:
                                    self._adjust_fill_price(tracker, new_trade, fill_price)
                            elif result["status"] != "FILLED":
                                # Tradovate entry blocked/failed — cancel the paper trade too
                                tradovate_ok = False
                                log.warning(f"[{cfg.name}] ENTRY #{new_trade.id} CANCELLED — "
                                           f"Tradovate {result['status']}: "
                                           f"{result.get('reason', result.get('error', '?'))}")
                                # Remove the paper trade from tracker
                                tracker.open_trades = [t for t in tracker.open_trades if t.id != new_trade.id]
                                tracker.next_trade_id -= 1
                                tracker.today.trades_opened -= 1
                                tracker.today.signals_fired -= 1
                                tracker._save_state()
                                new_trade = None  # Don't send Discord alert

                        if new_trade:
                            self._send_entry_alert(tracker, new_trade)
                            log.info(f"[{tracker.cfg.name}] ENTRY #{new_trade.id} ({new_trade.direction}) @ "
                                     f"{new_trade.entry_price:{tracker.cfg.price_fmt}} | "
                                     f"{new_trade.signal_type} | mode={tracker.current_mode}")
                            # Tradovate: paper mode — just log
                            if self.tradovate and self.tradovate.status() != "LIVE":
                                entry_side = "BUY" if new_trade.direction == LONG else "SELL"
                                cfg = tracker.cfg
                                stop_ticks = cfg.long_trail_ticks if new_trade.direction == LONG else cfg.short_trail_ticks
                                result = self.tradovate.enter_trade(
                                    cfg.name, entry_side, cfg.tick_size,
                                    stop_ticks=stop_ticks,
                                )
                                log.info(f"[{cfg.name}] TRADOVATE ENTRY (paper): "
                                         f"{entry_side} -> {result['status']}")

                    # Heartbeat
                    if tick_count % 120 == 0:
                        parts = []
                        for n, t in self.trackers.items():
                            parts.append(
                                f"{n}: {len(t.open_trades)} open "
                                f"${t.today.pnl:+.2f} "
                                f"mode={t.current_mode}"
                            )
                        log.info(f"TICK #{tick_count}: {c:{tracker.cfg.price_fmt}} | "
                                 + " | ".join(parts))

            except KeyboardInterrupt:
                log.info("Shutting down...")
                combined_pnl = sum(t.today.pnl for t in self.trackers.values())
                discord_send(
                    "\U0001F534 METALS UNIFIED BOT STOPPED (TRADOVATE)",
                    f"Combined Day P&L: ${combined_pnl:+,.2f}\n"
                    + "\n".join(
                        f"{t.cfg.emoji} {t.cfg.label}: ${t.all_time_pnl:+,.2f} all-time"
                        for t in self.trackers.values()
                    ),
                    0xF85149,
                )
                break
            except Exception as e:
                log.error(f"Stream error: {e}\n{traceback.format_exc()}")

                # CRITICAL: Close all open positions immediately on disconnect
                for name, tracker in self.trackers.items():
                    if tracker.open_trades:
                        log.warning(f"[{name}] DISCONNECT: {len(tracker.open_trades)} open positions — "
                                    f"closing via Tradovate immediately")
                        if self.tradovate and self.tradovate.status() == "LIVE":
                            for trade in tracker.open_trades:
                                self._tradovate_exit(tracker, trade)
                        close_price = tracker.candle["c"] if tracker.candle else 0
                        if close_price > 0:
                            closed = tracker.force_close_all(
                                close_price,
                                datetime.now(ET).strftime("%m/%d %H:%M:%S"),
                                "DISCONNECT_CLOSE",
                            )
                            for trade in closed:
                                self._send_exit_alert(tracker, trade)
                                if self.tradovate:
                                    self.tradovate.record_pnl(trade.pnl_dollars)

                discord_send(
                    "\U0001F6A8 STREAM DISCONNECTED — POSITIONS CLOSED",
                    f"Error: {str(e)[:200]}\n"
                    f"**All open positions force-closed for safety.**\n"
                    f"Reconnecting in 30s...",
                    0xF85149,
                )
                time.sleep(30)
                log.info("Attempting reconnect...")


# ─── CLI ──────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Metals Elephant Bar UNIFIED Bot (Tradovate DMA)")
    parser.add_argument("--test-discord", action="store_true", help="Send test Discord message")
    parser.add_argument("--test-summary", action="store_true", help="Send test daily summary")
    parser.add_argument("--status", action="store_true", help="Show current state and exit")
    parser.add_argument("--mgc-only", action="store_true", help="Only trade MGC")
    parser.add_argument("--sil-only", action="store_true", help="Only trade SIL")
    parser.add_argument("--paper-only", action="store_true", help="Force paper mode (no Tradovate orders)")
    args = parser.parse_args()

    if args.test_discord:
        discord_send(
            "\U0001F9EA METALS UNIFIED BOT \u2014 TEST (TRADOVATE)",
            (
                "Metals Elephant Bar UNIFIED Bot (Tradovate DMA) is connected!\n"
                f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
                f"\U0001f947 MGC: {MGC_CONFIG.entry_ticks}t entry, "
                f"L:{MGC_CONFIG.long_trail_ticks}t/S:{MGC_CONFIG.short_trail_ticks}t trail, "
                f"${MGC_CONFIG.pnl_per_tick:.2f}/tick, "
                f"trend: {MGC_CONFIG.trend_lookback}-bar >{MGC_CONFIG.trend_threshold}%\n"
                f"\U0001f948 SIL: {SIL_CONFIG.entry_ticks}t entry, "
                f"L:{SIL_CONFIG.long_trail_ticks}t/S:{SIL_CONFIG.short_trail_ticks}t trail, "
                f"${SIL_CONFIG.pnl_per_tick:.2f}/tick, "
                f"trend: {SIL_CONFIG.trend_lookback}-bar >{SIL_CONFIG.trend_threshold}%"
            ),
            0x2196F3,
        )
        print("Test message sent. Check Discord.")
        return

    instruments = None
    if args.mgc_only:
        instruments = ["MGC"]
    elif args.sil_only:
        instruments = ["SIL"]

    bot = MetalsUnifiedBot(instruments=instruments, paper_only=args.paper_only)

    if args.test_summary:
        bot.send_daily_summary()
        print("Summary sent. Check Discord.")
        return

    if args.status:
        for name, tracker in bot.trackers.items():
            cfg = tracker.cfg
            mode_str = tracker.current_mode
            trend_str = f"{tracker.current_trend_score:.0f}% {tracker.current_trend_direction}"
            print(f"\n  {cfg.emoji} {cfg.label}:")
            print(f"    Mode: {mode_str} | Trend: {trend_str}")
            print(f"    All-time: {tracker.all_time_trades} trades | ${tracker.all_time_pnl:+,.2f}")
            print(f"    Today: {tracker.today.trades_closed} closed | ${tracker.today.pnl:+,.2f}")
            print(f"      Long: {tracker.today.long_trades} | ${tracker.today.long_pnl:+,.2f}")
            print(f"      Short: {tracker.today.short_trades} | ${tracker.today.short_pnl:+,.2f}")
            print(f"    Open: {len(tracker.open_trades)}")
            for t in tracker.open_trades:
                print(f"      #{t.id} ({t.direction}): ${t.entry_price:{cfg.price_fmt}} | {t.bars_held}s held")
        return

    bot.run_databento()


if __name__ == "__main__":
    main()
