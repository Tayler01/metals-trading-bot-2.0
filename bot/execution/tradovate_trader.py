"""
tradovate_trader.py — Tradovate execution layer for Metals Bot

DMA to CME with bracket orders (entry + stop + take profit in one call).
WebSocket for real-time order fill notifications.

Flow:
  1. Signal fires → POST /order/placeOrder (market entry)
     - Market entry
  2. After fill confirmed, place STOP at entry ± N ticks (stop loss)
  3. Optionally place LIMIT at entry ± N ticks (take profit)
  4. WebSocket pushes order fill events instantly
  5. Bot modifies stop via POST /order/modifyOrder at trail levels
  6. When stop or TP fills → WebSocket notifies → trade done

Auth:
  - Username/password + appId + cid + sec → access token (60 min expiry)
  - Proactive refresh at 45 min (before 60 min expiry)
  - Bearer token on all requests

Requirements:
  pip install requests websocket-client

Env vars:
  TRADOVATE_USERNAME, TRADOVATE_PASSWORD, TRADOVATE_APP_ID,
  TRADOVATE_CID, TRADOVATE_SEC, TRADOVATE_DEVICE_ID,
  TRADOVATE_LIVE (true/false — demo vs live)
"""

import os
import sys
import time
import json
import uuid
import random
import logging
import threading
import requests
import websocket
from queue import Queue, Empty
from datetime import datetime, timezone, timedelta
from typing import Dict, Optional, Tuple

log = logging.getLogger("tradovate")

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
TV_USERNAME = os.environ.get("TRADOVATE_USERNAME", "")
TV_PASSWORD = os.environ.get("TRADOVATE_PASSWORD", "")
TV_APP_ID = os.environ.get("TRADOVATE_APP_ID", "")
TV_CID = os.environ.get("TRADOVATE_CID", "")
TV_SEC = os.environ.get("TRADOVATE_SEC", "")
TV_DEVICE_ID = os.environ.get("TRADOVATE_DEVICE_ID", str(uuid.uuid4()))
TV_LIVE = os.environ.get("TRADOVATE_LIVE", "false").lower() == "true"

# URLs
if TV_LIVE:
    REST_URL = "https://live.tradovateapi.com/v1"
    WS_URL = "wss://live.tradovateapi.com/v1/websocket"
    ENV_LABEL = "LIVE"
else:
    REST_URL = "https://demo.tradovateapi.com/v1"
    WS_URL = "wss://demo.tradovateapi.com/v1/websocket"
    ENV_LABEL = "DEMO"

# Symbols
SYMBOLS = {
    "MGC": "MGCM6",
    "SIL": "SILK6",
}

# Safety
LIVE_TRADING_ENABLED = os.environ.get("LIVE_TRADING_ENABLED", "false").lower() == "true"
MAX_DAILY_LOSS = float(os.environ.get("MAX_DAILY_LOSS", "-500"))
MAX_LIVE_TRADES = int(os.environ.get("MAX_LIVE_TRADES", "0"))
LIVE_INSTRUMENTS = os.environ.get("LIVE_INSTRUMENTS", "MGC,SIL").upper().split(",")
KILL_SWITCH_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "STOP")

# Trail levels (trigger_ticks, stop_ticks_from_entry)
TRAIL_LEVELS = [
    (15, 13),
    (20, 16),
    (30, 25),
]

# ─── Audit fix: minimum REST spacing (item 17) ──────────────────────────────
MIN_REQUEST_INTERVAL_S = 0.15  # 150ms between REST calls = ~6.6 req/sec max


class ActiveTrade:
    """Tracks an active trade with bracket orders on the exchange."""
    def __init__(self, instrument: str, direction: str, fill_price: float,
                 entry_order_id: int, stop_order_id: int, tp_order_id: int,
                 stop_price: float, tp_price: float, tick_size: float):
        self.instrument = instrument
        self.direction = direction
        self.fill_price = fill_price
        self.entry_order_id = entry_order_id
        self.stop_order_id = stop_order_id
        self.tp_order_id = tp_order_id
        self.stop_price = stop_price
        self.tp_price = tp_price
        self.tick_size = tick_size
        self.highest_trail_level = -1


class TradovateTrader:
    """Tradovate DMA trader with bracket orders and WebSocket fills."""

    def __init__(self):
        self.access_token = None
        self.md_access_token = None  # audit item 19: store mdAccessToken
        self.token_expiry = None
        self.token_created_at = None    # audit item 19/34
        self.last_renew_at = None       # audit item 34
        self.next_renew_at = None       # audit item 34
        self.account_id = None
        self.account_spec = None
        self.user_id = None
        self.daily_pnl = 0.0
        self.positions: Dict[str, int] = {name: 0 for name in SYMBOLS}
        self.trading_halted = False
        self.live_entry_count = 0

        # Active trades
        self.active_trades: Dict[str, Optional[ActiveTrade]] = {name: None for name in SYMBOLS}

        # WebSocket event queue
        self.event_queue: Queue = Queue()
        self.ws_connected = False
        self.ws_authorized = False
        self.ws = None
        self._ws_lock = threading.Lock()          # audit item 9/44: prevent duplicate sockets
        self._ws_started = False                   # audit item 9/44
        self._ws_needs_reconnect = False           # flag for cross-thread reconnect
        self._contract_id_cache: Dict[str, int] = {}

        # Audit item 17: request throttle
        self._last_request_time = 0.0
        self._request_lock = threading.Lock()
        self._request_count_minute = 0
        self._request_count_hour = 0
        self._request_minute_start = time.time()
        self._request_hour_start = time.time()

        # Audit item 15/47: token refresh lock to prevent concurrent refreshes
        self._refresh_lock = threading.Lock()

        # Audit item 25: proactive token refresh timer
        self._refresh_timer = None

        self.enabled = bool(TV_USERNAME and TV_PASSWORD and TV_APP_ID)

        if not self.enabled:
            log.warning("[tradovate][init] Credentials incomplete — trading disabled")
            self.trading_halted = True
        else:
            log.info(f"[tradovate][init] env={ENV_LABEL} rest_url={REST_URL}")

    # ─── Structured logging helper (audit item 41) ───────────────────────

    def _log_op(self, level: str, component: str, action: str, endpoint: str = "",
                status_code: int = 0, ws_close_code: int = 0, retry_count: int = 0,
                extra: str = ""):
        """Audit item 41: structured log for every auth/renew/connect/REST/WS operation."""
        now = datetime.now(timezone.utc).isoformat()
        secs_until = ""
        if self.token_expiry:
            delta = (self.token_expiry - datetime.now(timezone.utc)).total_seconds()
            secs_until = f" token_expires_in={delta:.0f}s"
        parts = [
            f"ts={now}",
            f"env={ENV_LABEL}",
            f"component={component}",
            f"action={action}",
        ]
        if endpoint:
            parts.append(f"endpoint={endpoint}")
        if status_code:
            parts.append(f"status_code={status_code}")
        if ws_close_code:
            parts.append(f"ws_close_code={ws_close_code}")
        if retry_count:
            parts.append(f"retry={retry_count}")
        parts.append(f"ws_open={1 if self.ws_connected else 0}")
        if self.token_expiry:
            parts.append(f"token_expires_at={self.token_expiry.isoformat()}")
        if secs_until:
            parts.append(secs_until.strip())
        if extra:
            parts.append(extra)
        msg = " | ".join(parts)
        getattr(log, level, log.info)(msg)

    # ─── Request throttle (audit item 4/17) ──────────────────────────────

    def _throttle(self):
        """Enforce minimum spacing between REST requests."""
        with self._request_lock:
            now = time.time()
            # Count tracking (audit item 4)
            if now - self._request_minute_start >= 60:
                if self._request_count_minute > 50:
                    log.warning(f"[throttle] {self._request_count_minute} requests in last minute")
                self._request_count_minute = 0
                self._request_minute_start = now
            if now - self._request_hour_start >= 3600:
                log.info(f"[throttle] hourly request count: {self._request_count_hour}")
                self._request_count_hour = 0
                self._request_hour_start = now

            elapsed = now - self._last_request_time
            if elapsed < MIN_REQUEST_INTERVAL_S:
                time.sleep(MIN_REQUEST_INTERVAL_S - elapsed)
            self._last_request_time = time.time()
            self._request_count_minute += 1
            self._request_count_hour += 1

    # ─── Authentication ───────────────────────────────────────────────────

    def authenticate(self) -> bool:
        """Get access token from Tradovate."""
        self._throttle()
        endpoint = "/auth/accesstokenrequest"
        try:
            resp = requests.post(f"{REST_URL}{endpoint}", json={
                "name": TV_USERNAME,
                "password": TV_PASSWORD,
                "appId": TV_APP_ID,
                "appVersion": "1.0",
                "deviceId": TV_DEVICE_ID,
                "cid": TV_CID,
                "sec": TV_SEC,
            }, timeout=10)

            self._log_op("info", "auth", "accesstokenrequest", endpoint=endpoint,
                         status_code=resp.status_code)

            if resp.status_code == 200:
                data = resp.json()
                self.access_token = data["accessToken"]
                self.md_access_token = data.get("mdAccessToken")  # audit item 19
                self.token_created_at = datetime.now(timezone.utc)  # audit item 19/34

                expiry_str = data.get("expirationTime", "")
                if expiry_str:
                    self.token_expiry = datetime.fromisoformat(expiry_str.replace("Z", "+00:00"))
                else:
                    # Token expires at 60 min per docs, set fallback at 55 min
                    self.token_expiry = datetime.now(timezone.utc) + timedelta(minutes=55)

                # Schedule next refresh (audit item 25/26)
                self._schedule_proactive_refresh()

                self.user_id = data.get("userId", data.get("id", None))
                self._log_op("info", "auth", "authenticated",
                             extra=f"userId={self.user_id} token_expires_at={self.token_expiry.isoformat()} "
                                   f"token_created_at={self.token_created_at.isoformat()}")

                if not self.user_id:
                    log.warning(f"[auth] No userId in response — keys: {list(data.keys())}")

                # Get account info
                self._get_account_info()
                return True
            elif resp.status_code == 401:
                # Audit item 2: distinguish 401 from 429
                self._log_op("error", "auth", "auth_failed_401", endpoint=endpoint,
                             status_code=401, extra=f"body={resp.text[:300]}")
                return False
            elif resp.status_code == 429:
                self._log_op("error", "auth", "auth_rate_limited_429", endpoint=endpoint,
                             status_code=429, extra=f"body={resp.text[:300]}")
                return False
            else:
                self._log_op("error", "auth", "auth_failed", endpoint=endpoint,
                             status_code=resp.status_code, extra=f"body={resp.text[:300]}")
                return False
        except Exception as e:
            self._log_op("error", "auth", "auth_exception", endpoint=endpoint,
                         extra=f"error={e}")
            return False

    def _schedule_proactive_refresh(self):
        """Audit item 25/26: schedule a proactive token refresh timer.
        Token lasts 60 min, refresh at 45 min (75% of lifetime).
        TEST MODE: Set TEST_REFRESH_SECS env var to override (e.g., 300 for 5 min)."""
        if self._refresh_timer:
            self._refresh_timer.cancel()
        if not self.token_expiry:
            return
        test_override = int(os.environ.get("TEST_REFRESH_SECS", "0"))
        if test_override > 0:
            refresh_in = test_override
        else:
            secs_until_expiry = (self.token_expiry - datetime.now(timezone.utc)).total_seconds()
            # Refresh at 75% of remaining time, minimum 60s before expiry
            refresh_in = max(secs_until_expiry - max(secs_until_expiry * 0.25, 60), 10)
        self.next_renew_at = datetime.now(timezone.utc) + timedelta(seconds=refresh_in)
        self._log_op("info", "auth", "refresh_scheduled",
                     extra=f"refresh_in={refresh_in:.0f}s next_renew_at={self.next_renew_at.isoformat()}")
        self._refresh_timer = threading.Timer(refresh_in, self._proactive_refresh)
        self._refresh_timer.daemon = True
        self._refresh_timer.start()

    def _proactive_refresh(self):
        """Audit item 25: proactive token refresh triggered by timer."""
        self._log_op("info", "auth", "proactive_refresh_triggered")
        self._do_token_refresh()

    def _refresh_token_if_needed(self):
        """Refresh token if within 15 minutes of expiry."""
        if not self.token_expiry:
            return
        if datetime.now(timezone.utc) > self.token_expiry - timedelta(minutes=15):
            self._do_token_refresh()

    def _do_token_refresh(self):
        """Audit item 15/47: single locked refresh path to prevent concurrent refreshes."""
        if not self._refresh_lock.acquire(blocking=False):
            # Another thread is already refreshing
            self._log_op("debug", "auth", "refresh_skipped_concurrent")
            return
        try:
            self._log_op("info", "auth", "token_refresh_start")
            self._throttle()
            endpoint = "/auth/renewAccessToken"
            try:
                resp = requests.post(f"{REST_URL}{endpoint}",
                                     headers=self._headers(), json={}, timeout=10)
                self._log_op("info", "auth", "renewAccessToken", endpoint=endpoint,
                             status_code=resp.status_code)

                if resp.status_code == 200:
                    data = resp.json()
                    old_token = self.access_token
                    self.access_token = data.get("accessToken", self.access_token)
                    self.md_access_token = data.get("mdAccessToken", self.md_access_token)
                    self.last_renew_at = datetime.now(timezone.utc)  # audit item 34
                    expiry_str = data.get("expirationTime", "")
                    if expiry_str:
                        self.token_expiry = datetime.fromisoformat(expiry_str.replace("Z", "+00:00"))
                    else:
                        self.token_expiry = datetime.now(timezone.utc) + timedelta(minutes=55)
                    self._log_op("info", "auth", "token_refreshed",
                                 extra=f"last_renew_at={self.last_renew_at.isoformat()} "
                                       f"token_expires_at={self.token_expiry.isoformat()}")
                    # Audit item 25: reschedule next refresh
                    self._schedule_proactive_refresh()
                    # WebSocket stays on original auth — don't disconnect it
                    # Only REST calls use the new token. WebSocket reconnects
                    # naturally when the server drops it or heartbeat times out.
                elif resp.status_code == 401:
                    self._log_op("warning", "auth", "renew_failed_401", endpoint=endpoint,
                                 status_code=401, extra="falling back to full re-auth")
                    self._full_reauth()
                elif resp.status_code == 429:
                    self._log_op("warning", "auth", "renew_rate_limited_429", endpoint=endpoint,
                                 status_code=429, extra="waiting 5s then full re-auth")
                    time.sleep(5)
                    self._full_reauth()
                else:
                    self._log_op("warning", "auth", "renew_failed", endpoint=endpoint,
                                 status_code=resp.status_code,
                                 extra=f"body={resp.text[:200]} — falling back to full re-auth")
                    self._full_reauth()
            except Exception as e:
                self._log_op("error", "auth", "renew_exception", endpoint=endpoint,
                             extra=f"error={e} — falling back to full re-auth")
                self._full_reauth()
        finally:
            self._refresh_lock.release()

    # _reauth_websocket REMOVED — per Tradovate docs, do NOT disconnect
    # or re-authorize an already-open WebSocket after token renewal.
    # The WebSocket stays alive on its original auth. Only reconnect
    # if the WebSocket drops unexpectedly (handled by run_ws loop).

    def _full_reauth(self):
        """Full re-authentication when token refresh fails."""
        self._log_op("info", "auth", "full_reauth_start")
        self._throttle()
        endpoint = "/auth/accesstokenrequest"
        try:
            resp = requests.post(f"{REST_URL}{endpoint}", json={
                "name": TV_USERNAME,
                "password": TV_PASSWORD,
                "appId": TV_APP_ID,
                "appVersion": "1.0",
                "deviceId": TV_DEVICE_ID,
                "cid": TV_CID,
                "sec": TV_SEC,
            }, timeout=10)

            self._log_op("info", "auth", "full_reauth_response", endpoint=endpoint,
                         status_code=resp.status_code)

            if resp.status_code == 200:
                data = resp.json()
                old_token = self.access_token
                self.access_token = data["accessToken"]
                self.md_access_token = data.get("mdAccessToken")
                self.token_created_at = datetime.now(timezone.utc)
                self.last_renew_at = datetime.now(timezone.utc)
                expiry_str = data.get("expirationTime", "")
                if expiry_str:
                    self.token_expiry = datetime.fromisoformat(expiry_str.replace("Z", "+00:00"))
                else:
                    self.token_expiry = datetime.now(timezone.utc) + timedelta(minutes=55)
                self._log_op("info", "auth", "full_reauth_success",
                             extra=f"token_expires_at={self.token_expiry.isoformat()}")
                # Audit item 25: reschedule refresh timer
                self._schedule_proactive_refresh()
                # WebSocket stays on original auth — don't disconnect it
            elif resp.status_code == 401:
                self._log_op("error", "auth", "full_reauth_failed_401", endpoint=endpoint,
                             status_code=401, extra=f"body={resp.text[:200]}")
                log.critical("CRITICAL: Full re-auth returned 401 — all orders will fail")
            elif resp.status_code == 429:
                self._log_op("error", "auth", "full_reauth_rate_limited_429", endpoint=endpoint,
                             status_code=429, extra=f"body={resp.text[:200]}")
                log.critical("CRITICAL: Full re-auth rate-limited — all orders will fail")
            else:
                self._log_op("error", "auth", "full_reauth_failed", endpoint=endpoint,
                             status_code=resp.status_code, extra=f"body={resp.text[:200]}")
                log.critical("CRITICAL: Full re-auth failed — all orders will fail")
        except Exception as e:
            self._log_op("error", "auth", "full_reauth_exception", endpoint=endpoint,
                         extra=f"error={e}")
            log.critical(f"CRITICAL: Full re-auth exception — all orders will fail: {e}")

    def _headers(self):
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

    def _get_account_info(self):
        """Get account ID and spec."""
        endpoint = "/account/list"
        try:
            resp = requests.get(f"{REST_URL}{endpoint}",
                                headers=self._headers(), timeout=10)
            self._log_op("info", "rest", "get_account_info", endpoint=endpoint,
                         status_code=resp.status_code)
            if resp.status_code == 200:
                accounts = resp.json()
                if accounts:
                    self.account_id = accounts[0]["id"]
                    self.account_spec = accounts[0]["name"]
                    log.info(f"[account] {self.account_spec} (ID: {self.account_id})")
        except Exception as e:
            self._log_op("error", "rest", "get_account_info_error", endpoint=endpoint,
                         extra=f"error={e}")

    # ─── REST API ─────────────────────────────────────────────────────────

    def _api_call(self, method: str, endpoint: str, body: dict = None,
                  retry_count: int = 0) -> Optional[dict]:
        """Make an authenticated API call with throttling and structured logging."""
        self._refresh_token_if_needed()
        self._throttle()

        url = f"{REST_URL}{endpoint}"
        try:
            if method == "GET":
                resp = requests.get(url, headers=self._headers(), timeout=10)
            else:
                resp = requests.post(url, headers=self._headers(), json=body or {}, timeout=10)

            # Audit item 1/3/41: log every response with full context
            self._log_op("info" if resp.status_code == 200 else "warning",
                         "rest", f"{method}", endpoint=endpoint,
                         status_code=resp.status_code, retry_count=retry_count)

            if resp.status_code == 200:
                return resp.json()

            # Audit item 2: distinguish 401 from 429
            elif resp.status_code == 401:
                self._log_op("error", "rest", "api_401_unauthorized", endpoint=endpoint,
                             status_code=401, retry_count=retry_count,
                             extra=f"body={resp.text[:300]} — triggering token refresh")
                # Force a token refresh and retry once
                if retry_count == 0:
                    self._do_token_refresh()
                    return self._api_call(method, endpoint, body, retry_count=1)
                return None

            elif resp.status_code == 429:
                self._log_op("warning", "rest", "api_429_rate_limited", endpoint=endpoint,
                             status_code=429, retry_count=retry_count,
                             extra=f"body={resp.text[:300]}")
                if retry_count < 2:
                    # Exponential backoff with jitter for rate limit
                    delay = (3 * (2 ** retry_count)) + random.uniform(0, 1)
                    log.warning(f"[rest] Rate limited — waiting {delay:.1f}s before retry")
                    time.sleep(delay)
                    return self._api_call(method, endpoint, body, retry_count=retry_count + 1)
                self._log_op("error", "rest", "rate_limit_exhausted", endpoint=endpoint,
                             status_code=429, retry_count=retry_count)
                return None
            else:
                self._log_op("error", "rest", "api_error", endpoint=endpoint,
                             status_code=resp.status_code, retry_count=retry_count,
                             extra=f"body={resp.text[:300]}")
                return None
        except Exception as e:
            self._log_op("error", "rest", "api_exception", endpoint=endpoint,
                         retry_count=retry_count, extra=f"error={e}")
            return None

    # ─── Contract Lookup ──────────────────────────────────────────────────

    def _lookup_contract_id(self, symbol: str) -> Optional[int]:
        """Look up the contract ID for a given symbol."""
        cached = self._contract_id_cache.get(symbol)
        if cached:
            return cached
        try:
            result = self._api_call("GET", f"/contract/find?name={symbol}")
            if result and isinstance(result, dict):
                cid = result.get("id")
                if cid:
                    log.info(f"[contract] {symbol} → contractId={cid}")
                    self._contract_id_cache[symbol] = cid
                    return cid
        except Exception as e:
            log.error(f"[contract] lookup error for {symbol}: {e}")
        return None

    # ─── WebSocket ────────────────────────────────────────────────────────

    def start_websocket(self):
        """Start WebSocket for real-time order events.

        Tradovate WebSocket uses a PLAIN TEXT protocol (not JSON):
          - Frame types: 'o' (open), 'h' (heartbeat), 'a' (data array), 'c' (closed)
          - Auth format: 'authorize\\n{id}\\n\\n{token}'
          - Request format: '{endpoint}\\n{id}\\n{query}\\n{body}'
          - Responses come as 'a[{json_array}]'
        """
        # Audit item 9/44: prevent duplicate websocket connections
        with self._ws_lock:
            if self._ws_started:
                self._log_op("warning", "ws", "start_skipped_already_running")
                return
            self._ws_started = True

        self._ws_request_id = 1

        def _next_id():
            self._ws_request_id += 1
            return self._ws_request_id

        def on_message(ws, message):
            try:
                if not message:
                    return

                frame_type = message[0]

                if frame_type == 'o':
                    # Connection open — send authorization
                    self._log_op("info", "ws", "open_frame_received")
                    # Audit item 38: token is NOT JSON-encoded, plain text
                    # Audit item 39: log repr() of auth payload
                    auth_msg = f"authorize\n0\n\n{self.access_token}"
                    log.debug(f"[ws] authorize payload repr: {repr(auth_msg[:80])}...")
                    ws.send(auth_msg)
                    self._log_op("info", "ws", "auth_sent")
                    return

                if frame_type == 'h':
                    # Heartbeat — send one back to keep alive
                    ws.send("[]")
                    return

                if frame_type == 'c':
                    # Server closing connection
                    # Audit item 1: log close details
                    self._log_op("warning", "ws", "server_close",
                                 extra=f"close_frame={message[:200]}")
                    self.ws_connected = False
                    return

                if frame_type == 'a':
                    # Data array — parse JSON after the 'a' prefix
                    json_str = message[1:]
                    msgs = json.loads(json_str)

                    for msg in msgs:
                        if isinstance(msg, str):
                            try:
                                msg = json.loads(msg)
                            except json.JSONDecodeError:
                                continue

                        if isinstance(msg, dict):
                            # Check for auth success: {"s": 200, "i": 0}
                            if msg.get("s") == 200 and msg.get("i") == 0:
                                self.ws_connected = True
                                self.ws_authorized = True
                                self._ws_retry_count = 0  # Reset retry count on successful auth
                                self._log_op("info", "ws", "authorized_success")

                                # Audit item 40: auth before subscribe
                                sync_id = _next_id()
                                sync_user_id = self.user_id if self.user_id else self.account_id
                                if not self.user_id:
                                    log.warning("[ws] syncrequest using accountId as fallback")
                                sync_body = json.dumps({"users": [sync_user_id]})
                                sync_msg = f"user/syncrequest\n{sync_id}\n\n{sync_body}"
                                ws.send(sync_msg)
                                self._log_op("info", "ws", "syncrequest_sent",
                                             extra=f"userId={sync_user_id}")
                                continue

                            # Check for auth/request failure
                            if msg.get("s") and msg.get("s") != 200:
                                self._log_op("error", "ws", "request_failed",
                                             status_code=msg.get("s", 0),
                                             extra=f"msg={json.dumps(msg, default=str)[:300]}")
                                continue

                            # Process order/fill events
                            self._process_ws_message(msg)

                else:
                    # Unknown frame type — try parsing as JSON
                    try:
                        data = json.loads(message)
                        if isinstance(data, dict):
                            self._process_ws_message(data)
                        elif isinstance(data, list):
                            for item in data:
                                if isinstance(item, dict):
                                    self._process_ws_message(item)
                    except json.JSONDecodeError:
                        log.debug(f"[ws] unknown frame: {message[:200]}")

            except Exception as e:
                self._log_op("error", "ws", "message_parse_error",
                             extra=f"error={e} raw={message[:200] if message else 'empty'}")

        def on_error(ws, error):
            self._log_op("error", "ws", "connection_error", extra=f"error={error}")
            self.ws_connected = False

        def on_close(ws, close_status_code, close_msg):
            # Audit item 1: log close code and message
            self._log_op("warning", "ws", "connection_closed",
                         ws_close_code=close_status_code or 0,
                         extra=f"close_msg={close_msg}")
            self.ws_connected = False
            self.ws_authorized = False

        def run_ws():
            retry_delay = 5
            max_delay = 60
            self._ws_retry_count = 0
            while True:
                try:
                    # Close stale connection before creating new one
                    if self.ws:
                        try:
                            self.ws.close()
                        except Exception:
                            pass
                        self.ws = None

                    self._log_op("info", "ws", "connecting",
                                 extra=f"url={WS_URL} retry_count={self._ws_retry_count}")
                    self.ws = websocket.WebSocketApp(
                        WS_URL,
                        on_message=on_message,
                        on_error=on_error,
                        on_close=on_close,
                    )
                    self.ws.run_forever()
                except Exception as e:
                    self._log_op("error", "ws", "run_error", retry_count=self._ws_retry_count,
                                 extra=f"error={e}")
                self.ws_connected = False
                self.ws_authorized = False
                log.info("[ws] run_forever() returned — WebSocket disconnected")

                # After disconnect, check for missed fills via REST
                log.info("[ws] Running reconciliation...")
                try:
                    self._reconcile_after_reconnect()
                    log.info("[ws] Reconciliation complete")
                except Exception as e:
                    log.error(f"[ws] Reconciliation error: {e}")

                # Backoff with jitter — retry_count resets to 0 on successful auth
                # (set in on_message when ws_authorized becomes True)
                if self._ws_retry_count == 0:
                    total_delay = 2  # Clean reconnect (e.g., token refresh) — short delay
                    retry_delay = 5  # Reset backoff
                else:
                    jitter = random.uniform(0, retry_delay * 0.3)
                    total_delay = retry_delay + jitter
                    retry_delay = min(retry_delay * 1.5, max_delay)

                self._ws_retry_count += 1
                self._log_op("info", "ws", "reconnect_scheduled",
                             retry_count=self._ws_retry_count,
                             extra=f"delay={total_delay:.1f}s")
                time.sleep(total_delay)

        thread = threading.Thread(target=run_ws, daemon=True)
        thread.start()
        self._log_op("info", "ws", "thread_started")

        # Wait for auth
        for _ in range(15):
            time.sleep(1)
            if self.ws_authorized:
                self._log_op("info", "ws", "ready")
                return
        self._log_op("warning", "ws", "auth_timeout",
                     extra="will keep retrying in background")

    def _reconcile_after_reconnect(self):
        """After WS reconnect, run full position reconciliation.
        Closes orphans, clears stale trades, fixes position mismatches."""
        log.info("[reconcile] Post-reconnect — running full reconciliation")
        self.reconcile_positions()

    def _process_ws_message(self, data):
        """Process a WebSocket message and queue relevant events."""
        if not isinstance(data, dict):
            return

        entity_type = data.get("e", "")
        entity_data = data.get("d", data)

        if entity_type in ("order", "orderStrategy", "fill", "position",
                           "cashBalance", "executionReport"):
            self.event_queue.put({"_entity_type": entity_type, **entity_data})
            log.info(f"[ws] EVENT [{entity_type}]: {json.dumps(entity_data, default=str)[:500]}")
        elif isinstance(entity_data, dict):
            if ("orderId" in entity_data or "ordStatus" in entity_data or
                    "fillPrice" in entity_data):
                self.event_queue.put(entity_data)
                log.info(f"[ws] ORDER DATA: {json.dumps(entity_data, default=str)[:500]}")

    def drain_events(self) -> list:
        events = []
        while True:
            try:
                events.append(self.event_queue.get_nowait())
            except Empty:
                break
        return events

    # ─── Safety Checks ────────────────────────────────────────────────────

    def _check_kill_switch(self):
        if os.path.exists(KILL_SWITCH_FILE):
            log.warning("[safety] KILL SWITCH active")
            self.trading_halted = True
            return True
        return False

    def _pre_entry_check(self, instrument: str):
        if self._check_kill_switch():
            return False, "kill_switch"
        if self.trading_halted:
            return False, "trading_halted"
        if not LIVE_TRADING_ENABLED:
            return False, "paper_mode"
        if not self.enabled or not self.access_token:
            return False, "not_authenticated"
        # CRITICAL SAFETY: No trades without active WebSocket
        # Without WebSocket we cannot confirm fills — creates orphan positions
        if not self.ws_connected or not self.ws_authorized:
            self._log_op("warning", "safety", "entry_blocked_no_websocket",
                         extra=f"ws_connected={self.ws_connected} ws_authorized={self.ws_authorized}")
            return False, "no_websocket"
        if instrument not in LIVE_INSTRUMENTS:
            return False, "instrument_not_live"
        if self.daily_pnl <= MAX_DAILY_LOSS:
            self.trading_halted = True
            return False, "max_daily_loss"
        if MAX_LIVE_TRADES > 0 and self.live_entry_count >= MAX_LIVE_TRADES:
            return False, f"max_trades_{self.live_entry_count}/{MAX_LIVE_TRADES}"
        if self.active_trades.get(instrument) is not None:
            return False, "already_in_trade"
        return True, "ok"

    # ─── Emergency Close with Retries ────────────────────────────────────

    def _emergency_close(self, instrument: str, symbol: str, direction: str,
                         reason: str, discord_callback=None) -> bool:
        """Emergency close a position using liquidatePosition.
        Uses liquidatePosition instead of placeOrder to avoid accidentally
        opening the opposite direction if the position is already closed."""
        # Look up contractId
        contract_id = self._lookup_contract_id(symbol) or 0

        for attempt in range(3):
            self._log_op("error", "safety", "emergency_close",
                         endpoint="/order/liquidatePosition", retry_count=attempt + 1,
                         extra=f"instrument={instrument} reason={reason} contractId={contract_id}")
            if contract_id:
                result = self._api_call("POST", "/order/liquidatePosition", {
                    "accountId": self.account_id,
                    "contractId": contract_id,
                    "admin": False,
                })
            else:
                log.error(f"[{instrument}] EMERGENCY CLOSE blocked - no contractId for {symbol}")
                result = None
            if result is not None:
                log.error(f"[{instrument}] EMERGENCY CLOSE sent via liquidatePosition")
                return True
            log.error(f"[{instrument}] EMERGENCY CLOSE attempt {attempt+1} FAILED")
            if attempt < 2:
                time.sleep(1 + random.uniform(0, 0.5))

        # All retries failed — create STOP file
        log.critical(f"[{instrument}] EMERGENCY CLOSE FAILED after 3 attempts! "
                     f"Creating STOP file. MANUAL INTERVENTION REQUIRED. "
                     f"Reason: {reason} | Direction: {direction} | Symbol: {symbol}")
        try:
            with open(KILL_SWITCH_FILE, "w") as f:
                f.write(f"EMERGENCY STOP — {datetime.now(timezone.utc).isoformat()}\n"
                        f"Reason: {reason}\n"
                        f"Instrument: {instrument}\n"
                        f"Symbol: {symbol}\n"
                        f"Direction: {direction}\n"
                        f"MANUAL INTERVENTION REQUIRED\n")
            self.trading_halted = True
        except Exception as e:
            log.critical(f"Could not create STOP file: {e}")

        return False

    # ─── Fill Price Discovery ────────────────────────────────────────────

    def _discover_fill_price(self, instrument: str, symbol: str, direction: str,
                             entry_order_id: int) -> Optional[float]:
        """Robust multi-method fill price discovery."""
        fill_price = None

        # Method 2: Poll /fill/list and filter client-side
        log.info(f"[{instrument}] Fill discovery Method 2: polling /fill/list...")
        for attempt in range(3):
            time.sleep(2)
            fills = self._api_call("GET", "/fill/list")
            if fills and isinstance(fills, list):
                order_fills = [f for f in fills if f.get("orderId") == entry_order_id]
                for fill in order_fills:
                    fp = fill.get("price", fill.get("fillPrice", 0))
                    if fp and float(fp) > 0:
                        fill_price = float(fp)
                        log.info(f"[{instrument}] Fill price from /fill/list (attempt {attempt+1}): "
                                 f"${fill_price}")
                        return fill_price
            log.info(f"[{instrument}] Fill list attempt {attempt+1}/3 — no match yet")

        # Method 3: Check /position/list for matching position
        log.info(f"[{instrument}] Fill discovery Method 3: checking /position/list...")
        contract_id = self._lookup_contract_id(symbol)
        for attempt in range(3):
            time.sleep(2)
            positions = self._api_call("GET", "/position/list")
            if positions:
                for pos in positions:
                    net_pos = pos.get("netPos", 0)
                    if net_pos == 0:
                        continue
                    pos_contract_id = pos.get("contractId", 0)
                    if contract_id and pos_contract_id != contract_id:
                        continue
                    if direction == "BUY" and net_pos <= 0:
                        continue
                    if direction == "SELL" and net_pos >= 0:
                        continue
                    avg_price = float(pos.get("netPrice", pos.get("avgPrice", 0)))
                    if avg_price > 0:
                        fill_price = avg_price
                        log.info(f"[{instrument}] Fill price from position (attempt {attempt+1}): "
                                 f"${fill_price} netPos={net_pos} contractId={pos_contract_id}")
                        return fill_price
            log.info(f"[{instrument}] Position check attempt {attempt+1}/3 — no match yet")

        log.error(f"[{instrument}] CRITICAL: All fill price discovery methods FAILED "
                  f"for order {entry_order_id}")
        return None

    # ─── Bracket Order Entry ──────────────────────────────────────────────

    def enter_trade(self, instrument: str, direction: str, tick_size: float,
                    stop_ticks: int = 40, tp_ticks: int = 0) -> dict:
        """Place a bracket order: market entry + stop loss + optional take profit."""
        symbol = SYMBOLS.get(instrument)
        if not symbol:
            return {"status": "FAILED", "error": "unknown_instrument"}

        ok, reason = self._pre_entry_check(instrument)
        if not ok:
            log.info(f"[{instrument}] ENTRY BLOCKED: {reason}")
            return {"status": "BLOCKED", "reason": reason}

        action = "Buy" if direction == "BUY" else "Sell"
        stop_action = "Sell" if direction == "BUY" else "Buy"

        order_body = {
            "symbol": symbol,
            "accountId": self.account_id,
            "accountSpec": self.account_spec,
            "action": action,
            "orderType": "Market",
            "orderQty": 1,
            "timeInForce": "Day",
            "isAutomated": True,
        }

        self._log_op("info", "trade", "placing_market_order",
                     endpoint="/order/placeOrder",
                     extra=f"instrument={instrument} action={action} symbol={symbol}")
        result = self._api_call("POST", "/order/placeOrder", order_body)

        if not result:
            return {"status": "FAILED", "error": "order_rejected_no_response"}

        entry_order_id = result.get("orderId", result.get("id", 0))
        order_status = result.get("ordStatus", "")
        log.info(f"[{instrument}] MARKET ORDER RESPONSE: id={entry_order_id} status={order_status} "
                 f"raw={json.dumps(result, default=str)[:500]}")

        fill_price = None

        # Method 1: Check if fill price is in the order response
        for fp_key in ("avgPx", "avgFillPrice", "fillPrice", "price"):
            fp = result.get(fp_key)
            if fp and float(fp) > 0:
                fill_price = float(fp)
                log.info(f"[{instrument}] Fill price from order response: ${fill_price} (key={fp_key})")
                break

        # Poll order status
        if not fill_price:
            log.info(f"[{instrument}] Polling order {entry_order_id} for status...")
            for attempt in range(6):
                time.sleep(1)
                order_detail = self._api_call("GET", f"/order/item?id={entry_order_id}")
                if order_detail:
                    os_status = order_detail.get("ordStatus", "")
                    log.info(f"[{instrument}] Order poll #{attempt+1}: status={os_status}")
                    if os_status in ("Rejected", "Cancelled"):
                        log.error(f"[{instrument}] Order REJECTED/CANCELLED: {order_detail}")
                        return {"status": "FAILED", "error": f"order_{os_status.lower()}"}
                    if os_status in ("Filled", "Completed"):
                        log.info(f"[{instrument}] Order confirmed filled, discovering fill price...")
                        break

        # Multi-method fill price discovery
        if not fill_price:
            fill_price = self._discover_fill_price(instrument, symbol, direction, entry_order_id)

        # Emergency close if fill price unknown
        if not fill_price or fill_price <= 0:
            log.error(f"[{instrument}] CRITICAL: Order {entry_order_id} accepted but fill price "
                      f"unknown after all discovery methods.")
            self._emergency_close(instrument, symbol, direction,
                                  f"fill_price_unknown for order {entry_order_id}")
            return {"status": "FAILED", "error": "fill_price_unknown_emergency_closed"}

        log.info(f"[{instrument}] FILLED: {action} @ ${fill_price}")

        # Place stop loss
        decimal_places = len(str(tick_size).rstrip('0').split('.')[-1])
        if direction == "BUY":
            stop_price = round(fill_price - (stop_ticks * tick_size), decimal_places)
        else:
            stop_price = round(fill_price + (stop_ticks * tick_size), decimal_places)

        stop_body = {
            "symbol": symbol,
            "accountId": self.account_id,
            "accountSpec": self.account_spec,
            "action": stop_action,
            "orderType": "Stop",
            "stopPrice": stop_price,
            "orderQty": 1,
            "timeInForce": "GTC",
            "isAutomated": True,
        }

        log.info(f"[{instrument}] PLACING STOP: {stop_action} @ ${stop_price}")

        stop_result = None
        stop_order_id = 0
        for stop_attempt in range(3):
            stop_result = self._api_call("POST", "/order/placeOrder", stop_body)
            if stop_result:
                stop_order_id = stop_result.get("orderId", stop_result.get("id", 0))
                if stop_order_id:
                    log.info(f"[{instrument}] STOP PLACED: orderId={stop_order_id} "
                             f"(attempt {stop_attempt+1})")
                    break
            log.error(f"[{instrument}] STOP PLACEMENT FAILED attempt {stop_attempt+1}/3")
            if stop_attempt < 2:
                time.sleep(1)

        if not stop_order_id:
            log.error(f"[{instrument}] CRITICAL: STOP PLACEMENT FAILED after 3 retries! "
                      f"Position UNPROTECTED. Emergency closing...")
            self._emergency_close(instrument, symbol, direction,
                                  f"stop_placement_failed for fill @ ${fill_price}")
            return {"status": "FAILED",
                    "error": "stop_placement_failed_emergency_closed",
                    "fill_price": fill_price}

        # Place take profit (optional)
        tp_order_id = 0
        tp_price = 0
        if tp_ticks > 0:
            if direction == "BUY":
                tp_price = round(fill_price + (tp_ticks * tick_size), decimal_places)
            else:
                tp_price = round(fill_price - (tp_ticks * tick_size), decimal_places)

            tp_body = {
                "symbol": symbol,
                "accountId": self.account_id,
                "accountSpec": self.account_spec,
                "action": stop_action,
                "orderType": "Limit",
                "price": tp_price,
                "orderQty": 1,
                "timeInForce": "GTC",
                "isAutomated": True,
            }
            tp_result = self._api_call("POST", "/order/placeOrder", tp_body)
            tp_order_id = tp_result.get("orderId", tp_result.get("id", 0)) if tp_result else 0

        # Track the trade
        trade = ActiveTrade(
            instrument=instrument,
            direction=direction,
            fill_price=fill_price,
            entry_order_id=entry_order_id,
            stop_order_id=stop_order_id,
            tp_order_id=tp_order_id,
            stop_price=stop_price,
            tp_price=tp_price,
            tick_size=tick_size,
        )
        self.active_trades[instrument] = trade
        self.positions[instrument] = 1 if direction == "BUY" else -1
        self.live_entry_count += 1

        log.info(f"[{instrument}] TRADE ACTIVE: {direction} @ ${fill_price} | "
                 f"stop=${stop_price} | tp=${tp_price if tp_price else 'trail'} | "
                 f"stop_id={stop_order_id}")

        return {
            "status": "FILLED",
            "fill_price": fill_price,
            "stop_order_id": stop_order_id,
            "stop_price": stop_price,
            "tp_order_id": tp_order_id,
            "tp_price": tp_price,
        }

    # ─── Modify Stop ──────────────────────────────────────────────────────

    def modify_stop(self, instrument: str, new_stop_price: float) -> dict:
        """Modify the stop order price."""
        trade = self.active_trades.get(instrument)
        if not trade or not trade.stop_order_id:
            return {"status": "FAILED", "error": "no_active_stop"}

        result = self._api_call("POST", "/order/modifyOrder", {
            "orderId": trade.stop_order_id,
            "stopPrice": new_stop_price,
            "isAutomated": True,
        })

        if result:
            old_price = trade.stop_price
            trade.stop_price = new_stop_price
            log.info(f"[{instrument}] STOP MODIFIED: ${old_price} -> ${new_stop_price}")
            return {"status": "MODIFIED"}
        return {"status": "FAILED", "error": "modify_failed"}

    # ─── Trail Check ──────────────────────────────────────────────────────

    def check_trail(self, instrument: str, current_high: float, current_low: float) -> Optional[str]:
        """Check trail levels and modify stop. Also check for stop/TP fills."""
        trade = self.active_trades.get(instrument)
        if not trade:
            return None

        for event in self.drain_events():
            oid = event.get("orderId", event.get("id", 0))
            status = event.get("ordStatus", event.get("status", ""))

            if status in ("Filled", "Completed"):
                if oid == trade.stop_order_id:
                    log.info(f"[{instrument}] STOP FILLED on exchange @ ${trade.stop_price}")
                    if trade.tp_order_id:
                        self.cancel_order(trade.tp_order_id)
                    self.active_trades[instrument] = None
                    self.positions[instrument] = 0
                    return "STOPPED_OUT"
                elif oid == trade.tp_order_id:
                    log.info(f"[{instrument}] TAKE PROFIT FILLED @ ${trade.tp_price}")
                    if trade.stop_order_id:
                        self.cancel_order(trade.stop_order_id)
                    self.active_trades[instrument] = None
                    self.positions[instrument] = 0
                    return "TP_FILLED"

        # Check trail levels
        if trade.direction == "BUY":
            unrealized_ticks = round((current_high - trade.fill_price) / trade.tick_size)
        else:
            unrealized_ticks = round((trade.fill_price - current_low) / trade.tick_size)

        for i, (trigger, stop_offset) in enumerate(TRAIL_LEVELS):
            if unrealized_ticks >= trigger and i > trade.highest_trail_level:
                decimal_places = len(str(trade.tick_size).rstrip('0').split('.')[-1])
                if trade.direction == "BUY":
                    new_stop = round(trade.fill_price + (stop_offset * trade.tick_size), decimal_places)
                else:
                    new_stop = round(trade.fill_price - (stop_offset * trade.tick_size), decimal_places)

                result = self.modify_stop(instrument, new_stop)
                if result["status"] == "MODIFIED":
                    trade.highest_trail_level = i
                    log.info(f"[{instrument}] TRAIL LEVEL {i+1}: +{trigger}t | "
                             f"stop -> ${new_stop} (locked +{stop_offset}t)")
                    return "MODIFIED"
        return None

    # ─── Cancel Order ─────────────────────────────────────────────────────

    def cancel_order(self, order_id: int) -> dict:
        result = self._api_call("POST", "/order/cancelOrder", {
            "orderId": order_id,
            "isAutomated": True,
        })
        if result is not None:
            return {"status": "CANCELLED"}
        return {"status": "FAILED"}

    # ─── Position Check ───────────────────────────────────────────────────

    def get_positions(self):
        return self._api_call("GET", "/position/list")

    def get_position_map(self, positions=None) -> Dict[str, int]:
        """Return current net position per tracked instrument, matched by contractId."""
        if positions is None:
            positions = self.get_positions()

        position_map = {name: 0 for name in SYMBOLS}
        if not positions:
            return position_map

        contract_to_instrument = {}
        for instrument, symbol in SYMBOLS.items():
            contract_id = self._lookup_contract_id(symbol)
            if contract_id:
                contract_to_instrument[contract_id] = instrument

        for pos in positions:
            net_pos = pos.get("netPos", 0)
            if net_pos == 0:
                continue
            instrument = contract_to_instrument.get(pos.get("contractId", 0))
            if instrument:
                position_map[instrument] = net_pos

        return position_map

    def has_open_position(self, symbol: str) -> Tuple[Optional[bool], int]:
        positions = self.get_positions()
        if positions is None:
            return None, 0
        net_pos = self.get_position_map(positions).get(symbol, 0)
        return net_pos != 0, net_pos

    # ─── Position Reconciliation ─────────────────────────────────────────

    def reconcile_positions(self):
        """Check for orphan positions on startup and CLOSE them.

        On startup or after reconnect:
        1. Get all positions from Tradovate
        2. Match each by contract symbol to our tracked trades
        3. Close any orphan positions (untracked)
        4. Close excess contracts if position size > 1
        5. Clear stale paper trades with no matching position
        """
        log.info("[reconcile] Running position reconciliation...")
        self._throttle()
        try:
            positions = self._api_call("GET", "/position/list")
            if not positions:
                log.info("[reconcile] No positions found (or API error)")
                return

            # Build a map of contract symbols to their contract IDs
            symbol_to_contract = {}
            for symbol in SYMBOLS.values():
                contract_id = self._lookup_contract_id(symbol)
                if contract_id:
                    symbol_to_contract[contract_id] = symbol

            orphan_count = 0
            for pos in positions:
                net_pos = pos.get("netPos", 0)
                if net_pos == 0:
                    continue

                contract_id = pos.get("contractId", 0)
                avg_price = pos.get("netPrice", pos.get("avgPrice", 0))
                pos_symbol = symbol_to_contract.get(contract_id, f"unknown_{contract_id}")
                direction = "LONG" if net_pos > 0 else "SHORT"
                abs_pos = abs(net_pos)

                # Find which instrument this belongs to
                instrument = None
                for inst_name, sym in SYMBOLS.items():
                    if sym == pos_symbol:
                        instrument = inst_name
                        break

                # Check if this position is tracked
                tracked_trade = self.active_trades.get(instrument) if instrument else None

                if tracked_trade is not None and abs_pos == 1:
                    # Position matches a tracked trade — OK
                    log.info(f"[reconcile] {pos_symbol}: netPos={net_pos} ({direction}) "
                             f"@ ${avg_price} — tracked by bot, OK")
                    continue

                if tracked_trade is not None and abs_pos > 1:
                    # Position is larger than expected — liquidate everything and re-enter cleanly
                    # Using liquidatePosition is safer than trying to close "excess" with placeOrder
                    log.warning(f"[reconcile] {pos_symbol}: netPos={net_pos} but bot tracks 1 — "
                                f"LIQUIDATING entire position for safety")
                    self._throttle()
                    self._api_call("POST", "/order/liquidatePosition", {
                        "accountId": self.account_id,
                        "contractId": contract_id,
                        "admin": False,
                    })
                    log.info(f"[reconcile] liquidatePosition sent for excess {pos_symbol}")
                    # Clear tracked trade since we liquidated everything
                    self.active_trades[instrument] = None
                    self.positions[instrument] = 0
                    orphan_count += 1
                    continue

                # No tracked trade for this position — it's an orphan
                # Use liquidatePosition — safe because it only closes what exists
                # Unlike placeOrder which can OPEN a position if there's nothing to close
                log.critical(f"[reconcile] ORPHAN: {pos_symbol} netPos={net_pos} ({direction}) "
                             f"@ ${avg_price} — NOT tracked, LIQUIDATING")
                self._throttle()
                close_result = self._api_call("POST", "/order/liquidatePosition", {
                    "accountId": self.account_id,
                    "contractId": contract_id,
                    "admin": False,
                })
                if close_result:
                    log.info(f"[reconcile] liquidatePosition sent for {pos_symbol} contractId={contract_id}")
                else:
                    log.error(f"[reconcile] FAILED to liquidate orphan {pos_symbol} — MANUAL INTERVENTION REQUIRED")
                orphan_count += 1

            # Check for stale tracked trades with no matching position
            for inst_name, trade in self.active_trades.items():
                if trade is not None:
                    symbol = SYMBOLS.get(inst_name)
                    has_pos = False
                    for pos in positions:
                        if pos.get("netPos", 0) != 0:
                            cid = pos.get("contractId", 0)
                            if symbol_to_contract.get(cid) == symbol:
                                has_pos = True
                                break
                    if not has_pos:
                        log.warning(f"[reconcile] STALE TRADE: bot tracks {inst_name} {trade.direction} "
                                    f"but no matching position on Tradovate — clearing")
                        self.active_trades[inst_name] = None
                        self.positions[inst_name] = 0

            if orphan_count == 0:
                log.info("[reconcile] All clear — no orphan positions, all trades matched")
            else:
                log.warning(f"[reconcile] {orphan_count} orphan/excess position(s) closed")

        except Exception as e:
            log.error(f"[reconcile] Error during reconciliation: {e}")

        except Exception as e:
            log.error(f"[reconcile] Error: {e}")

    # ─── P&L and Daily Reset ──────────────────────────────────────────────

    def record_pnl(self, pnl_dollars: float):
        self.daily_pnl += pnl_dollars
        if self.daily_pnl <= MAX_DAILY_LOSS:
            log.warning(f"[safety] MAX DAILY LOSS: ${self.daily_pnl:.2f} — halting")
            self.trading_halted = True

    def reset_daily(self):
        self.daily_pnl = 0.0
        self.trading_halted = False
        if os.path.exists(KILL_SWITCH_FILE):
            self.trading_halted = True
        log.info("[daily] Reset complete")

    def status(self) -> str:
        if self.trading_halted:
            return "HALTED"
        if LIVE_TRADING_ENABLED:
            return "LIVE"
        return "PAPER"

    # ─── Pre-flight Checker ──────────────────────────────────────────────

    def preflight_check(self) -> bool:
        """Verify all critical subsystems before trading."""
        log.info("=" * 60)
        log.info("PRE-FLIGHT CHECK — verifying all subsystems")
        log.info("=" * 60)
        all_ok = True

        # 1. REST auth
        log.info("[PREFLIGHT 1/6] Checking REST auth (GET /account/list)...")
        try:
            accounts = self._api_call("GET", "/account/list")
            if accounts and isinstance(accounts, list) and len(accounts) > 0:
                log.info(f"[PREFLIGHT 1/6] PASS — {len(accounts)} account(s) found")
            else:
                log.error("[PREFLIGHT 1/6] FAIL — /account/list returned empty or None")
                all_ok = False
        except Exception as e:
            log.error(f"[PREFLIGHT 1/6] FAIL — exception: {e}")
            all_ok = False

        # 2. Order endpoint
        log.info("[PREFLIGHT 2/6] Checking order endpoint (GET /order/list)...")
        try:
            orders = self._api_call("GET", "/order/list")
            if orders is not None:
                log.info(f"[PREFLIGHT 2/6] PASS — order endpoint accessible")
            else:
                log.error("[PREFLIGHT 2/6] FAIL — /order/list returned None")
                all_ok = False
        except Exception as e:
            log.error(f"[PREFLIGHT 2/6] FAIL — exception: {e}")
            all_ok = False

        # 3. WebSocket
        log.info("[PREFLIGHT 3/6] Checking WebSocket...")
        if self.ws_connected and self.ws_authorized:
            log.info("[PREFLIGHT 3/6] PASS — WebSocket connected and authorized")
        else:
            log.error(f"[PREFLIGHT 3/6] FAIL — ws_connected={self.ws_connected} "
                      f"ws_authorized={self.ws_authorized}")
            all_ok = False

        # 4. Position list
        log.info("[PREFLIGHT 4/6] Checking position list (GET /position/list)...")
        try:
            positions = self._api_call("GET", "/position/list")
            if positions is not None:
                log.info(f"[PREFLIGHT 4/6] PASS — {len(positions)} position(s)")
            else:
                log.error("[PREFLIGHT 4/6] FAIL — /position/list returned None")
                all_ok = False
        except Exception as e:
            log.error(f"[PREFLIGHT 4/6] FAIL — exception: {e}")
            all_ok = False

        # 5. Fill list
        log.info("[PREFLIGHT 5/6] Checking fill list (GET /fill/list)...")
        try:
            fills = self._api_call("GET", "/fill/list")
            if fills is not None:
                log.info(f"[PREFLIGHT 5/6] PASS — fill endpoint accessible")
            else:
                log.error("[PREFLIGHT 5/6] FAIL — /fill/list returned None")
                all_ok = False
        except Exception as e:
            log.error(f"[PREFLIGHT 5/6] FAIL — exception: {e}")
            all_ok = False

        # 6. Contract/symbol lookup
        log.info("[PREFLIGHT 6/6] Checking trading symbols...")
        symbols_ok = True
        for inst_name, symbol in SYMBOLS.items():
            try:
                contract_id = self._lookup_contract_id(symbol)
                if contract_id:
                    log.info(f"[PREFLIGHT 6/6] {symbol}: PASS (contractId={contract_id})")
                else:
                    log.error(f"[PREFLIGHT 6/6] {symbol}: FAIL — contract not found")
                    symbols_ok = False
            except Exception as e:
                log.error(f"[PREFLIGHT 6/6] {symbol}: FAIL — exception: {e}")
                symbols_ok = False
        if not symbols_ok:
            all_ok = False

        log.info("=" * 60)
        if all_ok:
            log.info("PRE-FLIGHT CHECK: ALL PASSED")
        else:
            log.error("PRE-FLIGHT CHECK: FAILED — see errors above")
        log.info("=" * 60)

        return all_ok

    # ─── Startup ──────────────────────────────────────────────────────────

    def startup(self) -> bool:
        """Authenticate, get account info, start WebSocket, run checks."""
        if not self.enabled:
            return False

        if not self.authenticate():
            return False

        # Start WebSocket
        self.start_websocket()

        # Reconcile positions on startup
        self.reconcile_positions()

        # Run pre-flight check
        preflight_ok = self.preflight_check()
        if not preflight_ok:
            if LIVE_TRADING_ENABLED:
                log.error("PRE-FLIGHT FAILED — refusing to start in LIVE mode. "
                          "Fix the issues above and restart.")
                self.trading_halted = True
                return False
            else:
                log.warning("PRE-FLIGHT FAILED — continuing in PAPER mode (no live orders)")

        return True

    # ─── Shutdown ─────────────────────────────────────────────────────────

    def shutdown(self):
        """Clean shutdown: cancel refresh timer, close websocket."""
        if self._refresh_timer:
            self._refresh_timer.cancel()
            self._refresh_timer = None
        if self.ws:
            try:
                self.ws.close()
            except Exception:
                pass
        self._log_op("info", "lifecycle", "shutdown_complete")


# ─── Quick test ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    trader = TradovateTrader()
    print(f"\nStatus: {trader.status()}")
    print(f"Environment: {ENV_LABEL}")
    print(f"REST: {REST_URL}")
    print(f"Symbols: {SYMBOLS}")

    if trader.enabled:
        print("\nAuthenticating...")
        if trader.startup():
            print(f"Account: {trader.account_spec} (ID: {trader.account_id})")
            print(f"WebSocket connected: {trader.ws_connected}")
        else:
            print("Authentication failed or pre-flight failed")
    else:
        print("Credentials not configured")
