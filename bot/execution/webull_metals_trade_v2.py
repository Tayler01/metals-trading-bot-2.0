"""
webull_metals_trade_v2.py — Webull V2 execution layer for Metals Bot

Uses LIMIT orders for entries and take-profit exits to eliminate slippage.
Uses gRPC trade event streaming for instant fill notifications.
Uses MARKET orders only for stop-loss exits (safety).

V1 Problem: Market orders on both entry and exit caused ~$13/trade slippage,
wiping out the $12.82 average winner. Strategy profitable on paper, lost money live.

V2 Solution:
  - LIMIT BUY/SELL at signal price for entries → $0 entry slippage (or no fill)
  - LIMIT take-profit at fill +/- 15t → $0 exit slippage on winners
  - gRPC streaming for instant fill detection (<100ms vs 3-9s polling)
  - MARKET orders only for stop-loss exits (must fill for safety)

Order Flow:
  1. Signal → LIMIT entry at candle close → wait up to 9s (check every 1s)
  2. If filled → place LIMIT take-profit at fill +/- 15t
  3. If not filled in 9s → cancel entry → skip trade
  4. gRPC pushes FINAL_FILLED on take-profit → trade complete, $0 slippage
  5. If stop hit first → cancel take-profit → MARKET exit

Architecture:
  - Raw REST API for order placement (proven for futures, SDK is stock-only)
  - Webull Python SDK EventsClient for gRPC trade event streaming
  - Background thread for gRPC stream
  - threading.Queue for event passing to main loop
  - All safety guards from v1 carried forward
"""

import os
import sys
import time
import json
import uuid
import hmac
import hashlib
import base64
import logging
import threading
import urllib.parse
import requests
from queue import Queue, Empty
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple

log = logging.getLogger("webull_metals_v2")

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
APP_KEY = os.environ.get("WEBULL_APP_KEY", "")
APP_SECRET = os.environ.get("WEBULL_APP_SECRET", "")
ACCESS_TOKEN = os.environ.get("WEBULL_ACCESS_TOKEN", "")
ACCOUNT_ID = os.environ.get("WEBULL_ACCOUNT_ID", "")

HOST = "api.webull.com"
BASE_URL = f"https://{HOST}"

SYMBOLS = {
    "MGC": "MGCM6",
    "SIL": "SILK6",
}

# Safety
LIVE_TRADING_ENABLED = os.environ.get("LIVE_TRADING_ENABLED", "false").lower() == "true"
MAX_DAILY_LOSS = float(os.environ.get("MAX_DAILY_LOSS", "-500"))
MAX_POSITION_SIZE = 1
MAX_LIVE_TRADES = int(os.environ.get("MAX_LIVE_TRADES", "0"))
LIVE_INSTRUMENTS = os.environ.get("LIVE_INSTRUMENTS", "MGC,SIL").upper().split(",")
KILL_SWITCH_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "STOP")

# Entry timeout
ENTRY_TIMEOUT_SECONDS = 9
ENTRY_CHECK_INTERVAL = 1  # Check for fill every 1 second


# ─── Trade State Machine ─────────────────────────────────────────────────────
ENTRY_PENDING = "ENTRY_PENDING"
ENTRY_FILLED = "ENTRY_FILLED"
TP_PENDING = "TP_PENDING"
TP_FILLED = "TP_FILLED"
STOP_EXIT = "STOP_EXIT"
CANCELLED = "CANCELLED"


class OrderState:
    """Tracks the state of an active order pair (entry + take-profit)."""
    def __init__(self, instrument: str, direction: str, entry_order_id: str, entry_price: float):
        self.instrument = instrument
        self.direction = direction
        self.entry_order_id = entry_order_id
        self.entry_price = entry_price
        self.entry_fill_price: Optional[float] = None
        self.tp_order_id: Optional[str] = None
        self.tp_price: Optional[float] = None
        self.state = ENTRY_PENDING
        self.created_at = time.time()


class WebullMetalsTraderV2:
    """Webull V2 trader with limit orders and gRPC event streaming."""

    def __init__(self):
        self.daily_pnl = 0.0
        self.positions: Dict[str, int] = {name: 0 for name in SYMBOLS}
        self.trading_halted = False
        self.live_entry_count = 0
        self.enabled = bool(APP_KEY and APP_SECRET and ACCESS_TOKEN and ACCOUNT_ID)

        # gRPC event queue — events pushed from background thread
        self.event_queue: Queue = Queue()

        # Active orders — keyed by client_order_id
        self.active_orders: Dict[str, OrderState] = {}
        # Per-instrument active order
        self.instrument_order: Dict[str, Optional[OrderState]] = {name: None for name in SYMBOLS}

        # gRPC connected flag
        self.grpc_connected = False

        if not self.enabled:
            log.warning("Webull credentials incomplete — trading disabled")
            self.trading_halted = True
        elif LIVE_TRADING_ENABLED:
            limit_str = f" (max {MAX_LIVE_TRADES} entries)" if MAX_LIVE_TRADES > 0 else ""
            instruments_str = ", ".join(LIVE_INSTRUMENTS)
            log.info(f"V2 LIVE TRADING — limit orders + gRPC events | instruments: {instruments_str}{limit_str}")
        else:
            log.info("V2 PAPER MODE — no real orders")

    # ─── gRPC Trade Event Streaming ──────────────────────────────────────

    def start_event_stream(self):
        """Start gRPC trade event listener in background thread."""
        if not self.enabled:
            log.info("Webull not enabled — skipping gRPC stream")
            return

        try:
            from webullsdktradeeventscore.events_client import EventsClient
            from webullsdktrade.events.types import EVENT_TYPE_ORDER, ORDER_STATUS_CHANGED
        except ImportError:
            log.error("Webull SDK not installed — gRPC events unavailable")
            return

        def on_connect(client, payload, raw):
            self.grpc_connected = True
            log.info(f"gRPC trade events CONNECTED: {payload}")

        def on_events(event_type, subscribe_type, payload, raw):
            if event_type == EVENT_TYPE_ORDER and subscribe_type == ORDER_STATUS_CHANGED:
                # Push to queue for main loop to process
                self.event_queue.put(payload)
                log.debug(f"gRPC EVENT: {payload.get('order_status', '?')} | "
                          f"order={payload.get('client_order_id', '?')}")

        def run_stream():
            events_client = EventsClient(APP_KEY, APP_SECRET, "us")
            events_client.enable_logger()
            events_client.on_connect = on_connect
            events_client.on_events_message = on_events
            try:
                events_client.do_subscribe([ACCOUNT_ID])
            except Exception as e:
                log.error(f"gRPC stream error: {e}")
                self.grpc_connected = False

        thread = threading.Thread(target=run_stream, daemon=True)
        thread.start()
        log.info("gRPC trade event stream starting...")

        # Wait for connection (up to 5 seconds)
        for _ in range(5):
            time.sleep(1)
            if self.grpc_connected:
                log.info("gRPC connected successfully")
                return
        log.warning("gRPC connection timeout — events may be delayed")

    def check_events(self) -> list:
        """Check the event queue for fill notifications. Non-blocking.
        Returns list of processed events."""
        processed = []
        while True:
            try:
                payload = self.event_queue.get_nowait()
                self._process_event(payload)
                processed.append(payload)
            except Empty:
                break
        return processed

    def _process_event(self, payload):
        """Process a trade event from the gRPC stream."""
        order_id = payload.get("client_order_id", "")
        status = payload.get("order_status", "")

        log.info(f"TRADE EVENT: order={order_id} status={status} | "
                 f"full payload: {json.dumps(payload, default=str)[:500]}")

        if order_id not in self.active_orders:
            return

        order_state = self.active_orders[order_id]

        if status in ("FILLED", "FINAL_FILLED", "5"):
            if order_state.state == ENTRY_PENDING:
                # Entry filled — read fill price
                fill_price = self._extract_fill_price(payload)
                if fill_price:
                    order_state.entry_fill_price = fill_price
                    order_state.state = ENTRY_FILLED
                    log.info(f"[{order_state.instrument}] ENTRY FILLED via gRPC: "
                             f"${fill_price} (order {order_id})")
                else:
                    order_state.state = ENTRY_FILLED
                    log.warning(f"[{order_state.instrument}] ENTRY FILLED but no fill price in payload")

            elif order_state.state == TP_PENDING:
                # Take-profit filled!
                fill_price = self._extract_fill_price(payload)
                order_state.state = TP_FILLED
                log.info(f"[{order_state.instrument}] TAKE-PROFIT FILLED via gRPC: "
                         f"${fill_price} (order {order_id})")

        elif status in ("CANCELLED", "CANCEL_SUCCESS", "7"):
            log.info(f"[{order_state.instrument}] ORDER CANCELLED: {order_id}")
            if order_state.state == ENTRY_PENDING:
                order_state.state = CANCELLED

    def _extract_fill_price(self, payload) -> Optional[float]:
        """Extract fill price from event payload. Field name may vary."""
        for field in ["fill_price", "avg_price", "filled_price", "last_fill_price",
                       "avg_filled_price", "price", "filledPrice", "avgPrice"]:
            val = payload.get(field)
            if val:
                try:
                    return float(val)
                except (ValueError, TypeError):
                    continue
        return None

    # ─── REST API Signing (same as v1) ───────────────────────────────────

    def _sign_and_call(self, method, path, query_params=None, body=None):
        query_params = query_params or {}
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        nonce = uuid.uuid4().hex
        body_string = json.dumps(body, separators=(",", ":")) if body else None

        signing_headers = {
            "x-app-key": APP_KEY,
            "x-timestamp": timestamp,
            "x-signature-algorithm": "HMAC-SHA1",
            "x-signature-version": "1.0",
            "x-signature-nonce": nonce,
            "host": HOST,
        }

        all_params = {}
        all_params.update(query_params)
        all_params.update(signing_headers)
        str1 = "&".join(f"{k}={all_params[k]}" for k in sorted(all_params.keys()))

        if body_string:
            str2 = hashlib.md5(body_string.encode("utf-8")).hexdigest().upper()
            str3 = f"{path}&{str1}&{str2}"
        else:
            str3 = f"{path}&{str1}"

        encoded = urllib.parse.quote(str3, safe="")
        sig = base64.b64encode(
            hmac.new(f"{APP_SECRET}&".encode(), encoded.encode(), hashlib.sha1).digest()
        ).decode()

        headers = {
            "x-app-key": APP_KEY,
            "x-timestamp": timestamp,
            "x-signature": sig,
            "x-signature-algorithm": "HMAC-SHA1",
            "x-signature-version": "1.0",
            "x-signature-nonce": nonce,
            "x-version": "v2",
            "x-access-token": ACCESS_TOKEN,
        }

        url = f"{BASE_URL}{path}"
        try:
            if method.upper() == "GET":
                resp = requests.get(url, headers=headers, params=query_params, timeout=10)
            else:
                headers["Content-Type"] = "application/json"
                resp = requests.post(url, headers=headers, data=body_string, timeout=10)
            return resp
        except Exception as e:
            log.error(f"Webull API error: {e}")
            return None

    # ─── Safety Checks ────────────────────────────────────────────────────

    def _check_kill_switch(self):
        if os.path.exists(KILL_SWITCH_FILE):
            log.warning("KILL SWITCH active")
            self.trading_halted = True
            return True
        return False

    def _pre_entry_check(self, instrument: str):
        """Check if we can open a new entry."""
        if self._check_kill_switch():
            return False, "kill_switch"
        if self.trading_halted:
            return False, "trading_halted"
        if not LIVE_TRADING_ENABLED:
            return False, "paper_mode"
        if not self.enabled:
            return False, "credentials_missing"
        if instrument not in LIVE_INSTRUMENTS:
            return False, f"instrument_not_live_{instrument}"
        if self.daily_pnl <= MAX_DAILY_LOSS:
            self.trading_halted = True
            return False, "max_daily_loss"
        if MAX_LIVE_TRADES > 0 and self.live_entry_count >= MAX_LIVE_TRADES:
            return False, f"max_live_trades_{self.live_entry_count}/{MAX_LIVE_TRADES}"
        if self.instrument_order.get(instrument) is not None:
            return False, "order_already_active"
        return True, "ok"

    # ─── Order Placement ──────────────────────────────────────────────────

    def _place_order(self, symbol: str, side: str, order_type: str,
                     qty: int = 1, limit_price: float = None) -> dict:
        """Place an order via REST API. Returns {status, order_id, data/error}."""
        client_order_id = uuid.uuid4().hex[:20]

        order_body = {
            "combo_type": "NORMAL",
            "client_order_id": client_order_id,
            "symbol": symbol,
            "instrument_type": "FUTURES",
            "market": "US",
            "order_type": order_type,
            "quantity": str(qty),
            "side": side,
            "time_in_force": "DAY",
            "entrust_type": "QTY",
        }

        if limit_price is not None:
            order_body["limit_price"] = str(limit_price)

        body = {
            "account_id": ACCOUNT_ID,
            "new_orders": [order_body],
        }

        log.info(f"PLACING {order_type} {side}: {symbol} @ "
                 f"{'$' + str(limit_price) if limit_price else 'MARKET'} | "
                 f"id={client_order_id}")

        resp = self._sign_and_call("POST", "/openapi/trade/order/place", body=body)

        if resp and resp.status_code == 200:
            data = resp.json()
            log.info(f"ORDER ACCEPTED: {data}")
            return {"status": "ACCEPTED", "order_id": client_order_id, "data": data}
        elif resp and resp.status_code == 429:
            log.warning(f"RATE LIMITED — waiting 3s")
            time.sleep(3)
            resp2 = self._sign_and_call("POST", "/openapi/trade/order/place", body=body)
            if resp2 and resp2.status_code == 200:
                data = resp2.json()
                return {"status": "ACCEPTED", "order_id": client_order_id, "data": data}
            error = resp2.text[:300] if resp2 else "timeout"
            return {"status": "FAILED", "error": f"rate_limited_{error}"}
        else:
            error = resp.text[:300] if resp else "timeout"
            log.error(f"ORDER FAILED: {resp.status_code if resp else '?'} {error}")
            return {"status": "FAILED", "error": error}

    def cancel_order(self, client_order_id: str) -> dict:
        """Cancel a pending order."""
        body = {
            "account_id": ACCOUNT_ID,
            "client_order_id": client_order_id,
        }
        log.info(f"CANCELLING order: {client_order_id}")
        resp = self._sign_and_call("POST", "/openapi/trade/order/cancel", body=body)
        if resp and resp.status_code == 200:
            log.info(f"CANCEL ACCEPTED: {client_order_id}")
            return {"status": "CANCELLED"}
        error = resp.text[:300] if resp else "timeout"
        log.error(f"CANCEL FAILED: {error}")
        return {"status": "FAILED", "error": error}

    # ─── Entry with Limit Order ───────────────────────────────────────────

    def place_limit_entry(self, instrument: str, side: str, price: float,
                          tp_ticks: int = 15, tick_size: float = 0.10) -> dict:
        """Place a limit entry order and wait for fill.

        Args:
            instrument: "MGC" or "SIL"
            side: "BUY" (long entry) or "SELL" (short entry)
            price: limit price for entry
            tp_ticks: take-profit distance in ticks
            tick_size: instrument tick size

        Returns:
            {status: "FILLED", fill_price, tp_order_id} — entry filled, TP placed
            {status: "TIMEOUT"} — entry not filled in 9s, cancelled
            {status: "BLOCKED", reason} — pre-check failed
            {status: "FAILED", error} — API error
        """
        symbol = SYMBOLS.get(instrument)
        if not symbol:
            return {"status": "FAILED", "error": f"unknown_instrument_{instrument}"}

        ok, reason = self._pre_entry_check(instrument)
        if not ok:
            log.info(f"ENTRY BLOCKED [{instrument}]: {reason}")
            return {"status": "BLOCKED", "reason": reason}

        # Place limit entry
        result = self._place_order(symbol, side, "LIMIT", limit_price=price)
        if result["status"] != "ACCEPTED":
            return result

        order_id = result["order_id"]
        order_state = OrderState(instrument, side, order_id, price)
        self.active_orders[order_id] = order_state
        self.instrument_order[instrument] = order_state

        # Wait for fill — check gRPC queue every 1 second
        for second in range(ENTRY_TIMEOUT_SECONDS):
            time.sleep(ENTRY_CHECK_INTERVAL)
            self.check_events()

            if order_state.state == ENTRY_FILLED:
                fill_price = order_state.entry_fill_price or price
                log.info(f"[{instrument}] LIMIT ENTRY FILLED in {second + 1}s: "
                         f"${fill_price} (signal=${price}) | $0 entry slippage")

                # Option A: NO take-profit limit — trail handles exits
                tp_order_id = None
                tp_price = None
                if tp_ticks > 0:
                    # Place take-profit limit (only if explicitly requested)
                    if side == "BUY":
                        tp_price = fill_price + (tp_ticks * tick_size)
                        tp_side = "SELL"
                    else:
                        tp_price = fill_price - (tp_ticks * tick_size)
                        tp_side = "BUY"

                    tp_result = self._place_order(symbol, tp_side, "LIMIT", limit_price=tp_price)
                    if tp_result["status"] == "ACCEPTED":
                        order_state.tp_order_id = tp_result["order_id"]
                        order_state.tp_price = tp_price
                        order_state.state = TP_PENDING
                        self.active_orders[tp_result["order_id"]] = order_state
                        tp_order_id = tp_result["order_id"]
                        log.info(f"[{instrument}] TAKE-PROFIT placed: ${tp_price} ({tp_side})")
                else:
                    log.info(f"[{instrument}] No TP limit — trail stop handles exits")

                # Update position tracking
                if side == "BUY":
                    self.positions[instrument] = self.positions.get(instrument, 0) + 1
                else:
                    self.positions[instrument] = self.positions.get(instrument, 0) - 1
                self.live_entry_count += 1

                return {
                    "status": "FILLED",
                    "fill_price": fill_price,
                    "tp_order_id": tp_order_id,
                    "tp_price": tp_price,
                    "order_id": order_id,
                }

        # Timeout — cancel the entry
        log.warning(f"[{instrument}] ENTRY TIMEOUT ({ENTRY_TIMEOUT_SECONDS}s) — cancelling")
        self.cancel_order(order_id)
        del self.active_orders[order_id]
        self.instrument_order[instrument] = None
        return {"status": "TIMEOUT"}

    # ─── Exit on Stop Loss (Market Order) ─────────────────────────────────

    def place_market_stop(self, instrument: str, side: str) -> dict:
        """Place a market order for stop loss exit. Cancel any pending take-profit first.

        Args:
            instrument: "MGC" or "SIL"
            side: "SELL" (close long) or "BUY" (close short)
        """
        symbol = SYMBOLS.get(instrument)
        if not symbol:
            return {"status": "FAILED", "error": f"unknown_instrument_{instrument}"}

        if not LIVE_TRADING_ENABLED:
            return {"status": "BLOCKED", "reason": "paper_mode"}

        # Cancel take-profit limit if active
        order_state = self.instrument_order.get(instrument)
        if order_state and order_state.tp_order_id:
            log.info(f"[{instrument}] Cancelling take-profit before stop exit")
            self.cancel_order(order_state.tp_order_id)

        # Place market stop
        result = self._place_order(symbol, side, "MARKET")

        if result["status"] == "ACCEPTED":
            # Update position tracking
            if side == "BUY":
                self.positions[instrument] = self.positions.get(instrument, 0) + 1
            else:
                self.positions[instrument] = self.positions.get(instrument, 0) - 1

            # Clean up order state
            if order_state:
                order_state.state = STOP_EXIT
                for oid in [order_state.entry_order_id, order_state.tp_order_id]:
                    if oid and oid in self.active_orders:
                        del self.active_orders[oid]
                self.instrument_order[instrument] = None

            log.info(f"[{instrument}] STOP EXIT: {side} → ACCEPTED")
            return {"status": "FILLED", "order_id": result["order_id"]}
        else:
            log.error(f"[{instrument}] STOP EXIT FAILED: {result.get('error', '?')}")
            return result

    # ─── Check for Take-Profit Fills ──────────────────────────────────────

    def check_tp_fills(self) -> list:
        """Check if any take-profit orders filled via gRPC events.
        Returns list of (instrument, order_state) pairs that filled."""
        self.check_events()

        filled = []
        for instrument, order_state in self.instrument_order.items():
            if order_state and order_state.state == TP_FILLED:
                log.info(f"[{instrument}] TAKE-PROFIT CONFIRMED — $0 exit slippage")
                filled.append((instrument, order_state))

                # Update position tracking
                if order_state.direction == "BUY":
                    self.positions[instrument] = self.positions.get(instrument, 0) - 1
                else:
                    self.positions[instrument] = self.positions.get(instrument, 0) + 1

                # Clean up
                for oid in [order_state.entry_order_id, order_state.tp_order_id]:
                    if oid and oid in self.active_orders:
                        del self.active_orders[oid]
                self.instrument_order[instrument] = None

        return filled

    # ─── Position & Account ───────────────────────────────────────────────

    def get_positions(self):
        resp = self._sign_and_call("GET", "/account/positions",
                                   query_params={"account_id": ACCOUNT_ID})
        if resp and resp.status_code == 200:
            return resp.json()
        return None

    def has_open_position(self, symbol: str) -> Tuple[Optional[bool], int]:
        try:
            positions = self.get_positions()
            if not positions:
                return None, 0
            holdings = positions.get("holdings", [])
            for holding in holdings:
                items = holding.get("items", [holding])
                for item in items:
                    item_symbol = (item.get("symbol", "") or
                                   item.get("ticker", {}).get("symbol", "") or
                                   item.get("instrument", {}).get("symbol", ""))
                    if item_symbol == symbol:
                        qty = int(float(item.get("quantity", item.get("position", item.get("qty", 0)))))
                        return qty != 0, qty
            return False, 0
        except Exception as e:
            log.error(f"Position check [{symbol}] failed: {e}")
            return None, 0

    # ─── Startup Sync ─────────────────────────────────────────────────────

    def sync_positions(self, trackers: dict, discord_send=None):
        """Same as v1 — sync Webull positions with bot state on startup."""
        if not self.enabled:
            return

        log.info("=" * 40)
        log.info("V2 STARTUP POSITION SYNC")
        log.info("=" * 40)

        for name, tracker in trackers.items():
            symbol = SYMBOLS.get(name)
            if not symbol:
                continue

            state_has_open = len(tracker.open_trades) > 0
            state_direction = tracker.open_trades[0].direction if state_has_open else None
            has_pos, webull_qty = self.has_open_position(symbol)

            if has_pos is None:
                log.warning(f"[{name}] SYNC: position check failed")
                continue

            webull_has_open = has_pos and webull_qty != 0

            if state_has_open and not webull_has_open:
                log.warning(f"[{name}] SYNC: STALE — clearing state")
                for trade in tracker.open_trades:
                    trade.status = "STALE_CLEARED"
                tracker.open_trades = []
                tracker._save_state()
                if discord_send:
                    discord_send(f"\u26A0\uFE0F STALE STATE CLEARED — {name}",
                                 f"State had {state_direction} but Webull is flat.", 0xF0883E,
                                 instrument=name)
            elif not state_has_open and webull_has_open:
                direction = "LONG" if webull_qty > 0 else "SHORT"
                log.error(f"[{name}] SYNC: ORPHAN — halting")
                self.trading_halted = True
                if discord_send:
                    discord_send(f"\U0001F6A8 ORPHAN POSITION — {name}",
                                 f"Webull has {direction} qty={webull_qty} but bot is flat.\n"
                                 f"**TRADING HALTED**", 0xF85149, instrument=name)
            elif state_has_open and webull_has_open:
                self.positions[name] = webull_qty
                log.info(f"[{name}] SYNC: OK — both have position")
            else:
                self.positions[name] = 0
                log.info(f"[{name}] SYNC: OK — both flat")

        log.info("V2 STARTUP SYNC COMPLETE")

    # ─── P&L and Daily Reset ──────────────────────────────────────────────

    def record_pnl(self, pnl_dollars: float):
        self.daily_pnl += pnl_dollars
        if self.daily_pnl <= MAX_DAILY_LOSS:
            log.warning(f"MAX DAILY LOSS: ${self.daily_pnl:.2f} — halting")
            self.trading_halted = True

    def reset_daily(self):
        self.daily_pnl = 0.0
        self.trading_halted = False
        if os.path.exists(KILL_SWITCH_FILE):
            self.trading_halted = True
        log.info("V2 daily reset")

    def status(self) -> str:
        if self.trading_halted:
            return "HALTED"
        if LIVE_TRADING_ENABLED:
            return "LIVE"
        return "PAPER"


# ─── Quick test ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    trader = WebullMetalsTraderV2()
    print(f"\nStatus: {trader.status()}")
    print(f"gRPC available: {trader.enabled}")
    print(f"Symbols: {SYMBOLS}")

    if trader.enabled:
        print("Starting gRPC event stream...")
        trader.start_event_stream()
        time.sleep(3)
        print(f"gRPC connected: {trader.grpc_connected}")

        for name, symbol in SYMBOLS.items():
            has_pos, qty = trader.has_open_position(symbol)
            print(f"{name} ({symbol}): has_position={has_pos}, qty={qty}")
