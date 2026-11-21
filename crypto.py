"""24/7 crypto breakout strategy (Alpaca crypto, USD pairs).

Runs alongside the stock strategies with its own budget, position cap and daily loss brake.

Scan (every CRYPTO_SCAN_INTERVAL_SEC, 5-minute bars, all tradable non-stablecoin USD pairs in
one request): keep pairs with enough 24h venue volume and a tight spread, that are trending
(price above a rising 4h EMA) and breaking above their prior 4h high on a volume surge.

Entry (every tick, fresh quotes for the shortlist only): marketable IOC limit buy at the ask
plus a small buffer. IOC fills immediately or cancels, so no stale orders are left behind.

Protection: Alpaca crypto has no bracket orders, so after every fill the bot places a GTC
stop-limit sell on Alpaca's servers. The position stays protected even if the bot is down.
The bot itself takes profit, moves the stop to breakeven, trails it, and enforces a max hold.
"""
import math
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pandas as pd

import config
import database
from alpaca.data.historical import CryptoHistoricalDataClient
from alpaca.data.requests import CryptoBarsRequest, CryptoLatestQuoteRequest
from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
from alpaca.trading.enums import OrderSide, QueryOrderStatus, TimeInForce
from alpaca.trading.requests import (
    GetOrdersRequest,
    LimitOrderRequest,
    MarketOrderRequest,
    ReplaceOrderRequest,
    StopLimitOrderRequest,
)

STABLES = {"USDC/USD", "USDT/USD", "USDG/USD", "PAXG/USD", "DAI/USD"}
MIN_ORDER_USD = 10.0          # Alpaca's minimum crypto order cost
BAR_MINUTES = 5
UNIVERSE_REFRESH_SEC = 6 * 3600


def position_symbol(pair: str) -> str:
    """Alpaca reports crypto positions as BTCUSD while orders use BTC/USD."""
    return pair.replace("/", "")


def round_qty(qty: float) -> float:
    return math.floor(qty * 1e8) / 1e8


def round_px(price: float) -> float:
    if price >= 1000:
        return round(price, 2)
    if price >= 1:
        return round(price, 4)
    return float(f"{price:.6g}")


def compute_signals(df: pd.DataFrame) -> dict:
    """Breakout/trend metrics from one pair's 5-minute bars (oldest first)."""
    lookback = max(2, int(config.CRYPTO_BREAKOUT_LOOKBACK_MIN // BAR_MINUTES))
    if len(df) < lookback + 6:
        return {}
    close, high, vol = df["close"], df["high"], df["volume"]
    ema = close.ewm(span=lookback, adjust=False).mean()
    surge_bars = 6  # last 30 minutes
    recent_vol = vol.iloc[-surge_bars:].sum()
    typical_vol = vol.rolling(surge_bars).sum().iloc[:-surge_bars].median()
    return {
        "price": float(close.iloc[-1]),
        "change_24h": float(close.iloc[-1] / close.iloc[0] - 1),
        "dollar_volume": float((close * vol).sum()),
        "breakout_level": float(high.iloc[-lookback - 1:-1].max()),
        "ema": float(ema.iloc[-1]),
        "ema_rising": bool(ema.iloc[-1] > ema.iloc[-7]),
        "volume_ratio": float(recent_vol / typical_vol) if typical_vol and typical_vol > 0 else 0.0,
    }


def is_breakout(sig: dict, spread: float) -> bool:
    if not sig:
        return False
    return (
        sig["dollar_volume"] >= config.CRYPTO_MIN_DOLLAR_VOLUME
        and spread <= config.CRYPTO_MAX_SPREAD_PCT
        and config.CRYPTO_MIN_CHANGE_PCT <= sig["change_24h"] <= config.CRYPTO_MAX_CHANGE_PCT
        and sig["price"] > sig["ema"] and sig["ema_rising"]
        and sig["price"] > sig["breakout_level"]
        and sig["volume_ratio"] >= config.CRYPTO_MIN_VOLUME_RATIO
    )


def trailing_stop(entry: float, peak: float, current_stop: float) -> float:
    """Stop only ever moves up: breakeven after the trigger, then trails the peak."""
    stop = current_stop
    if peak >= entry * (1 + config.CRYPTO_BREAKEVEN_TRIGGER_PCT):
        stop = max(stop, entry * (1 + config.CRYPTO_FEE_BUFFER_PCT))  # breakeven incl. round-trip fees
    if peak >= entry * (1 + config.CRYPTO_TRAIL_START_PCT):
        stop = max(stop, peak * (1 - config.CRYPTO_TRAIL_PCT))
    return stop


def ensure_tables():
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS crypto_positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pair TEXT NOT NULL,
                opened_at REAL,
                entry_order_id TEXT,
                decision_price REAL,
                entry_price REAL,
                qty REAL,
                stop_order_id TEXT,
                stop_price REAL,
                peak_price REAL,
                status TEXT NOT NULL,
                closed_at REAL,
                exit_price REAL,
                exit_reason TEXT,
                realized_pl REAL,
                ack_ms REAL,
                quote_age_ms REAL
            )
        """)


class CryptoStrategy:
    def __init__(self, trading_client, data_key, data_secret, log):
        self.client = trading_client
        self.data = CryptoHistoricalDataClient(data_key, data_secret)
        self.log = log
        self.universe: list[str] = []
        self._universe_at = 0.0
        self._last_scan = 0.0
        self.signals: dict[str, dict] = {}
        self.shortlist: list[str] = []
        ensure_tables()

    # ---------- db ----------
    def _rows(self, where: str, params=()):
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(r) for r in conn.execute(f"SELECT * FROM crypto_positions WHERE {where}", params)]

    def _update(self, row_id, **fields):
        sets = ", ".join(f"{k}=?" for k in fields)
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            conn.execute(f"UPDATE crypto_positions SET {sets} WHERE id=?", (*fields.values(), row_id))

    # ---------- data ----------
    def _refresh_universe(self):
        if self.universe and time.time() - self._universe_at < UNIVERSE_REFRESH_SEC:
            return
        assets = self.client.get("/assets", {"status": "active", "asset_class": "crypto"}) \
            if hasattr(self.client, "get") else []
        pairs = sorted(a["symbol"] for a in assets
                       if a.get("tradable") and a["symbol"].endswith("/USD") and a["symbol"] not in STABLES)
        if config.CRYPTO_PAIRS:
            pairs = [p for p in pairs if p in config.CRYPTO_PAIRS]
        self.universe = pairs
        self._universe_at = time.time()
        self.log(f"Crypto universe: {len(pairs)} USD pairs")

    def _quotes(self, pairs):
        if not pairs:
            return {}
        q = self.data.get_crypto_latest_quote(CryptoLatestQuoteRequest(symbol_or_symbols=list(pairs)))
        now = datetime.now(timezone.utc)
        out = {}
        for p, quote in q.items():
            bid, ask = float(quote.bid_price or 0), float(quote.ask_price or 0)
            if bid > 0 and ask > 0:
                out[p] = {"bid": bid, "ask": ask, "spread": (ask - bid) / ((ask + bid) / 2),
                          "age_ms": (now - quote.timestamp).total_seconds() * 1000}
        return out

    def scan(self):
        """One batched bars request for the whole universe, then rank breakouts."""
        self._last_scan = time.time()
        self._refresh_universe()
        if not self.universe:
            return
        bars = self.data.get_crypto_bars(CryptoBarsRequest(
            symbol_or_symbols=self.universe, timeframe=TimeFrame(BAR_MINUTES, TimeFrameUnit.Minute),
            start=datetime.now(timezone.utc) - timedelta(hours=24))).df
        quotes = self._quotes(self.universe)
        signals = {}
        for pair in self.universe:
            try:
                sig = compute_signals(bars.xs(pair, level="symbol"))
            except KeyError:
                continue
            if sig:
                sig["spread"] = quotes.get(pair, {}).get("spread", 1.0)
                signals[pair] = sig
        self.signals = signals
        hits = [p for p, s in signals.items() if is_breakout(s, s["spread"])]
        hits.sort(key=lambda p: signals[p]["change_24h"], reverse=True)
        self.shortlist = hits
        top = ", ".join(f"{p} {signals[p]['change_24h'] * 100:+.1f}%" for p in hits[:4]) or "none"
        self.log(f"Crypto scan: {len(signals)} pairs, {len(hits)} breakouts. Top: {top}")

    # ---------- tick ----------
    def tick(self, account, stock_governor_ok: bool):
        if not config.CRYPTO_ENABLED:
            return
        if time.time() - self._last_scan >= config.CRYPTO_SCAN_INTERVAL_SEC:
            self.scan()
        self._manage_open()
        if stock_governor_ok and self._can_enter(account):
            self._try_entries(account)

    def _today_rows(self):
        start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        return self._rows("opened_at>=?", (start,))

    def _can_enter(self, account) -> bool:
        status = getattr(account, "crypto_status", None)
        if status is not None and str(getattr(status, "value", status)).upper() != "ACTIVE":
            return False
        today = self._today_rows()
        open_rows = self._rows("status='open'")
        if len(today) >= config.CRYPTO_MAX_TRADES_PER_DAY or len(open_rows) >= config.CRYPTO_MAX_POSITIONS:
            return False
        realized = sum(r["realized_pl"] or 0 for r in today if r["status"] == "closed")
        equity = float(account.equity)
        if realized <= -equity * config.CRYPTO_MAX_DAILY_LOSS_PCT:
            return False
        return True

    def _try_entries(self, account):
        if not self.shortlist:
            return
        cooling = time.time() - config.CRYPTO_REENTRY_COOLDOWN_MIN * 60
        busy = {r["pair"] for r in self._rows("status='open' OR (closed_at IS NOT NULL AND closed_at>=?)", (cooling,))}
        candidates = [p for p in self.shortlist if p not in busy][:5]
        quotes = self._quotes(candidates)
        equity = float(account.equity)
        cash = float(getattr(account, "non_marginable_buying_power", None) or account.cash or 0)
        for pair in candidates:
            q = quotes.get(pair)
            sig = self.signals.get(pair)
            if not q or not sig or q["age_ms"] > config.CRYPTO_MAX_QUOTE_AGE_SEC * 1000:
                continue
            mid = (q["bid"] + q["ask"]) / 2
            if q["spread"] > config.CRYPTO_MAX_SPREAD_PCT or mid <= sig["breakout_level"]:
                continue  # breakout faded since the scan
            notional = min(equity * config.CRYPTO_BUDGET_FRACTION, cash * 0.95)
            limit = round_px(q["ask"] * (1 + config.CRYPTO_LIMIT_BUFFER_PCT))
            qty = round_qty(notional / limit)
            if qty * limit < MIN_ORDER_USD:
                return
            if self._enter(pair, qty, limit, mid, q):
                return  # one entry per tick

    def _enter(self, pair, qty, limit, decision_price, quote) -> bool:
        t0 = time.perf_counter()
        try:
            order = self.client.submit_order(LimitOrderRequest(
                symbol=pair, qty=qty, side=OrderSide.BUY, time_in_force=TimeInForce.IOC, limit_price=limit))
        except Exception as exc:
            self.log(f"Crypto entry rejected for {pair}: {exc}")
            return False
        ack_ms = (time.perf_counter() - t0) * 1000
        for _ in range(10):  # IOC resolves within moments
            order = self.client.get_order_by_id(order.id)
            if str(order.status.value) in ("filled", "canceled", "expired", "rejected", "partially_filled"):
                break
            time.sleep(0.2)
        filled = float(order.filled_qty or 0)
        if filled <= 0:
            self.log(f"Crypto IOC for {pair} didn't fill at ${limit:,.6g} (price moved); skipped")
            return False

        fill = float(order.filled_avg_price)
        held = self._held_qty(pair) or filled  # fees come out of the coin, so hold < filled
        stop = round_px(fill * (1 - config.CRYPTO_STOP_PCT))
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            cur = conn.execute(
                """INSERT INTO crypto_positions (pair, opened_at, entry_order_id, decision_price, entry_price, qty,
                   stop_price, peak_price, status, ack_ms, quote_age_ms) VALUES (?,?,?,?,?,?,?,?, 'open', ?, ?)""",
                (pair, time.time(), str(order.id), decision_price, fill, held, stop, fill, ack_ms, quote["age_ms"]))
            row_id = cur.lastrowid
        stop_id = self._place_stop(pair, held, stop)
        self._update(row_id, stop_order_id=stop_id)
        slip = (fill / decision_price - 1) * 100
        self.log(f"CRYPTO ENTRY: {pair} {held:g} @ ${fill:,.6g} (slippage {slip:+.2f}%, quote age "
                 f"{quote['age_ms']:.0f}ms, ack {ack_ms:.0f}ms) | server stop ${stop:,.6g}")
        return True

    def _held_qty(self, pair):
        try:
            pos = self.client.get_open_position(position_symbol(pair))
            return round_qty(float(pos.qty_available or pos.qty))
        except Exception:
            return 0.0

    def _place_stop(self, pair, qty, stop):
        try:
            order = self.client.submit_order(StopLimitOrderRequest(
                symbol=pair, qty=qty, side=OrderSide.SELL, time_in_force=TimeInForce.GTC,
                stop_price=stop, limit_price=round_px(stop * (1 - config.CRYPTO_STOP_LIMIT_SLIPPAGE_PCT))))
            return str(order.id)
        except Exception as exc:
            self.log(f"WARNING: could not place server stop for {pair}: {exc}. Bot will exit on its own stop.")
            return None

    def _manage_open(self):
        rows = self._rows("status='open'")
        if not rows:
            return
        try:
            positions = {p.symbol: p for p in self.client.get_all_positions()}
        except Exception as exc:
            self.log(f"Crypto position refresh failed: {exc}")
            return
        quotes = self._quotes([r["pair"] for r in rows])
        for row in rows:
            pair = row["pair"]
            pos = positions.get(position_symbol(pair))
            if pos is None:
                self._record_stop_exit(row)
                continue
            q = quotes.get(pair)
            if not q:
                continue
            price = q["bid"]  # what a sell would get
            entry = row["entry_price"]
            peak = max(row["peak_price"] or entry, price)
            if peak != row["peak_price"]:
                self._update(row["id"], peak_price=peak)

            if price >= entry * (1 + config.CRYPTO_TAKE_PROFIT_PCT) and not config.CRYPTO_LET_WINNERS_TRAIL:
                self._exit(row, pos, price, "TAKE PROFIT")
                continue
            if price <= (row["stop_price"] or 0):
                self._exit(row, pos, price, "STOP (bot)")  # server stop should beat us; this is the backup
                continue
            held_h = (time.time() - row["opened_at"]) / 3600
            if held_h >= config.CRYPTO_MAX_HOLD_HOURS and price < entry * (1 + config.CRYPTO_TRAIL_START_PCT):
                self._exit(row, pos, price, f"TIME EXIT ({held_h:.0f}h)")
                continue
            new_stop = round_px(trailing_stop(entry, peak, row["stop_price"] or 0))
            # Only touch the server order when the stop moves meaningfully (saves API calls).
            if new_stop > (row["stop_price"] or 0) * (1 + config.CRYPTO_STOP_UPDATE_MIN_PCT):
                self._raise_stop(row, new_stop)

    def _raise_stop(self, row, new_stop):
        try:
            if row["stop_order_id"]:
                self.client.replace_order_by_id(row["stop_order_id"], ReplaceOrderRequest(
                    stop_price=new_stop, limit_price=round_px(new_stop * (1 - config.CRYPTO_STOP_LIMIT_SLIPPAGE_PCT))))
            self._update(row["id"], stop_price=new_stop)
            label = "breakeven" if new_stop <= row["entry_price"] * 1.01 else "trailing"
            self.log(f"CRYPTO STOP UP ({label}): {row['pair']} stop -> ${new_stop:,.6g}")
        except Exception:
            # Replace isn't always allowed on crypto stops: cancel and place a fresh one instead.
            self._cancel_sells(row["pair"])
            qty = self._held_qty(row["pair"]) or row["qty"]
            stop_id = self._place_stop(row["pair"], qty, new_stop)
            self._update(row["id"], stop_order_id=stop_id, stop_price=new_stop)
            self.log(f"CRYPTO STOP UP (re-placed): {row['pair']} stop -> ${new_stop:,.6g}")

    def _cancel_sells(self, pair):
        try:
            for o in self.client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[pair])):
                if o.side == OrderSide.SELL:
                    self.client.cancel_order_by_id(o.id)
        except Exception as exc:
            self.log(f"Could not cancel crypto stop for {pair}: {exc}")
        for _ in range(10):
            time.sleep(0.15)
            if self._held_qty(pair) > 0:
                break

    def _exit(self, row, pos, price, reason):
        pair = row["pair"]
        self._cancel_sells(pair)
        qty = self._held_qty(pair) or round_qty(float(pos.qty))
        try:
            order = self.client.submit_order(MarketOrderRequest(
                symbol=pair, qty=qty, side=OrderSide.SELL, time_in_force=TimeInForce.IOC))
            for _ in range(10):
                order = self.client.get_order_by_id(order.id)
                if str(order.status.value) in ("filled", "canceled", "expired", "rejected"):
                    break
                time.sleep(0.2)
            exit_px = float(order.filled_avg_price or price)
        except Exception as exc:
            self.log(f"Crypto exit failed for {pair}: {exc}; restoring server stop")
            self._update(row["id"], stop_order_id=self._place_stop(pair, qty, row["stop_price"]))
            return
        pl = (exit_px - row["entry_price"]) * row["qty"]
        self._update(row["id"], status="closed", closed_at=time.time(), exit_price=exit_px,
                     exit_reason=reason, realized_pl=pl)
        self.log(f"CRYPTO EXIT ({reason}): {pair} @ ${exit_px:,.6g} | P&L {pl:+,.2f}")

    def _record_stop_exit(self, row):
        exit_px, reason = row["stop_price"], "SERVER STOP"
        try:
            if row["stop_order_id"]:
                o = self.client.get_order_by_id(row["stop_order_id"])
                if o.filled_avg_price:
                    exit_px = float(o.filled_avg_price)
                elif str(o.status.value) != "filled":
                    reason = "CLOSED OUTSIDE BOT"
        except Exception:
            pass
        pl = ((exit_px or row["entry_price"]) - row["entry_price"]) * row["qty"]
        self._update(row["id"], status="closed", closed_at=time.time(), exit_price=exit_px,
                     exit_reason=reason, realized_pl=pl)
        self.log(f"CRYPTO CLOSED ({reason}): {row['pair']} @ ${exit_px or 0:,.6g} | P&L {pl:+,.2f}")
