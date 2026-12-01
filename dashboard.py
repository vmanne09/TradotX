import sqlite3
import pandas as pd
import streamlit as st
from datetime import datetime, timedelta

import config
import broker
import engine
import indicators
import database
import portfolio_view
import results_view
import reversal
import simulator_view
import ticker_view
import theme
import tips
import uptrend

from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

# ---------------------------------------------------------
# Page & Style Setup
# ---------------------------------------------------------
st.set_page_config(
    page_title="TradotX Command Desk",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(f"<style>{theme.CSS}</style>", unsafe_allow_html=True)
st.markdown(f"<style>{tips.CSS}</style>", unsafe_allow_html=True)

# ---------------------------------------------------------
# Watchlist & Clients
# ---------------------------------------------------------
TARGET_WATCHLIST = config.TARGET_WATCHLIST

@st.cache_resource
def get_clients():
    b = broker.create_broker(config.API_KEY, config.SECRET_KEY)
    d = StockHistoricalDataClient(config.DATA_API_KEY, config.DATA_SECRET_KEY)
    return b, d

try:
    trading_broker, data_client = get_clients()
except Exception as e:
    st.error(f"Failed to initialize broker or data clients: {e}")
    st.stop()


# ---------------------------------------------------------
# Cached Market Data Fetcher
# ---------------------------------------------------------
@st.cache_data(ttl=45, show_spinner=False)
def fetch_scanned_market_data(symbols: list[str]):
    lookback = datetime.now() - timedelta(days=120)
    try:
        req = StockBarsRequest(symbol_or_symbols=symbols, timeframe=TimeFrame.Day, start=lookback)
        bars = data_client.get_stock_bars(req)
        if bars.df.empty:
            return {}

        data_map = {}
        is_multi = isinstance(bars.df.index, pd.MultiIndex) and 'symbol' in bars.df.index.names
        for sym in symbols:
            try:
                if is_multi:
                    if sym in bars.df.index.get_level_values('symbol').unique():
                        data_map[sym] = bars.df.xs(sym, level='symbol').copy()
                else:
                    data_map[sym] = bars.df.copy()
            except KeyError:
                continue
        return data_map
    except Exception as exc:
        st.warning(f"Error fetching market bars: {exc}")
        return {}


# ---------------------------------------------------------
# Top Bar & Navigation
# ---------------------------------------------------------
with st.sidebar:
    st.markdown('<div class="tx-brand">TRADOT<b>X</b></div>'
                '<div class="tx-brand-sub">Quant command deck</div>', unsafe_allow_html=True)
    st.write("")
    if st.button("Refresh signals", icon=":material/refresh:", width="stretch", type="primary",
                 help="Clears cached market data and reloads every panel."):
        st.cache_data.clear()
        st.rerun()

    def _kv(label, value, ok=True, tip=""):
        return (f'<div class="tx-kv"><span style="display:inline-flex;align-items:center">{label}'
                f'{tips.tip(tip, "l") if tip else ""}</span><b class="{"" if ok else "off"}">{value}</b></div>')

    st.markdown(
        '<div class="tx-card-title" style="display:flex;align-items:center;margin:14px 0 6px">System</div>'
        + _kv("Broker", config.BROKER.upper(), tip="Which brokerage the bot talks to.")
        + _kv("Account", "PAPER" if config.ALPACA_PAPER else "LIVE MONEY", config.ALPACA_PAPER,
              "PAPER = simulated money on Alpaca's paper account. Nothing here touches real funds.")
        + _kv("Order routing", "ON" if config.ENABLE_LIVE_TRADING else "OFF", config.ENABLE_LIVE_TRADING,
              "ON = the bot submits orders to the (paper) account. OFF = it only logs what it would do.")
        + _kv("Regime filter", "ACTIVE" if config.ENABLE_REGIME_SWITCH else "OFF", config.ENABLE_REGIME_SWITCH,
              "Adjusts entry rules to the market regime (bull, bear, chop) detected from price trends.")
        + _kv("Max positions", str(config.MAX_OPEN_POSITIONS),
              tip="Most swing positions the bot holds at once."),
        unsafe_allow_html=True)
    st.markdown(f'<div class="tx-status" style="margin-top:14px"><span class="tx-live"></span>'
                f'Last sync {datetime.now().strftime("%H:%M:%S")}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------
# Telemetry Ingestion
# ---------------------------------------------------------
try:
    account_info = trading_broker.get_account()
    market_clock = trading_broker.get_clock()
    positions = trading_broker.get_all_positions() or []
    open_exits = trading_broker.get_open_exit_order_symbols()
except Exception as exc:
    st.error(f"Error communicating with broker: {exc}")
    st.stop()

equity = float(getattr(account_info, "equity", 0.0) or 0.0)
cash = float(getattr(account_info, "cash", 0.0) or 0.0)
buying_power = float(getattr(account_info, "buying_power", cash) or cash)
is_open = bool(getattr(market_clock, "is_open", False))

pos_map = {}
for p in positions:
    sym = str(getattr(p, 'symbol', '')).upper()
    signed_qty = float(getattr(p, 'qty', 0) or 0)
    q = abs(signed_qty)
    side = "short" if signed_qty < 0 else "long"
    entry = float(getattr(p, 'avg_entry_price', 0) or 0)
    current = float(getattr(p, 'current_price', entry) or entry)
    default_unrealized = ((entry - current) * q) if side == "short" else ((current - entry) * q)
    unrealized_pl = float(getattr(p, 'unrealized_pl', default_unrealized) or 0.0)
    pl_pct = ((entry - current) / entry * 100) if side == "short" and entry > 0 else (((current - entry) / entry * 100) if entry > 0 else 0.0)
    if sym and q > 0:
        pos_map[sym] = {
            "qty": q,
            "signed_qty": signed_qty,
            "side": side,
            "avg_entry": entry,
            "current_price": current,
            "unrealized_pl": unrealized_pl,
            "pl_pct": pl_pct
        }



# ---------------------------------------------------------
# Scan Engine: Signals Detection
# ---------------------------------------------------------
bars_dict = fetch_scanned_market_data(TARGET_WATCHLIST)

entry_suggestions = []
exit_suggestions = []
neutral_tape = []
try:
    other_owned = uptrend.owned_symbols() | uptrend._momentum_symbols() | reversal.owned_symbols()
except Exception:
    other_owned = set()
swing_position_count = sum(1 for sym in pos_map if sym not in other_owned)

for symbol in TARGET_WATCHLIST:
    df = bars_dict.get(symbol)
    if df is None or df.empty:
        continue

    try:
        df = indicators.calculate_technical_indicators(df)
        latest = df.iloc[-1]
        current_price = float(latest['close'])
        atr = float(latest.get('atr', 0.0) or 0.0)
        rsi = float(latest.get('rsi', 50.0) or 50.0)
        rvol = float(latest.get('rvol', 1.0) or 1.0)
        regime = indicators.detect_market_regime(df)

        if symbol in other_owned:
            # held by another agent (Steady Uptrend, Reversal, Momentum): the swing rules don't apply, same as the bot
            neutral_tape.append({"symbol": symbol, "price": current_price, "rsi": rsi, "rvol": rvol, "regime": regime})
            continue

        is_held = symbol in pos_map

        # Check Exit Condition
        if is_held:
            pos = pos_map[symbol]
            should_exit = indicators.is_exit_setup(df, regime=regime)
            initial_stop = pos["avg_entry"] * (1.0 - float(config.EXIT_INITIAL_STOP_PCT))
            stop_hit = current_price <= initial_stop

            if should_exit or stop_hit:
                exit_suggestions.append({
                    "symbol": symbol,
                    "current_price": current_price,
                    "qty": pos["qty"],
                    "signed_qty": pos["signed_qty"],
                    "side": pos["side"],
                    "avg_entry": pos["avg_entry"],
                    "unrealized_pl": pos["unrealized_pl"],
                    "pl_pct": pos["pl_pct"],
                    "reason": "Initial Stop Breached" if stop_hit else "Indicator Signal Exit",
                    "pending": symbol in open_exits
                })
        else:
            # Check Entry Condition
            is_entry = indicators.is_high_probability_setup(df, regime=regime)
            if is_entry and (regime != "bear" or config.ALLOW_BEAR_ENTRIES):
                plan = engine.calculate_order_plan(symbol, current_price, atr, account_info, market_clock)
                if plan:
                    entry_suggestions.append({
                        "symbol": symbol,
                        "price": current_price,
                        "atr": atr,
                        "rsi": rsi,
                        "rvol": rvol,
                        "regime": regime,
                        "plan": plan
                    })
            else:
                neutral_tape.append({
                    "symbol": symbol,
                    "price": current_price,
                    "rsi": rsi,
                    "rvol": rvol,
                    "regime": regime
                })
    except Exception:
        continue

# ---------------------------------------------------------
# Tabs: Workflow Navigation
# ---------------------------------------------------------
tab_live, tab_results, tab_lookup, tab_action, tab_positions, tab_screener, tab_logs = st.tabs([
    ":material/radar: Overview",
    ":material/science: Results",
    ":material/travel_explore: Ticker Lookup",
    f":material/bolt: Action Desk ({len(entry_suggestions) + len(exit_suggestions)})",
    f":material/account_balance_wallet: Positions ({len(pos_map)})",
    f":material/filter_alt: Swing Scanner ({len(neutral_tape)})",
    ":material/terminal: Bot Logs"
])


def section_title(title: str, tip: str = "", note: str = ""):
    """Card heading in the deck style, with an optional info icon and a one-line note."""
    st.markdown(f'<div class="tx-card-title" style="display:flex;align-items:center">{title}'
                f'{tips.tip(tip, "l") if tip else ""}</div>'
                + (f'<div class="tx-card-note">{note}</div>' if note else ""), unsafe_allow_html=True)


def empty_state(text: str):
    st.markdown(f'<div class="tx-empty">{text}</div>', unsafe_allow_html=True)


ACTION_TIP = ("Manual, human-in-the-loop trading on the swing watchlist.\n**Entry setups:** watchlist stocks that pass "
              "the swing bot's entry rules right now (RSI band, volume participation, regime). The button sends a "
              "bracket order: buy, plus a take-profit (TP) and stop-loss (SL) sized from volatility (ATR).\n**Exit "
              "signals:** open positions that hit a stop or an exhaustion rule. Orders go to the **paper** account.")
POSITIONS_TIP = ("Every stock position the account holds right now, straight from Alpaca. **Agent:** which "
                 "strategy opened it and manages its exit. **Unrealized P&L** is the gain or loss if you sold at the "
                 "current price. Click a column header to sort.")
SCANNER_TIP = ("The swing watchlist with today's readings, for stocks that are **not** entry setups right now.\n"
               "**RSI (14):** momentum on a 0–100 scale; below 30 is oversold, above 70 overbought. **RVOL:** today's "
               "volume vs its 20-day average (1.0 = normal; yellow at 1.5+). **Regime:** the trend state the bot detects "
               "(BULL / BEAR / CHOP). Click a column header to sort.")
LOGS_TIP = ("The bot's own activity log, newest first: scans, orders, fills, pauses and errors. Use the filter to "
            "find a ticker or a word such as ENTRY, PROBE or error.")

# --- TAB 0: LIVE PORTFOLIO ---
with tab_live:
    portfolio_view.render(TARGET_WATCHLIST)

# --- RESULTS: session simulator (what-if, no orders) ---
with tab_results:
    simulator_view.render()

# --- TICKER LOOKUP ---
with tab_lookup:
    ticker_view.render(data_client)

# --- TAB 1: ACTION DESK ---
with tab_action:
    section_title("Action desk · manual signals", ACTION_TIP,
                  "Signals from the swing rules on your watchlist. Each button sends a real order to the paper account.")
    col_entry, col_exit = st.columns(2, gap="medium")

    with col_entry, st.container(border=True):
        section_title(f"Entry setups ({len(entry_suggestions)})",
                      "Watchlist stocks passing every swing entry rule right now. TP = take-profit, SL = stop-loss.")
        if not entry_suggestions:
            empty_state("No watchlist stock meets the entry rules right now (RSI band + volume + regime).")
        else:
            for s in entry_suggestions:
                sym = s["symbol"]
                plan = s["plan"]
                regime_style = "bull-badge" if s["regime"] == "bull" else ("bear-badge" if s["regime"] == "bear" else "neutral-badge")
                st.markdown(f"""
                <div class="entry-card">
                    <div style="display:flex; justify-content:space-between; align-items:center;">
                        <span style="font-family:Orbitron,sans-serif; font-size:1.15rem; font-weight:700; letter-spacing:.06em; color:{theme.GAIN};">{sym}</span>
                        <span class="{regime_style}">{s["regime"].upper()} REGIME</span>
                    </div>
                    <div style="margin-top:8px; font-size:0.88rem; color:{theme.TEXT}; font-family:'JetBrains Mono',monospace;">
                        ${s["price"]:,.2f} &nbsp;·&nbsp; RSI {s["rsi"]:.1f} &nbsp;·&nbsp; RVOL {s["rvol"]:.2f}×
                    </div>
                    <div style="margin-top:6px; font-size:0.84rem; color:{theme.MUTED};">
                        Bracket: buy <b style="color:{theme.TEXT}">{plan['qty']}</b> shares · TP <b style="color:{theme.GAIN}">${plan['take_profit']:,.2f}</b> · SL <b style="color:{theme.LOSS}">${plan['stop_loss']:,.2f}</b>
                    </div>
                </div>
                """, unsafe_allow_html=True)

                btn_disabled = not engine.can_open_new_position(swing_position_count)
                if st.button(
                    f"Buy bracket: {plan['qty']} {sym} @ ~${s['price']:,.2f}",
                    key=f"buy_btn_{sym}",
                    icon=":material/bolt:",
                    disabled=btn_disabled,
                    width="stretch",
                    type="primary",
                    help=("Max positions reached." if btn_disabled else "Sends a bracket order (entry + TP + SL) to the paper account."),
                ):
                    try:
                        order = trading_broker.submit_entry_order(sym, s["price"], s["atr"], account_info, market_clock)
                        if order:
                            database.log_trade_execution(order.id, sym, plan["qty"], s["price"], plan["take_profit"], plan["stop_loss"])
                            st.success(f"Order transmitted for {sym}! ID: {order.id}")
                            st.cache_data.clear()
                            st.rerun()
                        else:
                            st.error(f"Order for {sym} blocked by compliance guard.")
                    except Exception as e:
                        st.error(f"Failed to place entry for {sym}: {e}")

    with col_exit, st.container(border=True):
        section_title(f"Exit signals ({len(exit_suggestions)})",
                      "Open positions that hit a stop-loss or a momentum-exhaustion exit rule.")
        if not exit_suggestions:
            empty_state("No open position has hit a stop-loss or exit trigger.")
        else:
            for x in exit_suggestions:
                sym = x["symbol"]
                pnl_color = theme.GAIN if x["unrealized_pl"] >= 0 else theme.LOSS
                st.markdown(f"""
                <div class="exit-card">
                    <div style="display:flex; justify-content:space-between; align-items:center;">
                        <span style="font-family:Orbitron,sans-serif; font-size:1.15rem; font-weight:700; letter-spacing:.06em; color:{theme.LOSS};">{sym}</span>
                        <span class="neutral-badge">{x["reason"]}</span>
                    </div>
                    <div style="margin-top:8px; font-size:0.88rem; color:{theme.TEXT}; font-family:'JetBrains Mono',monospace;">
                        ${x["current_price"]:,.2f} &nbsp;·&nbsp; {x["qty"]:g} shares held
                    </div>
                    <div style="margin-top:6px; font-size:0.9rem; color:{pnl_color}; font-weight:600; font-family:'JetBrains Mono',monospace;">
                        P&L {x["unrealized_pl"]:+,.2f} ({x["pl_pct"]:+.2f}%)
                    </div>
                </div>
                """, unsafe_allow_html=True)

                if x["pending"]:
                    st.warning(f"An exit order is already pending for {sym}.")
                else:
                    if st.button(f"Close position ({x['qty']:g} {sym})", key=f"exit_btn_{sym}", icon=":material/close:",
                                 width="stretch", help="Sends a market order to sell the whole position."):
                        try:
                            trading_broker.submit_exit_order(sym, x["signed_qty"], position_side=x["side"])
                            st.success(f"Exit order sent for {sym}!")
                            st.cache_data.clear()
                            st.rerun()
                        except Exception as e:
                            st.error(f"Failed to submit exit for {sym}: {e}")

# --- TAB 2: ACTIVE PORTFOLIO ---
with tab_positions:
    with st.container(border=True):
        section_title(f"Active holdings ({len(pos_map)})", POSITIONS_TIP, "Live from the paper account.")
        if not pos_map:
            empty_state("The account holds no stock positions right now.")
        else:
            try:
                owner = ({s: "Momentum" for s in uptrend._momentum_symbols()}
                         | {s: "Reversal (Q1)" for s in reversal.owned_symbols()}
                         | {s: "Steady Uptrend" for s in uptrend.owned_symbols()})
            except Exception:
                owner = {}
            pos_rows = []
            for sym, data in pos_map.items():
                pos_rows.append({
                    "Symbol": sym,
                    "Agent": owner.get(sym, "Swing"),
                    "Side": data["side"].upper(),
                    "Shares": float(data['qty']),
                    "Avg Entry": float(data['avg_entry']),
                    "Current": float(data['current_price']),
                    "Unrealized P&L": float(data['unrealized_pl']),
                    "Return (%)": float(data['pl_pct'])
                })
            st.dataframe(tips.sortable(pd.DataFrame(pos_rows), {
                "Shares": "{:g}", "Avg Entry": "${:,.2f}", "Current": "${:,.2f}", "Unrealized P&L": "{:+,.2f}",
                "Return (%)": "{:+.2f}%"}, colors={"Unrealized P&L": tips.sign_color(theme.GAIN, theme.LOSS),
                                                  "Return (%)": tips.sign_color(theme.GAIN, theme.LOSS)}),
                width="stretch", hide_index=True)
    st.write("")
    section_title("Paper account results", "How the account and each strategy did against simply holding SPY.")
    results_view.render()

# --- TAB 3: STRATEGY SCANNER ---
with tab_screener:
    with st.container(border=True):
        section_title(f"Swing watchlist · technical grid ({len(neutral_tape)})", SCANNER_TIP,
                      "Watchlist stocks that are not entry setups right now. Entry setups appear on the Action desk.")
        if neutral_tape:
            df_tape = pd.DataFrame(neutral_tape)
            df_tape["Price"] = df_tape["price"].astype(float)
            df_tape["RSI (14)"] = df_tape["rsi"].astype(float)
            df_tape["RVOL"] = df_tape["rvol"].astype(float)
            df_tape["Regime"] = df_tape["regime"].str.upper()
            df_tape = df_tape[["symbol", "Price", "RSI (14)", "RVOL", "Regime"]].rename(columns={"symbol": "Ticker"})
            regime_c = {"BULL": theme.GAIN, "BEAR": theme.LOSS}
            st.dataframe(tips.sortable(df_tape, {"Price": "${:,.2f}", "RSI (14)": "{:.1f}", "RVOL": "{:.2f}"},
                                       colors={"Regime": lambda v: regime_c.get(v, theme.MUTED),
                                               "RVOL": lambda v: theme.ACCENT if v >= 1.5 else ""}),
                         width="stretch", hide_index=True, height=min(36 * (len(df_tape) + 1) + 4, 720))
        else:
            empty_state("No watchlist data yet. It fills in once market data loads; every watchlist stock that "
                        "isn't an entry setup is listed here.")

# --- TAB 4: BOT TELEMETRY LOGS ---
with tab_logs:
    with st.container(border=True):
        section_title("Bot telemetry", LOGS_TIP, "Latest 200 entries from the background bot, newest first.")
        try:
            with sqlite3.connect(database.DB_NAME, timeout=10) as conn:
                logs_df = pd.read_sql_query("SELECT timestamp, message FROM bot_logs ORDER BY id DESC LIMIT 200", conn)
            if not logs_df.empty:
                q = st.text_input("Filter logs", placeholder="Filter: ticker, ENTRY, PROBE, error…",
                                  label_visibility="collapsed", key="log_filter")
                if q:
                    logs_df = logs_df[logs_df["message"].str.contains(q, case=False, regex=False, na=False)]
                st.dataframe(logs_df, width="stretch", hide_index=True, height=520,
                             column_config={"timestamp": st.column_config.TextColumn("Time", width="small"),
                                            "message": st.column_config.TextColumn("Message", width="large")})
                if q and logs_df.empty:
                    st.caption(f"No log lines contain “{q}”.")
            else:
                empty_state("No bot activity logged yet. Lines appear once the background bot is running.")
        except Exception as exc:
            st.warning(f"Could not load bot logs: {exc}")
