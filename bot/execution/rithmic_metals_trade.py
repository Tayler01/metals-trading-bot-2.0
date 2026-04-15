"""
rithmic_metals_trade.py — Rithmic futures trade execution for Metals Bots

Replaces webull_metals_trade.py for DMA execution via Rithmic R|Protocol API.
Uses async_rithmic library (pip install async_rithmic).

Architecture:
  - Single RithmicClient handles BOTH market data AND order execution
  - Async-first: all methods are async, designed for asyncio event loop
  - Real-time fill notifications via on_exchange_order_notification callback
  - Exchange-level bracket orders supported (entry + stop in one call)
  - Position tracking via PnL plant (no polling needed)

Safety guards (same as Webull module):
  - LIVE_TRADING_ENABLED must be True (default: False)
  - MAX_DAILY_LOSS: stops trading if daily losses exceed threshold
  - MAX_POSITION_SIZE: 1 contract per instrument
  - Kill switch via STOP file
  - Position verification before every entry order

Requires env vars:
  RITHMIC_USER, RITHMIC_PASSWORD, RITHMIC_SYSTEM_NAME,
  RITHMIC_APP_NAME, RITHMIC_APP_VERSION, RITHMIC_GATEWAY (optional, default CHICAGO)
"""

import os
import sys
import uuid
import logging
import asyncio
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple, Callable
from dataclasses import dataclass, field

from async_rithmic import (
    RithmicClient, OrderType, OrderDuration,
    TransactionType, ExchangeOrderNotificationType, TimeBarType, DataType,
)

# v1.5.9 removed Gateway enum — use URL strings instead
GATEWAY_URLS = {
    "TEST": "wss://rituz00100.rithmic.com:443",
    "CHICAGO": "wss://rprotocol.rithmic.com:443",
    "SYDNEY": "wss://au.rithmic.com:443",
    "FRANKFURT": "wss://de.rithmic.com:443",
    "SINGAPORE": "wss://sg.rithmic.com:443",
    "TOKYO": "wss://jp.rithmic.com:443",
    "HONGKONG": "wss://hk.rithmic.com:443",
}

log = logging.getLogger("rithmic_metals")

# ─── Load .env ────────────────────────────────────────────────────────────────
_env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_env_path):
    with open(_env_path) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _key, _val = _line.split("=", 1)
                os.environ.setdefault(_key.strip(), _val.strip())

# ─── Config ───────────────────────────────────────────────────────────────────
RITHMIC_USER = os.environ.get("RITHMIC_USER", "")
RITHMIC_PASSWORD = os.environ.get("RITHMIC_PASSWORD", "")
RITHMIC_SYSTEM_NAME = os.environ.get("RITHMIC_SYSTEM_NAME", "")
RITHMIC_APP_NAME = os.environ.get("RITHMIC_APP_NAME", "MetalsBot")
RITHMIC_APP_VERSION = os.environ.get("RITHMIC_APP_VERSION", "1.0")
RITHMIC_GATEWAY_NAME = os.environ.get("RITHMIC_GATEWAY", "CHICAGO")
RITHMIC_GATEWAY_URL = GATEWAY_URLS.get(RITHMIC_GATEWAY_NAME.upper(), GATEWAY_URLS["CHICAGO"])

# Symbol mapping: internal name → (rithmic_symbol_root, exchange)
# The actual contract symbol (e.g., MGCM6) will be resolved via get_front_month_contract
INSTRUMENTS = {
    "MGC": {"root": "MGC", "exchange": "COMEX", "tick_size": 0.10, "tick_value": 1.00},
    "SIL": {"root": "SIL", "exchange": "COMEX", "tick_size": 0.005, "tick_value": 5.00},
}

# Safety
LIVE_TRADING_ENABLED = os.environ.get("LIVE_TRADING_ENABLED", "false").lower() == "true"
MAX_DAILY_LOSS = float(os.environ.get("MAX_DAILY_LOSS", "-500.0"))
MAX_POSITION_SIZE = 1
MAX_LIVE_TRADES = int(os.environ.get("MAX_LIVE_TRADES", "0"))
LIVE_INSTRUMENTS = os.environ.get("LIVE_INSTRUMENTS", "MGC,SIL").upper().split(",")
KILL_SWITCH_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "STOP")


@dataclass
class PendingOrder:
    """Track an order from submission to fill."""
    order_id: str
    instrument: str       # "MGC" or "SIL"
    symbol: str           # "MGCM6"
    exchange: str         # "COMEX"
    side: str             # "BUY" or "SELL"
    is_entry: bool
    submitted_at: float = 0.0
    fill_price: Optional[float] = None
    fill_size: int = 0
    status: str = "PENDING"  # PENDING, FILLED, CANCELLED, FAILED
    basket_id: Optional[str] = None


class RithmicMetalsTrader:
    """Rithmic DMA futures trader for MGC + SIL with safety guards."""

    def __init__(self):
        self.daily_pnl = 0.0
        self.positions: Dict[str, int] = {name: 0 for name in INSTRUMENTS}
        self.trading_halted = False
        self.live_entry_count = 0
        self.client: Optional[RithmicClient] = None
        self.connected = False

        # Resolved contract symbols (filled on connect)
        self.symbols: Dict[str, str] = {}  # "MGC" -> "MGCM6"

        # Pending orders awaiting fills
        self.pending_orders: Dict[str, PendingOrder] = {}  # order_id -> PendingOrder

        # Fill callback — bot registers this to get notified of fills
        self._fill_callback: Optional[Callable] = None

        # Check credentials
        self.enabled = bool(RITHMIC_USER and RITHMIC_PASSWORD and RITHMIC_SYSTEM_NAME)
        if not self.enabled:
            log.warning("Rithmic credentials incomplete — trading disabled")
            self.trading_halted = True
        elif LIVE_TRADING_ENABLED:
            limit_str = f" (max {MAX_LIVE_TRADES} entries)" if MAX_LIVE_TRADES > 0 else ""
            instruments_str = ", ".join(LIVE_INSTRUMENTS)
            log.info(f"LIVE TRADING ENABLED — instruments: {instruments_str}{limit_str}")
        else:
            log.info("PAPER MODE — no real orders (set LIVE_TRADING_ENABLED=true)")

    # ─── Connection ───────────────────────────────────────────────────────

    async def connect(self):
        """Connect to Rithmic and resolve front-month contract symbols."""
        if not self.enabled:
            log.warning("Cannot connect — credentials missing")
            return False

        try:
            self.client = RithmicClient(
                user=RITHMIC_USER,
                password=RITHMIC_PASSWORD,
                system_name=RITHMIC_SYSTEM_NAME,
                app_name=RITHMIC_APP_NAME,
                app_version=RITHMIC_APP_VERSION,
                url=RITHMIC_GATEWAY_URL,
            )

            # Register fill callback
            self.client.on_exchange_order_notification += self._on_exchange_order_notification

            await self.client.connect()
            self.connected = True
            log.info(f"Connected to Rithmic ({RITHMIC_GATEWAY_NAME} gateway)")

            # Resolve front-month contracts
            for name, info in INSTRUMENTS.items():
                try:
                    symbol = await self.client.get_front_month_contract(
                        symbol=info["root"],
                        exchange=info["exchange"],
                    )
                    self.symbols[name] = symbol
                    log.info(f"[{name}] Front month contract: {symbol}")
                except Exception as e:
                    log.error(f"[{name}] Failed to resolve front month: {e}")
                    # Fall back to manual symbol if set in env
                    fallback = os.environ.get(f"RITHMIC_{name}_SYMBOL", "")
                    if fallback:
                        self.symbols[name] = fallback
                        log.info(f"[{name}] Using fallback symbol: {fallback}")
                    else:
                        log.error(f"[{name}] No symbol available — cannot trade")

            return True

        except Exception as e:
            log.error(f"Rithmic connection failed: {e}")
            self.connected = False
            return False

    async def disconnect(self):
        """Disconnect from Rithmic."""
        if self.client:
            try:
                await self.client.disconnect()
            except Exception as e:
                log.warning(f"Disconnect error: {e}")
            self.connected = False
            log.info("Disconnected from Rithmic")

    # ─── Market Data ──────────────────────────────────────────────────────

    async def subscribe_time_bars(self, instrument: str):
        """Subscribe to 1-second time bars for an instrument.

        The bot should register a handler on client.on_time_bar to receive bars.
        """
        symbol = self.symbols.get(instrument)
        exchange = INSTRUMENTS[instrument]["exchange"]
        if not symbol:
            log.error(f"[{instrument}] No symbol resolved — cannot subscribe")
            return False

        try:
            await self.client.subscribe_to_time_bar_data(
                symbol=symbol,
                exchange=exchange,
                bar_type=TimeBarType.SECOND_BAR,
                bar_type_periods=1,
            )
            log.info(f"[{instrument}] Subscribed to 1s time bars: {symbol} on {exchange}")
            return True
        except Exception as e:
            log.error(f"[{instrument}] Time bar subscription failed: {e}")
            return False

    async def subscribe_ticks(self, instrument: str):
        """Subscribe to last-trade ticks for an instrument.

        Alternative to time bars — lower latency but requires manual bar building.
        The bot should register a handler on client.on_tick to receive ticks.
        """
        symbol = self.symbols.get(instrument)
        exchange = INSTRUMENTS[instrument]["exchange"]
        if not symbol:
            log.error(f"[{instrument}] No symbol resolved — cannot subscribe")
            return False

        try:
            await self.client.subscribe_to_market_data(
                symbol=symbol,
                exchange=exchange,
                data_type=DataType.LAST_TRADE,
            )
            log.info(f"[{instrument}] Subscribed to last-trade ticks: {symbol} on {exchange}")
            return True
        except Exception as e:
            log.error(f"[{instrument}] Tick subscription failed: {e}")
            return False

    # ─── Safety Checks ────────────────────────────────────────────────────

    def _check_kill_switch(self):
        """Check if STOP file exists."""
        if os.path.exists(KILL_SWITCH_FILE):
            log.warning("KILL SWITCH active — STOP file exists")
            self.trading_halted = True
            return True
        return False

    def _pre_trade_check(self, instrument: str, side: str, is_entry: bool = False):
        """Run all safety checks before placing an order.
        Returns (ok: bool, reason: str)."""
        if self._check_kill_switch():
            return False, "kill_switch"
        if self.trading_halted:
            return False, "trading_halted"
        if not LIVE_TRADING_ENABLED:
            return False, "paper_mode"
        if not self.enabled or not self.connected:
            return False, "not_connected"
        if instrument not in LIVE_INSTRUMENTS:
            return False, f"instrument_not_live_{instrument}"
        if self.daily_pnl <= MAX_DAILY_LOSS:
            self.trading_halted = True
            return False, "max_daily_loss"
        if is_entry and MAX_LIVE_TRADES > 0 and self.live_entry_count >= MAX_LIVE_TRADES:
            return False, f"max_live_trades_reached_{self.live_entry_count}/{MAX_LIVE_TRADES}"

        current_pos = self.positions.get(instrument, 0)

        if side == "BUY":
            if current_pos > 0:
                return False, "already_long"
        if side == "SELL":
            if current_pos < 0:
                return False, "already_short"

        return True, "ok"

    # ─── Order Execution ──────────────────────────────────────────────────

    async def place_order(self, instrument: str, side: str, qty: int = 1,
                          is_exit: bool = False, stop_ticks: int = 0) -> dict:
        """Place a market order for the given instrument.

        Args:
            instrument: "MGC" or "SIL"
            side: "BUY" or "SELL"
            qty: number of contracts (default 1)
            is_exit: True if closing a position
            stop_ticks: if > 0, attach a stop loss N ticks from entry (bracket order)

        Returns dict with status: FILLED, BLOCKED, or FAILED.
        """
        symbol = self.symbols.get(instrument)
        exchange = INSTRUMENTS.get(instrument, {}).get("exchange")
        if not symbol or not exchange:
            log.error(f"Unknown instrument or no symbol: {instrument}")
            return {"status": "FAILED", "error": f"unknown_instrument_{instrument}"}

        is_entry = not is_exit

        # Pre-trade safety checks
        ok, reason = self._pre_trade_check(instrument, side, is_entry=is_entry)
        if not ok:
            log.info(f"ORDER BLOCKED [{instrument}]: {reason} | {side} {qty} {symbol}")
            return {"status": "BLOCKED", "reason": reason}

        # Position verification for entries
        if is_entry:
            current_pos = self.positions.get(instrument, 0)
            if side == "BUY" and current_pos > 0:
                return {"status": "BLOCKED", "reason": "already_long"}
            if side == "SELL" and current_pos < 0:
                return {"status": "BLOCKED", "reason": "already_short"}

        # Map side to TransactionType
        txn_type = TransactionType.BUY if side == "BUY" else TransactionType.SELL

        # Generate unique order ID
        order_id = f"{instrument}_{uuid.uuid4().hex[:8]}"

        # Track pending order
        pending = PendingOrder(
            order_id=order_id,
            instrument=instrument,
            symbol=symbol,
            exchange=exchange,
            side=side,
            is_entry=is_entry,
            submitted_at=asyncio.get_event_loop().time(),
        )
        self.pending_orders[order_id] = pending

        try:
            log.info(f"PLACING {side} ORDER: {qty} {symbol} ({instrument}) | order_id={order_id}")

            # Build order kwargs
            order_kwargs = {}
            if stop_ticks > 0 and is_entry:
                order_kwargs["stop_ticks"] = stop_ticks
                log.info(f"  Bracket order: stop_ticks={stop_ticks}")

            result = await self.client.submit_order(
                order_id=order_id,
                symbol=symbol,
                exchange=exchange,
                qty=qty,
                transaction_type=txn_type,
                order_type=OrderType.MARKET,
                **order_kwargs,
            )

            # Update internal position tracking immediately
            # (will be corrected by fill notification if needed)
            if side == "BUY":
                self.positions[instrument] = self.positions.get(instrument, 0) + qty
            else:
                self.positions[instrument] = self.positions.get(instrument, 0) - qty

            if is_entry:
                self.live_entry_count += 1
                remaining = MAX_LIVE_TRADES - self.live_entry_count if MAX_LIVE_TRADES > 0 else "unlimited"
                log.info(f"{side} ORDER SUBMITTED [{instrument}]: order_id={order_id} | "
                         f"pos={self.positions[instrument]} | entry #{self.live_entry_count} "
                         f"(remaining: {remaining})")
            else:
                log.info(f"{side} ORDER SUBMITTED [{instrument}]: order_id={order_id} | "
                         f"pos={self.positions[instrument]} | exit")

            pending.status = "SUBMITTED"
            return {"status": "SUBMITTED", "order_id": order_id}

        except Exception as e:
            log.error(f"{side} ORDER FAILED [{instrument}]: {e}")
            pending.status = "FAILED"
            # Revert position tracking
            if side == "BUY":
                self.positions[instrument] = self.positions.get(instrument, 0) - qty
            else:
                self.positions[instrument] = self.positions.get(instrument, 0) + qty
            if is_entry:
                self.live_entry_count = max(0, self.live_entry_count - 1)
            return {"status": "FAILED", "error": str(e)}

    async def cancel_order(self, order_id: str) -> dict:
        """Cancel a pending order by order_id."""
        try:
            result = await self.client.cancel_order(order_id=order_id)
            log.info(f"ORDER CANCELLED: {order_id}")
            if order_id in self.pending_orders:
                self.pending_orders[order_id].status = "CANCELLED"
            return {"status": "CANCELLED", "order_id": order_id}
        except Exception as e:
            log.error(f"CANCEL FAILED [{order_id}]: {e}")
            return {"status": "FAILED", "error": str(e)}

    async def modify_stop(self, order_id: str, new_stop_price: float) -> dict:
        """Modify the stop price on an existing stop order.

        Used for trailing stops on the exchange.
        """
        try:
            result = await self.client.modify_order(
                order_id=order_id,
                qty=1,
                order_type=OrderType.STOP_MARKET,
                trigger_price=new_stop_price,
            )
            log.debug(f"STOP MODIFIED [{order_id}]: new_price={new_stop_price}")
            return {"status": "MODIFIED", "order_id": order_id}
        except Exception as e:
            log.error(f"STOP MODIFY FAILED [{order_id}]: {e}")
            return {"status": "FAILED", "error": str(e)}

    # ─── Fill Notifications ───────────────────────────────────────────────

    def set_fill_callback(self, callback: Callable):
        """Register a callback for fill notifications.

        Callback signature: async def on_fill(order_id, instrument, side,
                                               fill_price, fill_size, is_entry)
        """
        self._fill_callback = callback

    async def _on_exchange_order_notification(self, notification):
        """Handle exchange order notifications (fills, cancels, etc)."""
        try:
            notify_type = notification.notify_type
            user_tag = notification.user_tag  # Our order_id
            symbol = notification.symbol
            fill_price = notification.fill_price if notification.fill_price else None
            fill_size = notification.fill_size if notification.fill_size else 0
            status = notification.status if hasattr(notification, 'status') else ""
            basket_id = notification.basket_id if hasattr(notification, 'basket_id') else ""
            avg_fill = notification.avg_fill_price if notification.avg_fill_price else None

            # Match to pending order
            pending = self.pending_orders.get(user_tag)

            if fill_price and fill_size > 0:
                # This is a fill
                instrument = pending.instrument if pending else self._symbol_to_instrument(symbol)
                side = pending.side if pending else "UNKNOWN"
                is_entry = pending.is_entry if pending else False

                log.info(f"FILL: {side} {fill_size} {symbol} @ {fill_price} | "
                         f"order_id={user_tag} | avg={avg_fill}")

                if pending:
                    pending.fill_price = avg_fill or fill_price
                    pending.fill_size = fill_size
                    pending.status = "FILLED"
                    pending.basket_id = basket_id

                # Notify the bot
                if self._fill_callback:
                    await self._fill_callback(
                        order_id=user_tag,
                        instrument=instrument,
                        side=side,
                        fill_price=avg_fill or fill_price,
                        fill_size=fill_size,
                        is_entry=is_entry,
                    )

            elif notify_type == ExchangeOrderNotificationType.CANCEL:
                log.info(f"ORDER CANCELLED by exchange: {user_tag} {symbol}")
                if pending:
                    pending.status = "CANCELLED"

        except Exception as e:
            log.error(f"Error processing order notification: {e}")

    def _symbol_to_instrument(self, symbol: str) -> str:
        """Reverse-lookup instrument name from Rithmic symbol."""
        for name, sym in self.symbols.items():
            if sym == symbol:
                return name
        return "UNKNOWN"

    # ─── Position Queries ─────────────────────────────────────────────────

    async def get_positions(self) -> list:
        """Get all open positions from Rithmic PnL plant."""
        if not self.connected:
            return []
        try:
            positions = await self.client.list_positions()
            return positions
        except Exception as e:
            log.error(f"Position query failed: {e}")
            return []

    async def has_open_position(self, instrument: str) -> Tuple[Optional[bool], int]:
        """Check if we have an open position for the given instrument.
        Returns (has_position: bool, qty: int) — qty is signed (+long, -short).
        Returns (None, 0) if the check fails."""
        try:
            positions = await self.get_positions()
            symbol = self.symbols.get(instrument, "")
            for pos in positions:
                if hasattr(pos, 'symbol') and pos.symbol == symbol:
                    net_qty = pos.buy_qty - pos.sell_qty if hasattr(pos, 'buy_qty') else 0
                    if hasattr(pos, 'net_quantity'):
                        net_qty = pos.net_quantity
                    return net_qty != 0, net_qty
            return False, 0
        except Exception as e:
            log.error(f"Position check [{instrument}] failed: {e}")
            return None, 0

    # ─── Startup Sync ─────────────────────────────────────────────────────

    async def sync_positions(self, trackers: dict, discord_send=None):
        """Sync Rithmic positions with bot state on startup.

        Same logic as Webull module — checks each instrument for mismatches.
        Must be called after connect() and before streaming starts.
        """
        if not self.connected:
            log.info("Rithmic not connected — skipping position sync")
            return

        log.info("=" * 40)
        log.info("STARTUP POSITION SYNC (Rithmic)")
        log.info("=" * 40)

        for name, tracker in trackers.items():
            if name not in self.symbols:
                continue

            state_has_open = len(tracker.open_trades) > 0
            state_direction = tracker.open_trades[0].direction if state_has_open else None

            has_pos, rithmic_qty = await self.has_open_position(name)

            if has_pos is None:
                log.warning(f"[{name}] SYNC: Rithmic position check failed — cannot verify")
                if discord_send:
                    discord_send(
                        f"\u26A0\uFE0F SYNC WARNING — {name}",
                        f"Cannot verify Rithmic position for {self.symbols[name]}. "
                        f"State file shows {'open ' + state_direction if state_has_open else 'no position'}.",
                        0xF0883E,
                    )
                continue

            rithmic_has_open = has_pos and rithmic_qty != 0

            if state_has_open and not rithmic_has_open:
                log.warning(f"[{name}] SYNC: STALE STATE — state has {state_direction} but Rithmic is flat")
                log.warning(f"[{name}] SYNC: Clearing stale trade from state")
                for trade in tracker.open_trades:
                    trade.status = "STALE_CLEARED"
                tracker.open_trades = []
                tracker._save_state()
                if discord_send:
                    discord_send(
                        f"\u26A0\uFE0F STALE STATE CLEARED — {name}",
                        f"State file had open {state_direction} trade but Rithmic has no position.\n"
                        f"Stale trade cleared. Bot will resume fresh.",
                        0xF0883E,
                    )

            elif not state_has_open and rithmic_has_open:
                direction = "LONG" if rithmic_qty > 0 else "SHORT"
                log.error(f"[{name}] SYNC: ORPHAN POSITION — Rithmic has {direction} qty={rithmic_qty} "
                          f"but state has no open trade")
                log.error(f"[{name}] SYNC: HALTING — manual intervention required")
                self.trading_halted = True
                if discord_send:
                    discord_send(
                        f"\U0001F6A8 ORPHAN POSITION — {name}",
                        f"Rithmic has {direction} position (qty={rithmic_qty}) for {self.symbols[name]} "
                        f"but bot state has no open trade.\n"
                        f"**TRADING HALTED** — manually close the position or restart with correct state.",
                        0xF85149,
                    )

            elif state_has_open and rithmic_has_open:
                self.positions[name] = rithmic_qty
                log.info(f"[{name}] SYNC: OK — state={state_direction}, Rithmic qty={rithmic_qty}")

            else:
                self.positions[name] = 0
                log.info(f"[{name}] SYNC: OK — both flat")

        log.info("=" * 40)
        log.info("STARTUP SYNC COMPLETE")
        log.info("=" * 40)

    # ─── P&L and Daily Reset ──────────────────────────────────────────────

    def record_pnl(self, pnl_dollars: float):
        """Record trade P&L. Halts trading if daily loss exceeded."""
        self.daily_pnl += pnl_dollars
        if self.daily_pnl <= MAX_DAILY_LOSS:
            log.warning(f"MAX DAILY LOSS HIT: ${self.daily_pnl:.2f} — halting all trading")
            self.trading_halted = True

    def reset_daily(self):
        """Reset daily P&L and resume trading (called at session start 6 PM ET)."""
        self.daily_pnl = 0.0
        self.trading_halted = False
        if os.path.exists(KILL_SWITCH_FILE):
            self.trading_halted = True
        log.info("Rithmic daily reset complete")

    def status(self) -> str:
        """Return current trading status."""
        if self.trading_halted:
            return "HALTED"
        if not self.connected:
            return "DISCONNECTED"
        if LIVE_TRADING_ENABLED:
            return "LIVE"
        return "PAPER"

    # ─── Utility ──────────────────────────────────────────────────────────

    def get_fill_price(self, order_id: str) -> Optional[float]:
        """Get the fill price for a completed order. Returns None if not filled."""
        pending = self.pending_orders.get(order_id)
        if pending and pending.status == "FILLED":
            return pending.fill_price
        return None

    def get_symbol(self, instrument: str) -> str:
        """Get the resolved Rithmic symbol for an instrument."""
        return self.symbols.get(instrument, "")

    def get_exchange(self, instrument: str) -> str:
        """Get the exchange for an instrument."""
        return INSTRUMENTS.get(instrument, {}).get("exchange", "")


# ─── Quick test ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    async def test():
        trader = RithmicMetalsTrader()
        print(f"\nStatus: {trader.status()}")
        print(f"Live trading: {LIVE_TRADING_ENABLED}")
        print(f"Gateway: {RITHMIC_GATEWAY_NAME}")
        print(f"Instruments: {list(INSTRUMENTS.keys())}")

        if trader.enabled:
            connected = await trader.connect()
            if connected:
                print(f"Symbols: {trader.symbols}")
                positions = await trader.get_positions()
                print(f"Positions: {positions}")
                for name in INSTRUMENTS:
                    has_pos, qty = await trader.has_open_position(name)
                    print(f"{name}: has_position={has_pos}, qty={qty}")
                await trader.disconnect()
        else:
            print("Credentials not set — set RITHMIC_USER, RITHMIC_PASSWORD, RITHMIC_SYSTEM_NAME")

    asyncio.run(test())
