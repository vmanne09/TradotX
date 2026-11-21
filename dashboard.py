import sqlite3
import pandas as pd
import streamlit as st
from datetime import datetime, timedelta

import config
import broker
import engine
import indicators
import database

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

st.markdown("""
<style>
    .block-container { padding-top: 1.2rem; padding-bottom: 2rem; max-width: 95%; }
    
    /* KPI Metric Cards */
    div[data-testid="stMetric"] {
        background-color: #111827;
        border: 1px solid #1f2937;
        border-radius: 8px;
        padding: 10px 14px;
    }
    div[data-testid="stMetricValue"] {
        font-size: 1.35rem !important;
        font-weight: 700 !important;
        color: #f3f4f6 !important;
    }
    div[data-testid="stMetricLabel"] {
        font-size: 0.75rem !important;
        text-transform: uppercase;
        color: #9ca3af !important;
    }

    /* Signal Cards */
    .entry-card {
        background: linear-gradient(135deg, rgba(16, 185, 129, 0.12) 0%, rgba(6, 78, 59, 0.25) 100%);
        border: 1px solid #059669;
        border-radius: 10px;
        padding: 16px;
        margin-bottom: 12px;
    }
    .exit-card {
        background: linear-gradient(135deg, rgba(239, 68, 68, 0.12) 0%, rgba(127, 29, 29, 0.25) 100%);
        border: 1px solid #dc2626;
        border-radius: 10px;
        padding: 16px;
        margin-bottom: 12px;
    }
    .neutral-badge {
        background-color: #1f2937;
        color: #9ca3af;
        padding: 2px 8px;
        border-radius: 4px;
        font-size: 0.75rem;
        font-weight: 600;
    }
    .bull-badge {
        background-color: rgba(16, 185, 129, 0.2);
        color: #34d399;
        padding: 2px 8px;
        border-radius: 4px;
        font-size: 0.75rem;
        font-weight: 600;
    }
    .bear-badge {
        background-color: rgba(239, 68, 68, 0.2);
        color: #f87171;
        padding: 2px 8px;
        border-radius: 4px;
        font-size: 0.75rem;
        font-weight: 600;
    }
</style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------
# Watchlist & Clients
# ---------------------------------------------------------
TARGET_WATCHLIST = [
    "AAPL", "MSFT", "NVDA", "AMD", "AVGO", "INTC", "QCOM", "CSCO", "ORCL", "IBM",
    "ACN", "ADBE", "CRM", "TXN", "MA", "V", "PYPL", "NOW", "MU", "NFLX",
    "XOM", "CVX", "COP", "EOG", "SLB", "OXY", "PSX", "MPC", "KMI", "PXD",
    "JNJ", "UNH", "PFE", "MRK", "LLY", "ABBV", "TMO", "DHR", "BMY", "CVS"
]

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
    st.title("⚡ TradotX")
    st.caption("Institutional Quantitative Desk")
    st.markdown("---")
    
    if st.button("🔄 Force Refresh Signals", use_container_width=True, type="primary"):
        st.cache_data.clear()
        st.rerun()

    st.markdown("### ⚙️ System Profile")
    st.markdown(f"- **Broker:** `{config.BROKER.upper()}`")
    st.markdown(f"- **Mode:** `{'LIVE' if config.ENABLE_LIVE_TRADING else 'PAPER SAFE'}`")
    st.markdown(f"- **Regime Filter:** `{'ACTIVE' if config.ENABLE_REGIME_SWITCH else 'OFF'}`")
    st.markdown(f"- **Max Positions:** `{config.MAX_OPEN_POSITIONS}`")
    st.markdown("---")
    st.caption(f"Last sync: {datetime.now().strftime('%H:%M:%S')}")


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

# KPI Ribbon
kpi1, kpi2, kpi3, kpi4, kpi5 = st.columns(5)
kpi1.metric("Account Equity", f"${equity:,.2f}")
kpi2.metric("Buying Power", f"${buying_power:,.2f}")
kpi3.metric("Open Positions", f"{len(pos_map)} / {config.MAX_OPEN_POSITIONS}")
kpi4.metric("Market Status", "OPEN" if is_open else "CLOSED", delta="Execution Active" if is_open else "Queued", delta_color="normal" if is_open else "off")
total_unrealized = sum(p["unrealized_pl"] for p in pos_map.values())
kpi5.metric("Unrealized P&L", f"${total_unrealized:+,.2f}")

st.markdown("###")

# ---------------------------------------------------------
# Scan Engine: Signals Detection
# ---------------------------------------------------------
bars_dict = fetch_scanned_market_data(TARGET_WATCHLIST)

entry_suggestions = []
exit_suggestions = []
neutral_tape = []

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
tab_action, tab_positions, tab_screener, tab_logs = st.tabs([
    f"⚡ Action Desk ({len(entry_suggestions) + len(exit_suggestions)})",
    f"💼 Active Portfolio ({len(pos_map)})",
    f"📊 Strategy Scanner ({len(neutral_tape)})",
    "📜 Bot Telemetry Logs"
])

# --- TAB 1: ACTION DESK ---
with tab_action:
    st.subheader("Actionable Signals (Human-In-The-Loop Execution)")
    st.caption("Orders generated below follow your volatility and risk filters. Click execute to submit bracket orders to the broker.")

    col_entry, col_exit = st.columns(2)

    with col_entry:
        st.markdown(f"#### 🟢 Entry Setups Detected ({len(entry_suggestions)})")
        if not entry_suggestions:
            st.info("No tickers currently meet strict entry criteria (RSI + RVOL + Regime confirmation).")
        else:
            for s in entry_suggestions:
                sym = s["symbol"]
                plan = s["plan"]
                regime_style = "bull-badge" if s["regime"] == "bull" else "neutral-badge"

                with st.container():
                    st.markdown(f"""
                    <div class="entry-card">
                        <div style="display:flex; justify-content:space-between; align-items:center;">
                            <span style="font-size:1.25rem; font-weight:700; color:#10b981;">{sym}</span>
                            <span class="{regime_style}">{s["regime"].upper()} REGIME</span>
                        </div>
                        <div style="margin-top:8px; font-size:0.9rem; color:#e5e7eb;">
                            <b>Market Price:</b> ${s["price"]:,.2f} &nbsp;|&nbsp; <b>RSI:</b> {s["rsi"]:.1f} &nbsp;|&nbsp; <b>RVOL:</b> {s["rvol"]:.2f}x
                        </div>
                        <div style="margin-top:6px; font-size:0.85rem; color:#9ca3af;">
                            <b>Bracket Plan:</b> Buy {plan['qty']} shs &nbsp;|&nbsp; TP: <b>${plan['take_profit']:,.2f}</b> &nbsp;|&nbsp; SL: <b>${plan['stop_loss']:,.2f}</b>
                        </div>
                    </div>
                    """, unsafe_allow_html=True)

                    btn_disabled = not engine.can_open_new_position(len(pos_map))
                    if st.button(
                        f"⚡ Execute Buy Bracket: {plan['qty']} {sym} @ ~${s['price']:,.2f}",
                        key=f"buy_btn_{sym}",
                        disabled=btn_disabled,
                        use_container_width=True,
                        type="primary"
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

    with col_exit:
        st.markdown(f"#### 🔴 Exit & Take-Profit Signals ({len(exit_suggestions)})")
        if not exit_suggestions:
            st.info("No open positions have hit stop-loss or momentum exhaustion triggers.")
        else:
            for x in exit_suggestions:
                sym = x["symbol"]
                pnl_color = "#10b981" if x["unrealized_pl"] >= 0 else "#ef4444"

                with st.container():
                    st.markdown(f"""
                    <div class="exit-card">
                        <div style="display:flex; justify-content:space-between; align-items:center;">
                            <span style="font-size:1.25rem; font-weight:700; color:#ef4444;">{sym}</span>
                            <span class="neutral-badge">{x["reason"]}</span>
                        </div>
                        <div style="margin-top:8px; font-size:0.9rem; color:#e5e7eb;">
                            <b>Exit Price:</b> ${x["current_price"]:,.2f} &nbsp;|&nbsp; <b>Hold:</b> {x["qty"]:g} shs
                        </div>
                        <div style="margin-top:6px; font-size:0.9rem; color:{pnl_color}; font-weight:600;">
                            P&L: ${x["unrealized_pl"]:+,.2f} ({x["pl_pct"]:+.2f}%)
                        </div>
                    </div>
                    """, unsafe_allow_html=True)

                    if x["pending"]:
                        st.warning(f"An exit order is already pending for {sym}.")
                    else:
                        if st.button(f"🛑 Close Position ({x['qty']:g} {sym})", key=f"exit_btn_{sym}", use_container_width=True):
                            try:
                                order = trading_broker.submit_exit_order(sym, x["signed_qty"], position_side=x["side"])
                                st.success(f"Exit order sent for {sym}!")
                                st.cache_data.clear()
                                st.rerun()
                            except Exception as e:
                                st.error(f"Failed to submit exit for {sym}: {e}")

# --- TAB 2: ACTIVE PORTFOLIO ---
with tab_positions:
    st.subheader("Active Holdings")
    if not pos_map:
        st.info("Your portfolio currently holds zero open stock positions.")
    else:
        pos_rows = []
        for sym, data in pos_map.items():
            pos_rows.append({
                "Symbol": sym,
                "Side": data["side"].upper(),
                "Shares": f"{data['qty']:g}",
                "Avg Entry": f"${data['avg_entry']:,.2f}",
                "Current": f"${data['current_price']:,.2f}",
                "Unrealized P&L": f"${data['unrealized_pl']:+,.2f}",
                "Return (%)": f"{data['pl_pct']:+.2f}%"
            })
        st.dataframe(pd.DataFrame(pos_rows), use_container_width=True, hide_index=True)

# --- TAB 3: STRATEGY SCANNER ---
with tab_screener:
    st.subheader("Target Watchlist Technical Grid")
    if neutral_tape:
        df_tape = pd.DataFrame(neutral_tape)
        df_tape["Price"] = df_tape["price"].map(lambda x: f"${x:,.2f}")
        df_tape["RSI (14)"] = df_tape["rsi"].round(1)
        df_tape["RVOL"] = df_tape["rvol"].round(2)
        df_tape["Regime"] = df_tape["regime"].str.upper()
        df_tape = df_tape[["symbol", "Price", "RSI (14)", "RVOL", "Regime"]].rename(columns={"symbol": "Ticker"})
        st.dataframe(df_tape, use_container_width=True, hide_index=True)

# --- TAB 4: BOT TELEMETRY LOGS ---
with tab_logs:
    st.subheader("System Telemetry Logs")
    try:
        with sqlite3.connect(database.DB_NAME, timeout=10) as conn:
            logs_df = pd.read_sql_query("SELECT timestamp, message FROM bot_logs ORDER BY id DESC LIMIT 50", conn)
        if not logs_df.empty:
            st.dataframe(logs_df, use_container_width=True, hide_index=True)
        else:
            st.info("No system activity logs recorded yet.")
    except Exception as exc:
        st.warning(f"Could not load bot logs: {exc}")