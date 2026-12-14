import os
import socket
import sqlite3
import sys
import time
from types import SimpleNamespace
from datetime import datetime, timedelta
import pandas as pd

import agents
import broker
import config
import database
import engine
import indicators
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

# --- Configuration & Client Initialization ---
ALPACA_API_KEY = config.API_KEY
ALPACA_SECRET_KEY = config.SECRET_KEY

trading_broker = broker.create_broker(ALPACA_API_KEY, ALPACA_SECRET_KEY)
data_client = StockHistoricalDataClient(config.DATA_API_KEY, config.DATA_SECRET_KEY)

TARGET_WATCHLIST = config.TARGET_WATCHLIST

DB_NAME = database.DB_NAME

WEEKLY_STATE = {
    "week_key": None,
    "start_equity": None,
}

POSITION_STATE = {}


LOG_KEEP_ROWS = 2000       # dashboard "Bot Logs" history (was 50: a busy hour pushed out trades)
LOG_PRUNE_EVERY = 100      # prune in batches instead of on every insert
_log_writes = 0


def log_bot_activity(message_text: str):
    """Sanitize and persist activity logs to SQLite and console."""
    global _log_writes
    safe_text = ''.join(ch for ch in message_text if ord(ch) < 128).strip()
    try:
        with sqlite3.connect(DB_NAME, timeout=30) as conn:
            t_stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn.execute("INSERT INTO bot_logs (timestamp, message) VALUES (?, ?)", (t_stamp, safe_text))
            _log_writes += 1
            if _log_writes % LOG_PRUNE_EVERY == 1:
                conn.execute("DELETE FROM bot_logs WHERE id <= (SELECT MAX(id) FROM bot_logs) - ?", (LOG_KEEP_ROWS,))
    except Exception as exc:
        print(f"[Log Write Error] {exc}")
    print(f"[TradotX Pulse] {safe_text}")


def get_open_position_qty_map() -> dict:
    """Fetch active portfolio positions from broker."""
    qty_map = {}
    try:
        positions = trading_broker.get_all_positions() or []
        for pos in positions:
            symbol = str(getattr(pos, 'symbol', '')).upper()
            qty = abs(float(getattr(pos, 'qty', 0) or 0))
            if symbol and qty > 0:
                avg_entry = float(getattr(pos, 'avg_entry_price', 0) or 0)
                qty_map[symbol] = {"qty": qty, "avg_entry": avg_entry}
    except Exception as exc:
        log_bot_activity(f"⚠️ Could not refresh open positions snapshot: {exc}")
    return qty_map


def evaluate_weekly_governor(account_info) -> tuple[bool, str, str]:
    """Halt trading or enter defensive mode if weekly risk parameters are breached."""
    if not config.ENABLE_WEEKLY_GOVERNOR:
        return True, "governor-disabled", "normal"

    now = datetime.now()
    year, week_num, _ = now.isocalendar()
    week_key = f"{year}-W{week_num:02d}"
    equity = float(getattr(account_info, "equity", config.BASE_CAPITAL) or config.BASE_CAPITAL)

    if WEEKLY_STATE["week_key"] != week_key or WEEKLY_STATE["start_equity"] is None:
        WEEKLY_STATE["week_key"] = week_key
        WEEKLY_STATE["start_equity"] = equity
        return True, "weekly-reset", "normal"

    start_equity = float(WEEKLY_STATE["start_equity"])
    weekly_pnl = equity - start_equity

    capital_ref = equity if config.COMPOUND_WITH_EQUITY else config.BASE_CAPITAL
    target_weekly_pnl = capital_ref * config.TARGET_WEEKLY_RETURN_PCT * config.WEEKLY_PROFIT_LOCK_MULTIPLIER
    max_weekly_drawdown = capital_ref * config.MAX_WEEKLY_DRAWDOWN_PCT

    if config.BLOCK_NEW_ENTRIES_AFTER_PROFIT_LOCK and weekly_pnl >= target_weekly_pnl:
        return False, f"profit-locked (+${weekly_pnl:,.2f})", "locked"

    if config.BLOCK_NEW_ENTRIES_AFTER_DRAWDOWN and weekly_pnl <= -max_weekly_drawdown:
        return False, f"drawdown-brake active (-${abs(weekly_pnl):,.2f})", "locked"

    defensive_trigger = -target_weekly_pnl * config.DEFENSIVE_MODE_TRIGGER_PCT
    if weekly_pnl <= defensive_trigger:
        return True, f"defensive-mode active (${weekly_pnl:,.2f})", "defensive"

    return True, "within-risk-limits", "normal"


def _execute_order_exit(symbol: str, qty: float, price: float, reason_tag: str, 
                         account_info, market_clock, pending_exits: set, pos_map: dict) -> bool:
    """Consolidated single-exit pipeline eliminating duplicate boilerplate blocks."""
    if not engine.can_execute_exit_order(account_info, market_clock):
        log_bot_activity(f"🛑 Exit order blocked by compliance/market clock for {symbol} at ${price:,.2f}.")
        return False

    if not config.ENABLE_LIVE_TRADING:
        log_bot_activity(f"🧪 [Paper-Safe] Exit condition matched ({reason_tag}) for {symbol} at ${price:,.2f}. Live routing paused.")
        return False

    order = trading_broker.submit_exit_order(symbol, qty)
    pending_exits.add(symbol)
    pos_map[symbol] = {"qty": 0.0, "avg_entry": 0.0}
    POSITION_STATE.pop(symbol, None)
    
    order_id = getattr(order, 'id', 'N/A')
    log_bot_activity(f"{reason_tag}: {symbol} exited {qty:g} shares at ${price:,.2f} | order_id={order_id}")
    return True


MARKET_STRESS = {"date": None, "stressed": False}


def swing_stress_active() -> bool:
    """Daily SPY stress check (cached per day): drawdown from the 60-day high or high volatility,
    measured to the prior close."""
    if not config.SWING_STRESS_PAUSE:
        return False
    today = datetime.now().date()
    if MARKET_STRESS["date"] == today:
        return MARKET_STRESS["stressed"]
    try:
        req = StockBarsRequest(symbol_or_symbols="SPY", timeframe=TimeFrame.Day,
                               start=datetime.now() - timedelta(days=130))
        bars = data_client.get_stock_bars(req).df
        closes = bars.xs("SPY", level="symbol")["close"] if isinstance(bars.index, pd.MultiIndex) else bars["close"]
        closes = closes[closes.index.tz_convert("America/New_York").date < today]  # prior closes only
        stressed, dd, vol = indicators.market_stress(closes)
    except Exception as exc:
        log_bot_activity(f"Market stress check failed, entries allowed: {exc}")
        return False
    MARKET_STRESS.update(date=today, stressed=stressed)
    state = "ON: no new swing entries" if stressed else "off"
    log_bot_activity(f"Stress pause {state} (SPY {dd * 100:+.1f}% from 60-day high, 20-day vol {vol * 100:.0f}%)")
    return stressed


BAR_CACHE = {"at": 0.0, "day": None, "data": {}}
BAR_CACHE_SEC = 900  # daily bars barely change intraday; refresh history every 15 min, prices every cycle


def get_swing_bars(symbols: list[str], live: bool = True) -> dict[str, pd.DataFrame]:
    """Daily history (cached 15 min) with the latest trade price overlaid on today's bar.
    One light latest-trade call per cycle instead of 120 days x 40 symbols of bars every 30s."""
    today = datetime.now().date()
    if not BAR_CACHE["data"] or BAR_CACHE["day"] != today or time.time() - BAR_CACHE["at"] > BAR_CACHE_SEC:
        fresh = fetch_historical_bars(symbols)
        if fresh:
            BAR_CACHE.update(at=time.time(), day=today, data=fresh)
    data = {s: df.copy() for s, df in BAR_CACHE["data"].items()}
    if not live:
        return data  # market closed: keep the official close, not after-hours prints
    try:
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockLatestTradeRequest
        trades = data_client.get_stock_latest_trade(StockLatestTradeRequest(
            symbol_or_symbols=list(data), feed=DataFeed(config.DATA_FEED)))
    except Exception:
        return data  # fall back to the cached bars' closes
    for sym, tr in (trades or {}).items():
        df = data.get(sym)
        if df is None or df.empty or not getattr(tr, "price", None):
            continue
        last_day = df.index[-1].tz_convert("America/New_York").date()
        if pd.Timestamp(tr.timestamp).tz_convert("America/New_York").date() != last_day:
            continue  # a new session's first trade before the bar exists: wait for the next history refresh
        i = df.index[-1]
        price = float(tr.price)
        df.loc[i, "close"] = price
        df.loc[i, "high"] = max(float(df.loc[i, "high"]), price)
        df.loc[i, "low"] = min(float(df.loc[i, "low"]), price)
    return data


def fetch_historical_bars(symbols: list[str]) -> dict[str, pd.DataFrame]:
    """Batch-fetch market data across target symbols to minimize API roundtrips."""
    lookback = datetime.now() - timedelta(days=120)
    data_map = {}
    
    try:
        req = StockBarsRequest(symbol_or_symbols=symbols, timeframe=TimeFrame.Day, start=lookback)
        bars = data_client.get_stock_bars(req)
        
        if bars.df.empty:
            return {}

        is_multi_symbol = isinstance(bars.df.index, pd.MultiIndex) and 'symbol' in bars.df.index.names
        for sym in symbols:
            try:
                if is_multi_symbol:
                    if sym in bars.df.index.get_level_values('symbol').unique():
                        data_map[sym] = bars.df.xs(sym, level='symbol').copy()
                else:
                    data_map[sym] = bars.df.copy()
            except KeyError:
                continue
    except Exception as exc:
        log_bot_activity(f"⚠️ Error batching market tape: {exc}")
        
    return data_map


PULSE_STATE = {"hour": None, "summary": None}


def _log_pulse(summary: str):
    """Log the swing heartbeat once an hour, or when its state changes, instead of every 30s."""
    hour = datetime.now().strftime("%Y-%m-%d %H")
    if PULSE_STATE["hour"] != hour or PULSE_STATE["summary"] != summary:
        PULSE_STATE.update(hour=hour, summary=summary)
        log_bot_activity(summary)


def _entry_time(symbol: str) -> datetime:
    """When we bought a held symbol (from the trades table), so hold-time rules survive restarts."""
    try:
        with sqlite3.connect(DB_NAME, timeout=10) as conn:
            row = conn.execute("SELECT MAX(timestamp) FROM trades WHERE symbol=?", (symbol,)).fetchone()
        if row and row[0]:
            return datetime.fromisoformat(str(row[0])) + datetime.now().astimezone().utcoffset()  # stored in UTC
    except (sqlite3.Error, ValueError):
        pass
    return datetime.now()


def run_trading_strategy_cycle(market_clock=None):
    """Main strategy execution loop."""
    time_str = datetime.now().strftime('%H:%M:%S')

    open_pos_map = get_open_position_qty_map()
    pending_exit_symbols = trading_broker.get_open_exit_order_symbols() if open_pos_map else set()
    account_info = trading_broker.get_account()
    market_clock = market_clock or trading_broker.get_clock()

    can_open_entries, guard_reason, risk_mode = evaluate_weekly_governor(account_info)
    stressed = can_open_entries and swing_stress_active()
    if stressed:
        can_open_entries = False
    _log_pulse(f"Swing check: {len(TARGET_WATCHLIST)} symbols, {len(open_pos_map)} held, entries "
               + ("open" if can_open_entries else f"paused ({'market stress' if stressed else guard_reason})"))
    bars_data = get_swing_bars(TARGET_WATCHLIST, live=bool(getattr(market_clock, "is_open", False)))
    import uptrend
    import reversal
    other_owned = uptrend.owned_symbols() | uptrend._momentum_symbols() | reversal.owned_symbols()  # own strategies
    open_position_count = sum(1 for sym, p in open_pos_map.items() if p.get("qty", 0) > 0 and sym not in other_owned)
    swing_setups = []  # stocks passing every buy check this cycle, for the agent board

    with sqlite3.connect(DB_NAME, timeout=30) as conn:
        cur = conn.cursor()

        for symbol in TARGET_WATCHLIST:
            df = bars_data.get(symbol)
            if df is None or df.empty:
                continue

            try:
                df = indicators.calculate_technical_indicators(df)
                current_price = float(df.iloc[-1]['close'])
                atr = float(df.iloc[-1].get('atr', 0.0) or 0.0)
                symbol_regime = indicators.detect_market_regime(df)

                # Persist live quote
                cur.execute("""
                    INSERT INTO live_prices (symbol, price, last_update)
                    VALUES (?, ?, ?)
                    ON CONFLICT(symbol) DO UPDATE SET price=excluded.price, last_update=excluded.last_update
                """, (symbol, current_price, time_str))

                if symbol in other_owned:
                    continue

                pos_info = open_pos_map.get(symbol, {"qty": 0.0, "avg_entry": 0.0})
                held_qty = float(pos_info["qty"])
                avg_entry = float(pos_info["avg_entry"])

                # --- 1. Position Management & Exit Rules ---
                if held_qty > 0:
                    if symbol in pending_exit_symbols:
                        continue

                    state = POSITION_STATE.setdefault(symbol, {
                        "entry_time": _entry_time(symbol), 
                        "peak_price": current_price, 
                        "breakeven_armed": False
                    })
                    state["peak_price"] = max(state.get("peak_price", current_price), current_price)

                    initial_stop = avg_entry * (1.0 - float(config.EXIT_INITIAL_STOP_PCT))
                    be_trigger = avg_entry * (1.0 + float(config.EXIT_BREAKEVEN_TRIGGER_PCT))

                    if state["peak_price"] >= be_trigger:
                        state["breakeven_armed"] = True

                    # Check 1: Stop-loss trigger
                    if current_price <= initial_stop:
                        if _execute_order_exit(symbol, held_qty, current_price, "🛡️ INITIAL STOP", 
                                               account_info, market_clock, pending_exit_symbols, open_pos_map):
                            open_position_count = max(0, open_position_count - 1)
                        continue

                    # Check 2: Breakeven defense
                    if state.get("breakeven_armed") and current_price <= avg_entry:
                        if _execute_order_exit(symbol, held_qty, current_price, "🎯 BREAKEVEN EXIT", 
                                               account_info, market_clock, pending_exit_symbols, open_pos_map):
                            open_position_count = max(0, open_position_count - 1)
                        continue

                    # Check 3: Max holding time stop
                    held_minutes = (datetime.now() - state["entry_time"]).total_seconds() / 60.0
                    max_minutes = float(config.MAX_HOLD_DAYS) * 1440.0
                    if held_minutes >= max_minutes and (current_price < avg_entry or indicators.is_exit_setup(df, regime=symbol_regime, risk_mode=risk_mode)):
                        if _execute_order_exit(symbol, held_qty, current_price, f"⏱️ TIMEOUT EXIT ({held_minutes:.0f}m)", 
                                               account_info, market_clock, pending_exit_symbols, open_pos_map):
                            open_position_count = max(0, open_position_count - 1)
                        continue

                    # Check 4: Profit-run momentum continuation
                    if indicators.should_hold_for_profit_run(df=df, entry_price=avg_entry, current_price=current_price,
                                                             atr=atr, peak_price=state["peak_price"]):
                        continue

                    # Check 5: Indicator exit setup
                    if indicators.is_exit_setup(df, regime=symbol_regime, risk_mode=risk_mode):
                        if _execute_order_exit(symbol, held_qty, current_price, "✅ SIGNAL EXIT", 
                                               account_info, market_clock, pending_exit_symbols, open_pos_map):
                            open_position_count = max(0, open_position_count - 1)
                        continue

                # --- 2. Entry Evaluation ---
                setup_ok = ((symbol_regime != "bear" or config.ALLOW_BEAR_ENTRIES)
                            and indicators.is_high_probability_setup(df, regime=symbol_regime, risk_mode=risk_mode))
                if setup_ok and held_qty <= 0:
                    last = df.iloc[-1]
                    swing_setups.append({"symbol": symbol, "price": current_price, "rsi": float(last["rsi"]),
                                         "rvol": float(last["rvol"]), "regime": symbol_regime})
                # Blocked only by the stress pause: a setup may still go through as a small probe trade.
                probe_mode = not can_open_entries and stressed
                if not can_open_entries and not probe_mode:
                    continue

                if not engine.can_open_new_position(open_position_count):
                    continue

                if not setup_ok:
                    continue

                if not engine.can_execute_order(account_info, market_clock):
                    continue

                if not config.ENABLE_LIVE_TRADING:
                    log_bot_activity(f"🧪 [Paper-Safe] Setup detected for {symbol} at ${current_price:,.2f}. Live entry disabled.")
                    continue

                max_notional = None
                if probe_mode:
                    import probes
                    pstat = probes.status(trading_broker.client, float(account_info.equity), open_pos_map.keys())
                    ok, why = pstat["allow"]["swing"]
                    if not ok:
                        continue
                    max_notional = probes.budget(float(account_info.equity))

                order = trading_broker.submit_entry_order(symbol, current_price, atr, account_info, market_clock,
                                                          max_notional=max_notional)
                if not order:
                    continue
                if probe_mode:
                    probes.record("swing", symbol, order.id, current_price, float(order.qty or 0), "market stress")
                    log_bot_activity(f"🔬 PROBE (swing, blocked by market stress): {symbol} {float(order.qty or 0):g} shs "
                                     f"@ ${current_price:,.2f}")

                open_position_count += 1
                qty_submitted = float(order.qty or 0)
                open_pos_map[symbol] = {"qty": qty_submitted, "avg_entry": current_price}
                POSITION_STATE[symbol] = {
                    "peak_price": current_price, 
                    "entry_time": datetime.now(), 
                    "breakeven_armed": False
                }

                tp = float(getattr(order, 'take_profit', None) or current_price)
                sl = float(getattr(order, 'stop_loss', None) or current_price)

                database.log_trade_execution(order.id, symbol, qty_submitted, current_price, tp, sl)
                log_bot_activity(f"🎯 ENTRY EXECUTED: {symbol} [{symbol_regime}/{risk_mode}] {qty_submitted} shs @ ${current_price:,.2f} | TP=${tp:,.2f} | SL=${sl:,.2f}")

            except Exception as exc:
                err_msg = str(exc).lower()
                if "insufficient buying power" in err_msg:
                    log_bot_activity(f"🧯 Entry skipped for {symbol}: Insufficient buying power.")
                else:
                    log_bot_activity(f"⚠️ Error processing {symbol}: {exc}")

    _publish_swing(swing_setups, market_clock, can_open_entries, stressed, guard_reason, risk_mode,
                   open_position_count)


def _publish_swing(setups, clock, can_open_entries, stressed, guard_reason, risk_mode, held):
    n = len(TARGET_WATCHLIST)
    pick = agents.best_swing(setups)
    if not can_open_entries:
        state = "paused"
        detail = ("Market stress: new buys paused, only a small probe trade can go through" if stressed
                  else f"New buys paused: {guard_reason}")
    elif not getattr(clock, "is_open", False):
        state, detail = "waiting", f"Market closed: checking {n} stocks every 15 min on the last close; buys 9:30–4:00 ET"
    elif pick:
        state, detail = "ready", f"{len(setups)} of {n} watchlist stocks pass every buy check"
    else:
        state, detail = ("holding" if held else "hunting"), f"Watching {n} stocks; none passes every buy check yet"
    agents.publish("swing", state, detail, pick, holding=held)
    agents.publish("manager", "ready" if can_open_entries else "paused", guard_reason or "",
                   extra={"entries_open": bool(can_open_entries), "risk_mode": risk_mode, "stressed": bool(stressed)})


AGENT_PUBLISH = {"at": 0.0}


def publish_agents(clock, momentum_strategy, uptrend_strategy, reversal_strategy, crypto_strategy):
    """Every 15s, each agent's state and #1 setup for the dashboard's agent board (swing reports itself)."""
    if time.time() - AGENT_PUBLISH["at"] < 15:
        return
    AGENT_PUBLISH["at"] = time.time()
    now_et = pd.Timestamp(clock.timestamp).tz_convert("America/New_York")
    today, hhmm = now_et.date(), now_et.strftime("%H:%M")
    import probes
    import reversal
    import uptrend

    def momentum():
        if not momentum_strategy:
            return agents.publish("momentum", "off", "Turned off (TRADOTX_MOMENTUM_ENABLED=false)"
                                  if not config.MOMENTUM_ENABLED else "Didn't start; see the log")
        held = len(momentum_strategy._rows("trade_date=? AND status IN ('pending','open')", (today.isoformat(),)))
        window = f"{config.MOMENTUM_ENTRY_START}–{config.MOMENTUM_ENTRY_END} ET"
        scanning = clock.is_open and "09:30" <= hhmm < config.MOMENTUM_ENTRY_END
        short = momentum_strategy.shortlist if scanning else []
        pick = None
        if short:
            c = short[0]
            pick = {"symbol": c.symbol,
                    "setup": f"Top gapper · {'above' if c.price >= c.vwap else 'below'} VWAP · "
                             f"{c.price / c.day_high * 100:.0f}% of the day's high" if c.day_high else "Top gapper",
                    "metric": f"+{c.gap_pct * 100:.1f}% today · ${c.price:,.2f} · "
                              f"${c.est_dollar_volume / 1e6:,.1f}M traded"}
        if not clock.is_open:
            state, detail = ("holding" if held else "waiting"), f"Market closed. Entries run {window}."
        elif not momentum_strategy.can_trade():
            state, detail = "paused", "EV model shows no positive edge for any gap size, so it isn't scanning"
        elif not scanning:
            state = "holding" if held else "waiting"
            detail = f"Entry window {window} is over; sells by {config.MOMENTUM_FLATTEN_AT} ET"
        else:
            state = "ready" if pick else "hunting"
            detail = (f"{len(short)} stocks pass the gap filters" if short
                      else "No stock passes the gap filters yet")
        agents.publish("momentum", state, detail, pick, holding=held)

    def steady():
        model = uptrend.load_model()
        ok, why = uptrend.gate(model, today)
        active = uptrend.rows("status IN ('pending','open','closing')")
        exclude = {r["symbol"] for r in active} | uptrend._momentum_symbols() | reversal.owned_symbols()
        cands = uptrend.candidates(model, exclude) if model else []
        pick = None
        if cands:
            t = cands[0]
            odds = (t.get("odds") or {}).get("1 month", {}).get("p_up")
            pick = {"symbol": t["symbol"], "setup": f"Rank #{t['rank']} of {len(model['top'])} steady climbers",
                    "metric": f"${t['price']:,.2f} · 12-month {t['r12_1'] * 100:+.0f}% · "
                              + (f"rose in a month {odds * 100:.0f}% of the time" if odds else
                                 f"volatility {t['vol'] * 100:.0f}%/yr")}
        slots = config.UPTREND_MAX_POSITIONS
        if not uptrend_strategy:
            state, detail = "off", ("Turned off (TRADOTX_UPTREND_ENABLED=false)" if not config.UPTREND_ENABLED
                                    else "Didn't start; see the log")
        elif not ok:
            state, detail = "paused", f"New buys paused: {why}"
        elif len(active) >= slots:
            state, detail = "holding", f"All {slots} slots used"
        elif not clock.is_open or hhmm < config.UPTREND_ENTRY_AFTER:
            state, detail = "waiting", f"{len(active)}/{slots} slots used · buys after {config.UPTREND_ENTRY_AFTER} ET"
        else:
            state = "ready" if pick else "hunting"
            detail = f"{len(active)}/{slots} slots used · list as of {model.get('as_of')}"
        agents.publish("uptrend", state, detail, pick, holding=len(active))

    def q1():
        picks = reversal.load_json(reversal.PICKS_PATH)
        research = reversal.load_json(reversal.QUEUE_PATH)
        sessions = reversal_strategy.sessions(today) if reversal_strategy else []
        ok, why = reversal.gate(picks, research, today, sessions)
        active = reversal.rows(f"status IN ({','.join('?' * len(reversal.ACTIVE))})", reversal.ACTIVE)
        chosen = reversal.choose((picks or {}).get("picks", []), reversal.owned_symbols(), 1)
        pick = None
        if chosen:
            p = chosen[0]
            pick = {"symbol": p["symbol"], "setup": ("Next basket · " if active else "")
                    + f"Biggest 5-day drop still above its 200-day average (#{p['rank']})",
                    "metric": f"{p['r5'] * 100:+.1f}% in 5 days · ${p['price']:,.2f} at the {picks['as_of']} close"}
        if not reversal_strategy:
            state, detail = "off", ("Turned off (TRADOTX_REVERSAL_ENABLED=false)" if not config.REVERSAL_ENABLED
                                    else "Didn't start; see the log")
        elif active:
            state, detail = "holding", (f"Holding the basket from {active[0]['basket']}; sells after "
                                        f"{config.REVERSAL_TRADE_AFTER} ET on {active[0]['exit_due']}")
        elif not ok:
            state, detail = "paused", f"New baskets paused: {why}"
        elif clock.is_open and reversal.in_window(now_et.time()):
            state, detail = ("ready" if pick else "hunting"), f"Buying today's {config.REVERSAL_TOP_N}-stock basket"
        else:
            state, detail = "waiting", f"Buys a {config.REVERSAL_TOP_N}-stock basket after {config.REVERSAL_TRADE_AFTER} ET"
        agents.publish("reversal", state, detail, pick, holding=len(active))

    def crypto():
        if not crypto_strategy:
            return agents.publish("crypto", "off", "Turned off (TRADOTX_CRYPTO_ENABLED=false)"
                                  if not config.CRYPTO_ENABLED else "Didn't start; see the log")
        held = len(crypto_strategy._rows("status='open'"))
        hits, sig = crypto_strategy.shortlist, crypto_strategy.signals
        pick = None
        if hits and hits[0] in sig:
            s = sig[hits[0]]
            pick = {"symbol": hits[0], "setup": "Breaking its 4-hour high on rising volume",
                    "metric": f"{s['change_24h'] * 100:+.1f}% in 24h · volume {s['volume_ratio']:.1f}× · "
                              f"spread {s['spread'] * 100:.2f}%"}
        state = "ready" if pick else ("holding" if held else "hunting")
        agents.publish("crypto", state, f"{len(sig)} pairs checked · {len(hits)} breaking out", pick, holding=held)

    def probe():
        if not config.PROBES_ENABLED:
            return agents.publish("probes", "off", "Turned off (TRADOTX_PROBES_ENABLED=false)")
        todays = probes.rows("entry_date=?", (today.isoformat(),))
        if todays:
            r = todays[-1]
            pick = {"symbol": r["symbol"], "setup": f"{r['strategy'].title()} setup blocked by {r['blocked_by']}, "
                                                    "let through at a small size",
                    "metric": f"{float(r['qty'] or 0):g} shares @ ${float(r['price'] or 0):,.2f}"}
            return agents.publish("probes", "holding", f"{len(todays)} probe trade(s) today", pick,
                                  holding=len(todays))
        agents.publish("probes", "hunting" if clock.is_open else "waiting",
                       f"Watching for a blocked setup (at most {config.PROBE_MAX_PER_DAY} per agent a day)")

    for key, fn in (("momentum", momentum), ("uptrend", steady), ("reversal", q1), ("crypto", crypto),
                    ("probes", probe)):
        try:
            fn()
        except Exception as exc:
            agents.publish(key, "error", f"Couldn't read its state: {exc}"[:240])


def build_momentum_strategy():
    """Market-wide gainer strategy: uses Alpaca's screener and live quote stream."""
    if not config.MOMENTUM_ENABLED:
        return None
    import momentum
    import quote_stream
    import scanner

    market_scanner = scanner.MarketScanner(ALPACA_API_KEY, ALPACA_SECRET_KEY,
                                           config.DATA_API_KEY, config.DATA_SECRET_KEY, log=log_bot_activity)
    market_scanner.refresh_universe(force=True)
    stream = quote_stream.QuoteStream(config.DATA_API_KEY, config.DATA_SECRET_KEY, log=log_bot_activity)
    stream.start()
    return momentum.MomentumStrategy(trading_broker.client, market_scanner, stream,
                                     log_bot_activity, TARGET_WATCHLIST)


def build_crypto_strategy():
    if not config.CRYPTO_ENABLED:
        return None
    import crypto
    return crypto.CryptoStrategy(trading_broker.client, config.DATA_API_KEY, config.DATA_SECRET_KEY, log_bot_activity)


def build_uptrend_strategy():
    if not config.UPTREND_ENABLED:
        return None
    import uptrend
    return uptrend.UptrendStrategy(trading_broker.client, data_client, log_bot_activity)


def build_reversal_strategy():
    if not config.REVERSAL_ENABLED:
        return None
    import reversal
    return reversal.ReversalStrategy(trading_broker.client, data_client, log_bot_activity)


def run_reversal_tick(strategy, market_clock):
    account_info = trading_broker.get_account()
    can_open_entries, _, _ = evaluate_weekly_governor(account_info)
    can_open_entries = (can_open_entries and config.ENABLE_LIVE_TRADING
                        and engine.can_execute_order(account_info, market_clock))
    strategy.tick(account_info, market_clock, can_open_entries)


def run_uptrend_tick(strategy, market_clock):
    account_info = trading_broker.get_account()
    can_open_entries, _, _ = evaluate_weekly_governor(account_info)
    can_open_entries = (can_open_entries and config.ENABLE_LIVE_TRADING
                        and engine.can_execute_order(account_info, market_clock))
    if can_open_entries and config.UPTREND_STRESS_PAUSE and swing_stress_active():
        can_open_entries = False
    strategy.tick(account_info, market_clock, can_open_entries)


def run_crypto_tick(strategy):
    account_info = trading_broker.get_account()
    governor_ok, _, _ = evaluate_weekly_governor(account_info)  # account-level weekly limits still apply
    strategy.tick(account_info, governor_ok)


def run_momentum_tick(strategy, market_clock):
    account_info = trading_broker.get_account()
    can_open_entries, _, _ = evaluate_weekly_governor(account_info)
    can_open_entries = can_open_entries and engine.can_execute_order(account_info, market_clock)
    strategy.tick(account_info, market_clock, can_open_entries)


class MarketClock:
    """Caches Alpaca's clock and works out open/closed locally from next_open/next_close,
    so the loop doesn't spend an API call per tick just to ask whether the market is open."""

    REFRESH_SEC = 300

    def __init__(self):
        self._clock = None
        self._fetched = 0.0

    def _now(self):
        return datetime.now(tz=self._clock.next_open.tzinfo) if self._clock else datetime.now()

    def current(self):
        stale = time.time() - self._fetched > self.REFRESH_SEC
        crossed = self._clock is not None and self._now() >= (
            self._clock.next_close if self._clock.is_open else self._clock.next_open)
        if self._clock is None or stale or crossed:
            self._clock = trading_broker.get_clock()
            self._fetched = time.time()
        return SimpleNamespace(is_open=bool(self._clock.is_open), timestamp=self._now(),
                               next_open=self._clock.next_open, next_close=self._clock.next_close)


def acquire_single_instance_lock():
    """Bind (never listen on) a localhost port as a process-wide lock; a second bot exits
    instead of double-trading. Windows releases the port automatically if the bot dies."""
    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        lock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        lock.bind(("127.0.0.1", config.BOT_LOCK_PORT))
    except OSError:
        return None
    return lock


LOG_MAX_BYTES = 5_000_000


def route_output_to_logfile():
    """Under pythonw (no console) stdout is None; send prints to a size-capped log file instead."""
    if sys.stdout is not None and not getattr(sys.stdout, "_tradotx_log", False):
        return
    import paths
    path = paths.LOGS / "bot.log"
    if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
        if getattr(sys.stdout, "_tradotx_log", False):
            sys.stdout.close()
        os.replace(path, str(path) + ".1")  # keep one previous file; at most ~10 MB on disk
    if getattr(sys.stdout, "_tradotx_log", False) and not sys.stdout.closed:
        return
    f = open(path, "a", buffering=1, encoding="utf-8")
    f._tradotx_log = True
    sys.stdout = sys.stderr = f


def write_heartbeat(market_open: bool, started_at: str):
    try:
        with sqlite3.connect(DB_NAME, timeout=10) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS bot_status (
                id INTEGER PRIMARY KEY CHECK (id = 1), pid INTEGER, started_at TEXT,
                last_beat REAL, market_open INTEGER)""")
            conn.execute("INSERT OR REPLACE INTO bot_status VALUES (1, ?, ?, ?, ?)",
                         (os.getpid(), started_at, time.time(), int(market_open)))
    except sqlite3.Error:
        pass


TOP_ODDS_JOB = {"thread": None, "last_try": None}


def maybe_refresh_top_odds(market_open: bool):
    """Rebuild the Top-10 rankings once per weekday after the close, in the background."""
    import threading
    from pathlib import Path
    now_et = pd.Timestamp.now(tz="America/New_York")
    if market_open or now_et.weekday() >= 5 or now_et.hour < 17:
        return
    today = now_et.date().isoformat()
    job = TOP_ODDS_JOB
    if job["last_try"] == today or (job["thread"] and job["thread"].is_alive()):
        return
    path = Path(__file__).resolve().parent / "models" / "top_odds.json"
    try:
        import json
        if path.exists() and json.loads(path.read_text(encoding="utf-8")).get("as_of", "")[:10] >= today:
            job["last_try"] = today
            return
    except Exception:
        pass
    job["last_try"] = today

    def work():
        try:
            from research import top_odds
            for key in top_odds.PROFILES:
                model = top_odds.run(key, log=lambda m: None)
                log_bot_activity(f"{model['title']} list refreshed: {', '.join(t['symbol'] for t in model['top'])}")
        except Exception as exc:
            log_bot_activity(f"Top-10 ranking refresh failed (will retry tomorrow): {exc}")
        try:
            import weekly_watchlist  # reuses the 5-year prices the Top-10 run just cached
            weekly_watchlist.build(log=log_bot_activity)
        except Exception as exc:
            log_bot_activity(f"Weekly watchlist build failed (will retry tomorrow): {exc}")

    job["thread"] = threading.Thread(target=work, name="top-odds", daemon=True)
    job["thread"].start()


LOOKUP_SNAPSHOT_JOB = {"done": None, "thread": None}


def maybe_snapshot_lookups(clock):
    """Re-assess every saved Ticker Lookup once per trading day between 9:45 and 10:00 ET, 15 minutes into the
    session, so the Recent lookups table shows how each stock has opened (live IEX prices, volume by pace)."""
    import threading
    import lookup_cache
    import lookup_engine
    if not clock.is_open:
        return
    now_et = pd.Timestamp.now(tz="America/New_York")
    if not (lookup_engine.SNAPSHOT_START <= now_et.time() < lookup_engine.SNAPSHOT_END):
        return
    today = now_et.date().isoformat()
    job = LOOKUP_SNAPSHOT_JOB
    if job["done"] == today or (job["thread"] and job["thread"].is_alive()):
        return
    job["done"] = today
    next_open = getattr(clock, "next_open", None)

    def work():
        try:
            import weekly_watchlist
            weekly_watchlist.refresh_live(data_client, next_open, log=log_bot_activity)
        except Exception as exc:
            log_bot_activity(f"Weekly watchlist live refresh failed: {exc}")
        rows = lookup_cache.recent(limit=lookup_engine.SNAPSHOT_LIMIT)
        failed = []
        for r in rows:
            sym = r["symbol"]
            try:
                payload, err = lookup_engine.assess_symbol(data_client, sym, True, next_open)
                if payload:
                    lookup_cache.put(sym, payload, payload["fresh_until"], keep_search=True)
                else:
                    failed.append(sym)
            except Exception:
                failed.append(sym)
            time.sleep(0.5)  # stay well under the data API's rate limit
        msg = f"Morning lookup snapshot: re-assessed {len(rows) - len(failed)} of {len(rows)} saved tickers"
        log_bot_activity(msg + (f" (failed: {', '.join(failed)})" if failed else ""))

    job["thread"] = threading.Thread(target=work, name="lookup-snapshot", daemon=True)
    job["thread"].start()


RESEARCH_JOB = {"last_try": None, "thread": None}


def maybe_run_research_queue(market_open: bool):
    """Re-score every research idea once per weekday evening (after the Top-10 refresh, sharing its data)."""
    import threading
    now_et = pd.Timestamp.now(tz="America/New_York")
    if market_open or now_et.weekday() >= 5 or now_et.hour < 18:
        return
    today = now_et.date().isoformat()
    job = RESEARCH_JOB
    if job["last_try"] == today or (job["thread"] and job["thread"].is_alive()):
        return
    if TOP_ODDS_JOB["thread"] and TOP_ODDS_JOB["thread"].is_alive():
        return  # let the Top-10 refresh finish first; it downloads the same bars
    job["last_try"] = today

    def work():
        try:
            from research import queue
            res = queue.run(log=lambda m: None)
            good = [i["id"] for i in res["ideas"] if i.get("verdict") == "Beats SPY"]
            log_bot_activity(f"Research queue: {sum(1 for i in res['ideas'] if i.get('status') == 'done')} ideas "
                             f"re-scored vs SPY; beating SPY on held-out data: {', '.join(good) or 'none'}")
        except Exception as exc:
            log_bot_activity(f"Research queue failed (will retry tomorrow): {exc}")

    job["thread"] = threading.Thread(target=work, name="research-queue", daemon=True)
    job["thread"].start()


SIM_JOB = {"last_try": None, "thread": None}


def maybe_run_session_sim(market_open: bool):
    """After each close, replay the day's momentum setups in 4 sessions for the Results tab (no orders)."""
    import threading
    import session_sim
    if not config.SIM_ENABLED or market_open:
        return
    now_et = pd.Timestamp.now(tz="America/New_York")
    ready = session_sim.latest_ready_day(now_et).isoformat()
    job = SIM_JOB
    if job["last_try"] == ready or (job["thread"] and job["thread"].is_alive()):
        return
    job["last_try"] = ready

    def work():
        try:
            added = session_sim.run(log=lambda m: None)
            if added:
                d = session_sim.days()
                last = d.iloc[-1]
                log_bot_activity(f"Session simulator: {added} day(s) replayed; {last['day']} would have made "
                                 f"{last['pnl']:+,.2f} USD on {int(last['trades'])} simulated trades")
        except Exception as exc:
            log_bot_activity(f"Session simulator failed (will retry tomorrow): {exc}")

    job["thread"] = threading.Thread(target=work, name="session-sim", daemon=True)
    job["thread"].start()


def next_sleep(clock, momentum_strategy=None) -> float:
    """Fast ticks only while momentum entries are live and allowed; slow everywhere else."""
    if not clock.is_open:
        until_open = (clock.next_open - clock.timestamp).total_seconds()
        return max(5.0, min(60.0, until_open))
    hhmm = clock.timestamp.strftime("%H:%M")
    active = momentum_strategy is not None and momentum_strategy.can_trade()
    if config.MOMENTUM_ENABLED and active and "09:30" <= hhmm < config.MOMENTUM_ENTRY_END:
        return config.MOMENTUM_TICK_SEC
    return config.MOMENTUM_IDLE_TICK_SEC


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    route_output_to_logfile()
    instance_lock = acquire_single_instance_lock()
    if instance_lock is None:
        print("TradotX bot is already running; this copy will exit.")
        sys.exit(0)

    database.initialize_database()
    print("TradotX Backend Trading Loop Engine Initialized Successfully!")

    if config.EXIT_VALIDATION_MODE:
        log_bot_activity(f"🧪 Exit validation active: {config.EXIT_VALIDATION_DAYS}d test horizon.")

    log_bot_activity("Compliant Engine Online. Polling active.")
    log_bot_activity(f"Broker mode: alpaca {'PAPER' if config.ALPACA_PAPER else 'LIVE MONEY'} | "
                     f"order routing {'ON' if config.ENABLE_LIVE_TRADING else 'OFF (signals only)'}")

    momentum_strategy = None
    try:
        momentum_strategy = build_momentum_strategy()
        if momentum_strategy:
            log_bot_activity(f"Momentum scanner online: entries {config.MOMENTUM_ENTRY_START}-"
                             f"{config.MOMENTUM_ENTRY_END} ET, flatten {config.MOMENTUM_FLATTEN_AT} ET, "
                             f"feed={config.DATA_FEED}")
    except Exception as exc:
        log_bot_activity(f"Momentum scanner failed to start, swing strategy continues: {exc}")

    uptrend_strategy = None
    try:
        uptrend_strategy = build_uptrend_strategy()
        if uptrend_strategy:
            log_bot_activity(f"Steady Uptrend online: up to {config.UPTREND_MAX_POSITIONS} picks, "
                             f"{config.UPTREND_BUDGET_FRACTION:.0%} of equity, held {config.UPTREND_HOLD_SESSIONS} sessions")
    except Exception as exc:
        log_bot_activity(f"Steady Uptrend failed to start, other strategies continue: {exc}")

    reversal_strategy = None
    try:
        reversal_strategy = build_reversal_strategy()
        if reversal_strategy:
            log_bot_activity(f"Reversal (Q1 paper test) online: {config.REVERSAL_TOP_N}-stock basket, "
                             f"{config.REVERSAL_BUDGET_FRACTION:.0%} of equity, bought after {config.REVERSAL_TRADE_AFTER} ET, "
                             f"sold after {config.REVERSAL_HOLD_SESSIONS} sessions")
    except Exception as exc:
        log_bot_activity(f"Reversal failed to start, other strategies continue: {exc}")

    crypto_strategy = None
    try:
        crypto_strategy = build_crypto_strategy()
        if crypto_strategy:
            log_bot_activity(f"Crypto strategy online (24/7): {config.CRYPTO_BUDGET_FRACTION:.0%} per trade, "
                             f"max {config.CRYPTO_MAX_POSITIONS} positions, daily brake "
                             f"{config.CRYPTO_MAX_DAILY_LOSS_PCT:.0%}")
    except Exception as exc:
        log_bot_activity(f"Crypto strategy failed to start, stock strategies continue: {exc}")

    market = MarketClock()
    last_crypto_tick = 0.0
    started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    last_swing_cycle = 0.0
    last_log_check = time.time()
    while True:
        try:
            clock = market.current()
        except Exception as exc:
            log_bot_activity(f"Clock check failed (will retry): {exc}")
            time.sleep(30)
            continue
        write_heartbeat(clock.is_open, started_at)

        # Each strategy is isolated: one broker/API error logs and retries next tick instead of killing the bot.
        swing_every = config.SWING_CYCLE_SEC if clock.is_open else config.SWING_CYCLE_CLOSED_SEC
        if time.time() - last_swing_cycle >= swing_every:
            last_swing_cycle = time.time()
            try:
                run_trading_strategy_cycle(clock)
            except Exception as exc:
                log_bot_activity(f"Swing cycle error (will retry): {exc}")
            if uptrend_strategy:
                try:
                    run_uptrend_tick(uptrend_strategy, clock)
                except Exception as exc:
                    log_bot_activity(f"Steady Uptrend error (will retry): {exc}")
            if reversal_strategy:
                try:
                    run_reversal_tick(reversal_strategy, clock)
                except Exception as exc:
                    log_bot_activity(f"Reversal error (will retry): {exc}")

        if momentum_strategy and clock.is_open:
            try:
                run_momentum_tick(momentum_strategy, clock)
            except Exception as exc:
                log_bot_activity(f"Momentum tick error (will retry): {exc}")

        if crypto_strategy and time.time() - last_crypto_tick >= config.CRYPTO_TICK_SEC:
            last_crypto_tick = time.time()
            try:
                run_crypto_tick(crypto_strategy)
            except Exception as exc:
                log_bot_activity(f"Crypto tick error (will retry): {exc}")

        try:
            publish_agents(clock, momentum_strategy, uptrend_strategy, reversal_strategy, crypto_strategy)
        except Exception as exc:
            log_bot_activity(f"Agent board update failed: {exc}")
        try:
            maybe_refresh_top_odds(clock.is_open)
        except Exception as exc:
            log_bot_activity(f"Top-10 refresh check failed: {exc}")
        try:
            maybe_snapshot_lookups(clock)
        except Exception as exc:
            log_bot_activity(f"Lookup snapshot check failed: {exc}")
        try:
            maybe_run_session_sim(clock.is_open)
        except Exception as exc:
            log_bot_activity(f"Session simulator check failed: {exc}")
        try:
            maybe_run_research_queue(clock.is_open)
        except Exception as exc:
            log_bot_activity(f"Research queue check failed: {exc}")

        if time.time() - last_log_check > 3600:
            last_log_check = time.time()
            route_output_to_logfile()  # rotates bot.log if it passed the size cap

        sleep_for = next_sleep(clock, momentum_strategy)
        if crypto_strategy:
            sleep_for = min(sleep_for, config.CRYPTO_TICK_SEC)
        time.sleep(sleep_for)
