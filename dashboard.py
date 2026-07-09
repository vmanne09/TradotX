import hashlib
import hmac

# 📦 AUTREFRESH IMPORT GUARD: Never install dependencies at runtime for security.
try:
    from streamlit_autorefresh import st_autorefresh
except ModuleNotFoundError:
    def st_autorefresh(interval=5000, key="autorefresh-fallback"):
        return None

import streamlit as st
import pandas as pd
import sqlite3
import numpy as np
import plotly.graph_objects as go
import alpaca_trade_api as tradeapi
from datetime import datetime, timedelta

import config
import database

# 1. Page Configuration & Frame Anchoring
st.set_page_config(
    page_title="TradotX Live Control Panel", 
    layout="wide",
    initial_sidebar_state="expanded"
)


def _hash_password(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def enforce_dashboard_auth():
    if not config.ENABLE_DASHBOARD_AUTH:
        return

    expected_hash = (config.DASHBOARD_PASSWORD_HASH or "").strip().lower()
    if not expected_hash:
        st.error("Dashboard auth is enabled, but TRADOTX_DASHBOARD_PASSWORD_HASH is not configured.")
        st.stop()

    if st.session_state.get("tradotx_dashboard_authenticated"):
        return

    st.title("TradotX Secure Console")
    st.warning("Authentication required.")
    password_input = st.text_input("Enter dashboard passcode", type="password")
    if st.button("Unlock Dashboard"):
        candidate_hash = _hash_password(password_input).lower()
        if hmac.compare_digest(candidate_hash, expected_hash):
            st.session_state["tradotx_dashboard_authenticated"] = True
            st.rerun()
        st.error("Invalid passcode.")

    st.stop()


enforce_dashboard_auth()

# 🔄 AUTOMATIC INTERFACE REFRESH LOOP: Forces UI to query the local pricing cache database every 5 seconds
st_autorefresh(interval=5000, key="matrix_ticker_counter")

# 🎨 ULTIMATE HEATMAP MATRIX ENGINE: Layout Styling & Terminal Logs Formatting Rules
st.markdown("""
    <style>
    .block-container { 
        padding-top: 1rem !important; 
        padding-bottom: 0rem !important;
        padding-left: 1rem !important; 
        padding-right: 1rem !important;
        max-width: 100% !important;
    }
    
    div[data-testid="column"] {
        padding: 0px !important;
        margin: 0px !important;
    }
    
    div[data-testid="stHorizontalBlock"] {
        gap: 2px !important;  
        margin-bottom: 2px !important;
    }
    div[data-testid="stVerticalBlock"] {
        gap: 0rem !important; 
        padding: 0px !important;
    }
    div[data-testid="stVerticalBlock"] > div {
        gap: 0rem !important;
        padding: 0px !important;
    }
    
    .card-hover-wrapper {
        display: block;
        width: 100%;
        margin-bottom: 2px !important; 
        padding: 0px !important;
    }
    
    .stExpander {
        border: 1px solid #2a2e39 !important;
        background-color: #1e222d !important;
        border-radius: 0px !important; 
        margin: 0px !important;
        width: 100% !important;
    }
    
    .stExpander > summary {
        padding: 10px 15px !important;
    }
    
    div[data-testid="stExpanderDetails"] {
        padding: 12px !important;
        background-color: #141823 !important;
        border-top: 1px solid #2a2e39;
    }
    
    div[data-testid="stMetricValue"] {
        font-size: 1.35rem !important;
        font-weight: 700 !important;
    }
    div[data-testid="stMetricLabel"] > div {
        font-size: 0.75rem !important;
        text-transform: uppercase;
        letter-spacing: 0.5px;
        color: #848e9c !important;
    }
    .stMetric { background-color: #1e222d; padding: 8px; border-radius: 4px; border: 1px solid #2a2e39; }
    
    .terminal-box { 
        background-color: #0b0e14; 
        border: 1px solid #1f222e; 
        padding: 15px; 
        font-family: monospace; 
        font-size: 0.85rem; 
        border-left: 3px solid #2962ff;
        border-radius: 4px;
        max-height: 400px;
        overflow-y: auto;
    }

    .performance-shell {
        background: linear-gradient(180deg, #050607 0%, #0b0e14 100%);
        border: 1px solid #1b1f29;
        border-radius: 18px;
        padding: 20px 22px 10px 22px;
        margin-bottom: 16px;
    }

    .performance-kicker {
        color: #9aa4b2;
        font-size: 0.82rem;
        letter-spacing: 0.06em;
        text-transform: uppercase;
        margin-bottom: 8px;
    }

    .performance-value {
        font-size: 3rem;
        font-weight: 800;
        line-height: 1;
        color: #f8fafc;
        margin-bottom: 8px;
    }

    .performance-delta {
        font-size: 1rem;
        font-weight: 700;
        margin-bottom: 4px;
    }

    .performance-subdelta {
        color: #9aa4b2;
        font-size: 0.92rem;
        margin-bottom: 12px;
    }

    .performance-pill-row {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        margin-top: 4px;
        margin-bottom: 2px;
    }

    .performance-pill {
        border: 1px solid #1f2937;
        background-color: #0f131b;
        color: #d8dee9;
        border-radius: 999px;
        padding: 6px 12px;
        font-size: 0.78rem;
        font-weight: 700;
        letter-spacing: 0.03em;
    }

    div[role="radiogroup"] {
        gap: 0.35rem;
    }

    div[role="radiogroup"] label {
        background-color: #0f131b !important;
        border: 1px solid #1f2937 !important;
        border-radius: 999px !important;
        padding: 0.35rem 0.8rem !important;
        min-height: auto !important;
    }

    div[role="radiogroup"] label p {
        font-size: 0.78rem !important;
        font-weight: 700 !important;
        color: #d8dee9 !important;
    }
    </style>
""", unsafe_allow_html=True)

# 🌐 CONNECTIVITY LAYER: ENV-BASED CREDENTIALS
ALPACA_BASE_URL = config.BASE_URL
ALPACA_API_KEY = config.API_KEY
ALPACA_SECRET_KEY = config.SECRET_KEY

alpaca_client = None
is_live_connected = False
PAPER_START_BASIS = 100000.00


def _safe_float(value, default=0.0):
    try:
        if value is None:
            return float(default)
        return float(value)
    except Exception:
        return float(default)


def _load_equity_baseline(default_basis):
    """Use earliest available portfolio equity as baseline for net performance."""
    if not is_live_connected or alpaca_client is None:
        return float(default_basis)

    try:
        history = alpaca_client.get_portfolio_history(period="all", timeframe="1D", extended_hours=True)
        equity_values = list(getattr(history, "equity", []) or [])
        if equity_values:
            baseline = _safe_float(equity_values[0], default_basis)
            if baseline > 0:
                return baseline
    except Exception:
        pass

    return float(default_basis)


def build_open_exit_levels_map():
    """Map each symbol to live open exit levels pulled from open sell orders."""
    levels = {}
    if not is_live_connected or alpaca_client is None:
        return levels

    try:
        open_orders = alpaca_client.list_orders(status="open", limit=500)
    except Exception:
        return levels

    for order in open_orders:
        symbol = str(getattr(order, "symbol", "") or "").upper()
        side = str(getattr(order, "side", "") or "").lower()
        order_type = str(getattr(order, "type", "") or "").lower()
        if not symbol or side != "sell":
            continue

        row = levels.setdefault(symbol, {"stop": None, "target": None})
        if order_type == "limit":
            row["target"] = _safe_float(getattr(order, "limit_price", None), row["target"])
        elif order_type in {"stop", "stop_limit"}:
            row["stop"] = _safe_float(getattr(order, "stop_price", None), row["stop"])

    return levels

try:
    alpaca_client = tradeapi.REST(ALPACA_API_KEY, ALPACA_SECRET_KEY, ALPACA_BASE_URL, api_version='v2')
    alpaca_account_profile = alpaca_client.get_account()
    portfolio_net_worth = _safe_float(getattr(alpaca_account_profile, "equity", 0.0), PAPER_START_BASIS)
    reported_cash_balance = _safe_float(getattr(alpaca_account_profile, "cash", 0.0), portfolio_net_worth)
    buying_power_available = _safe_float(getattr(alpaca_account_profile, "buying_power", 0.0), 0.0)
    short_market_value = _safe_float(getattr(alpaca_account_profile, "short_market_value", 0.0), 0.0)

    # Raw cash may include short-sale proceeds. Normalize so "Available Cash Balance"
    # reflects net available cash-like balance instead of inflated gross cash.
    liquid_cash_available = reported_cash_balance + min(short_market_value, 0.0)

    open_positions_list = alpaca_client.list_positions()
    is_live_connected = True
except Exception as init_err:
    st.sidebar.error(f"⚠️ Network Authorization Failure: {init_err}")
    portfolio_net_worth, liquid_cash_available = PAPER_START_BASIS, PAPER_START_BASIS
    buying_power_available = 0.00
    open_positions_list = []

PERFORMANCE_BASIS = _load_equity_baseline(PAPER_START_BASIS)

DB_NAME = database.DB_NAME

WATCHLIST = [
    ("AAPL", "Apple Inc"), ("MSFT", "Microsoft Corp"), ("NVDA", "NVIDIA Corp"), ("AMD", "AMD Inc"),
    ("AVGO", "Broadcom Inc"), ("INTC", "Intel Corp"), ("QCOM", "Qualcomm Inc"), ("CSCO", "Cisco Systems"),
    ("ORCL", "Oracle Corp"), ("IBM", "IBM Corp"), ("ACN", "Accenture PLC"), ("ADBE", "Adobe Inc"),
    ("CRM", "Salesforce Inc"), ("TXN", "Texas Instruments"), ("MA", "Mastercard Inc"), ("V", "Visa Inc"),
    ("PYPL", "PayPal Holdings"), ("NOW", "ServiceNow Inc"), ("MU", "Micron Tech"), ("NFLX", "Netflix Inc"),
    ("XOM", "Exxon Mobil"), ("CVX", "Chevron Corp"), ("COP", "ConocoPhillips"), ("EOG", "EOG Resources"),
    ("SLB", "Schlumberger"), ("OXY", "Occidental Petroleum"), ("PSX", "Phillips 66"), ("MPC", "Marathon Petroleum"),
    ("KMI", "Kinder Morgan"), ("PXD", "Pioneer Natural Resources"), ("JNJ", "Johnson & Johnson"),
    ("UNH", "UnitedHealth Group"), ("PFE", "Pfizer Inc"), ("MRK", "Merck & Co."), ("LLY", "Eli Lilly"),
    ("ABBV", "AbbVie Inc"), ("TMO", "Thermo Fisher Scientific"), ("DHR", "Danaher Corp"), ("BMY", "Bristol Myers Squibb"),
    ("CVS", "CVS Health")
]

COMPANY_DIRECTORY = {symbol: name for symbol, name in WATCHLIST}

# Index current raw live positions dictionary for faster asset title generation math
ACTIVE_POSITIONS_MAP = {}
if is_live_connected:
    for position in open_positions_list:
        ACTIVE_POSITIONS_MAP[position.symbol] = {
            "qty": int(position.qty),
            "unrealized_pl": float(position.unrealized_pl),
            "current_price": float(position.current_price)
        }

def fetch_cached_market_price(symbol_query):
    try:
        conn = sqlite3.connect(DB_NAME)
        df = pd.read_sql_query("SELECT price FROM live_prices WHERE symbol=?", conn, params=[symbol_query])
        conn.close()
        if not df.empty:
            return float(df.iloc[0]['price'])
    except Exception:
        pass

    if is_live_connected and alpaca_client is not None:
        try:
            latest = alpaca_client.get_latest_trade(symbol_query)
            if getattr(latest, 'price', None) is not None:
                return float(latest.price)
        except Exception:
            pass

    return 100.00

def get_live_asset_bars(symbol_query, base_price):
    if is_live_connected and alpaca_client is not None:
        try:
            end_dt = datetime.now()
            start_dt = end_dt - timedelta(hours=6)
            bars = alpaca_client.get_bars(symbol_query, tradeapi.TimeFrame.Minute, start=start_dt.isoformat(), end=end_dt.isoformat(), adjustment='all', feed='iex').df
            if not bars.empty: return bars.reset_index()
        except Exception: pass
    
    np.random.seed(42)
    dates = [datetime.now() - timedelta(minutes=x) for x in range(30)][::-1]
    prices = [base_price]
    for _ in range(29): prices.append(prices[-1] + np.random.normal(0.01, 0.2))
    return pd.DataFrame({'timestamp': dates, 'open': prices, 'high': [p + 0.15 for p in prices], 'low': [p - 0.15 for p in prices], 'close': [p + 0.02 for p in prices]})


def build_closed_order_history(limit_round_trips=10):
    if not is_live_connected or alpaca_client is None:
        return pd.DataFrame(), "Live order history is unavailable while disconnected from Alpaca."

    try:
        closed_orders = alpaca_client.list_orders(status="closed", limit=500, direction="asc")
    except Exception as history_err:
        return pd.DataFrame(), f"Unable to load closed orders: {history_err}"

    symbol_state = {}
    closed_trades = []

    for order in closed_orders:
        symbol = str(getattr(order, "symbol", "") or "").upper()
        side = str(getattr(order, "side", "") or "").lower()
        filled_qty = float(getattr(order, "filled_qty", 0) or 0)
        filled_price = float(getattr(order, "filled_avg_price", 0) or 0)
        fill_time = getattr(order, "filled_at", None) or getattr(order, "updated_at", None) or getattr(order, "submitted_at", None)

        if not symbol or side not in {"buy", "sell"}:
            continue
        if filled_qty <= 0 or filled_price <= 0:
            continue

        state = symbol_state.setdefault(symbol, {"qty": 0.0, "avg_entry": 0.0})

        if side == "buy":
            new_qty = state["qty"] + filled_qty
            if new_qty > 0:
                state["avg_entry"] = ((state["avg_entry"] * state["qty"]) + (filled_price * filled_qty)) / new_qty
            state["qty"] = new_qty
            continue

        matched_qty = min(state["qty"], filled_qty)
        if matched_qty <= 0:
            continue

        entry_price = state["avg_entry"]
        realized_pnl = (filled_price - entry_price) * matched_qty
        state["qty"] = max(0.0, state["qty"] - matched_qty)
        if state["qty"] == 0:
            state["avg_entry"] = 0.0

        closed_trades.append({
            "Closed At": pd.to_datetime(fill_time).strftime("%Y-%m-%d %H:%M:%S") if fill_time else "N/A",
            "Symbol": symbol,
            "Qty": int(round(matched_qty)),
            "Entry Price": entry_price,
            "Exit Price": filled_price,
            "Realized P&L": realized_pnl,
        })

    if not closed_trades:
        return pd.DataFrame(), None

    history_df = pd.DataFrame(closed_trades).tail(limit_round_trips).iloc[::-1].copy()
    history_df["Entry Price"] = history_df["Entry Price"].map(lambda x: f"${x:,.2f}")
    history_df["Exit Price"] = history_df["Exit Price"].map(lambda x: f"${x:,.2f}")
    history_df["Realized P&L"] = history_df["Realized P&L"].map(lambda x: f"${x:+,.2f}")
    return history_df, None


def build_order_flow_trend(limit_orders=1000):
    if not is_live_connected or alpaca_client is None:
        return pd.DataFrame(), pd.DataFrame(), "Order-flow trend is unavailable while disconnected from Alpaca."

    try:
        closed_orders = alpaca_client.list_orders(status="closed", limit=limit_orders, direction="asc")
    except Exception as order_err:
        return pd.DataFrame(), pd.DataFrame(), f"Unable to load closed orders for trend chart: {order_err}"

    rows = []
    for order in closed_orders:
        side = str(getattr(order, "side", "") or "").lower()
        if side not in {"buy", "sell"}:
            continue

        filled_qty = float(getattr(order, "filled_qty", 0) or 0)
        filled_price = float(getattr(order, "filled_avg_price", 0) or 0)
        fill_time = getattr(order, "filled_at", None) or getattr(order, "updated_at", None) or getattr(order, "submitted_at", None)

        if filled_qty <= 0 or filled_price <= 0 or fill_time is None:
            continue

        notional = filled_qty * filled_price
        rows.append({
            "timestamp": pd.to_datetime(fill_time),
            "symbol": str(getattr(order, "symbol", "") or "").upper(),
            "side": side,
            "qty": filled_qty,
            "price": filled_price,
            "notional": notional,
            "buy_notional": notional if side == "buy" else 0.0,
            "sell_notional": notional if side == "sell" else 0.0,
            "signed_cashflow": notional if side == "sell" else -notional,
        })

    if not rows:
        return pd.DataFrame(), pd.DataFrame(), None

    orders_df = pd.DataFrame(rows).sort_values("timestamp").reset_index(drop=True)
    orders_df["day"] = orders_df["timestamp"].dt.strftime("%Y-%m-%d")

    trend_df = (
        orders_df.groupby("day", as_index=False)
        .agg(
            buy_value=("buy_notional", "sum"),
            sell_value=("sell_notional", "sum"),
            net_cashflow=("signed_cashflow", "sum"),
            order_count=("symbol", "count"),
        )
        .sort_values("day")
        .reset_index(drop=True)
    )
    trend_df["cum_net_cashflow"] = trend_df["net_cashflow"].cumsum()
    return orders_df, trend_df, None


def build_portfolio_equity_history(range_label):
    if not is_live_connected or alpaca_client is None:
        return pd.DataFrame(), "Portfolio history is unavailable while disconnected from Alpaca."

    range_map = {
        "1D": {"period": "1D", "timeframe": "5Min"},
        "1W": {"period": "1W", "timeframe": "15Min"},
        "1M": {"period": "1M", "timeframe": "1D"},
        "3M": {"period": "3M", "timeframe": "1D"},
        "YTD": {"period": "12M", "timeframe": "1D", "filter_ytd": True},
        "1Y": {"period": "1A", "timeframe": "1D"},
        "ALL": {"period": "all", "timeframe": "1D"},
    }
    selected = range_map.get(range_label, range_map["1M"])

    try:
        history = alpaca_client.get_portfolio_history(
            period=selected["period"],
            timeframe=selected["timeframe"],
            extended_hours=True,
        )
    except Exception as history_err:
        return pd.DataFrame(), f"Unable to load portfolio history: {history_err}"

    timestamps = list(getattr(history, "timestamp", []) or [])
    equity_values = list(getattr(history, "equity", []) or [])
    profit_loss_values = list(getattr(history, "profit_loss", []) or [])

    if not timestamps or not equity_values:
        return pd.DataFrame(), None

    history_df = pd.DataFrame(
        {
            "timestamp": pd.to_datetime(timestamps, unit="s", utc=True).tz_convert(None),
            "equity": pd.to_numeric(equity_values, errors="coerce"),
            "profit_loss": pd.to_numeric(profit_loss_values, errors="coerce"),
        }
    ).dropna(subset=["equity"])

    if selected.get("filter_ytd"):
        current_year = datetime.now().year
        history_df = history_df[history_df["timestamp"].dt.year == current_year].copy()

    if history_df.empty:
        return pd.DataFrame(), None

    history_df["equity_change"] = history_df["equity"].diff().fillna(0.0)
    return history_df.reset_index(drop=True), None


def build_account_trend_history(range_label):
    """Build account equity history for the global trend chart under tabs."""
    if not is_live_connected or alpaca_client is None:
        return pd.DataFrame(), "Account trend is unavailable while disconnected from Alpaca."

    range_map = {
        "1D": {"period": "1D", "timeframe": "5Min"},
        "5D": {"period": "1W", "timeframe": "15Min"},
        "1W": {"period": "1W", "timeframe": "15Min"},
        "2W": {"period": "1M", "timeframe": "1H"},
        "1M": {"period": "1M", "timeframe": "1D"},
        "3M": {"period": "3M", "timeframe": "1D"},
        "6M": {"period": "6M", "timeframe": "1D"},
        "1Y": {"period": "1A", "timeframe": "1D"},
        # Use ALL and trim to 2 years to avoid unsupported period issues.
        "2Y": {"period": "all", "timeframe": "1D", "trim_days": 730},
    }
    selected = range_map.get(range_label, range_map["1M"])

    try:
        history = alpaca_client.get_portfolio_history(
            period=selected["period"],
            timeframe=selected["timeframe"],
            extended_hours=True,
        )
    except Exception as trend_err:
        return pd.DataFrame(), f"Unable to load account trend: {trend_err}"

    timestamps = list(getattr(history, "timestamp", []) or [])
    equity_values = list(getattr(history, "equity", []) or [])
    if not timestamps or not equity_values:
        return pd.DataFrame(), None

    trend_df = pd.DataFrame(
        {
            "timestamp": pd.to_datetime(timestamps, unit="s", utc=True).tz_convert(None),
            "equity": pd.to_numeric(equity_values, errors="coerce"),
        }
    ).dropna(subset=["equity"]).sort_values("timestamp").reset_index(drop=True)

    trim_days = selected.get("trim_days")
    if trim_days:
        min_ts = datetime.now() - timedelta(days=int(trim_days))
        trend_df = trend_df[trend_df["timestamp"] >= min_ts].copy()

    if trend_df.empty:
        return pd.DataFrame(), None

    return trend_df.reset_index(drop=True), None


database.initialize_database()

# Main Header Controls
st.title("🚀 TradotX Beta Control Desk")
st.caption("Verified beta baseline for live paper trading and historical simulation on the broader S&P 100–style watchlist.")
st.markdown("---")

# Scoreboard Ribbon
col1, col2, col3, col4, col5 = st.columns(5)
with col1: st.metric(label="📊 Live Portfolio Value", value=f"${portfolio_net_worth:,.2f}")
with col2: st.metric(label="💰 Available Cash Balance", value=f"${liquid_cash_available:,.2f}")
with col3:
    net_diff = portfolio_net_worth - PERFORMANCE_BASIS
    net_pct = (net_diff / PERFORMANCE_BASIS * 100.0) if PERFORMANCE_BASIS else 0.0
    st.metric(label="📈 Net Performance Return", value=f"${net_diff:+,.2f}", delta=f"{net_pct:+.2f}% Growth")
with col4: st.metric(label="💼 Open Positions Count", value=f"{len(open_positions_list)} Active")
with col5: st.metric(label="🎯 Strategy Status Pulse", value="LIVE INTERFACE" if is_live_connected else "SIMULATING")

st.markdown("###")

# Tabs Navigation
tab_portfolio, tab_open_positions, tab_scanner, tab_performance, tab_admin = st.tabs([
    "💼 Live Portfolio Room", "📊 Open Portfolio Metrics", "🔍 Real-Time Strategy Logs", 
    "📈 Performance Audit Trails", "🚨 Emergency Overrides"
])

connection = sqlite3.connect(DB_NAME)
try:
    trades_df = pd.read_sql_query("SELECT * FROM trades ORDER BY timestamp DESC", connection)
    logs_df = pd.read_sql_query("SELECT * FROM bot_logs ORDER BY id DESC LIMIT 30", connection)
except Exception:
    trades_df = pd.DataFrame()
    logs_df = pd.DataFrame()
finally:
    connection.close()

# --- TAB 1: PORTFOLIO HEATMAP MATRIX ---
with tab_portfolio:
    col_left_view, col_right_global_ticket = st.columns([3.5, 1])
    
    with col_left_view:
        st.subheader("📊 Asset Trading Matrix")
        watch_list = [{"symbol": symbol, "name": name} for symbol, name in WATCHLIST]
        
        grid_cols = st.columns(2)
        for index, item in enumerate(watch_list):
            ticker = item["symbol"]
            current_price = fetch_cached_market_price(ticker)
            
            est_entry = current_price * 0.982
            est_stop = est_entry * (1.0 - config.EXIT_INITIAL_STOP_PCT)
            est_target = est_entry * (1.0 + config.EXIT_TAKE_PROFIT_PCT)
            
            # Check if this precise ticker is currently active in our live account directory map
            has_position = ticker in ACTIVE_POSITIONS_MAP
            
            if has_position:
                pos_data = ACTIVE_POSITIONS_MAP[ticker]
                shares = pos_data["qty"]
                pl_val = pos_data["unrealized_pl"]
                is_profit = pl_val >= 0
                
                # NATIVE MARKDOWN SHORTCODES: Bright green if in profit, bright red if in loss
                color_name = "green" if is_profit else "red"
                header_label = f"▪️ {ticker} | Price: ${current_price:,.2f} | [ 💼 {shares} SHARES ACTIVE ] (P&L: ${pl_val:+,.2f})"
                final_title = f":{color_name}[**{header_label}**]"
            else:
                # Default clean slate styling when no positions are active
                header_label = f"▪️ {ticker} | Price: ${current_price:,.2f}"
                final_title = f"**{header_label}**"
                
            with grid_cols[index % 2]:
                st.markdown('<div class="card-hover-wrapper">', unsafe_allow_html=True)
                
                # NATIVE INJECTION: Pass the formatted title directly into the label parameter
                with st.expander(label=final_title, expanded=False):
                    st.markdown(f"**Asset Name:** {item['name']} | **Status:** {'🟢 Position Active Exposure' if has_position else '⚪ Monitoring Breakout Filters'}")
                    
                    html_split_panel = f"""
                    <div style="display: flex; flex-direction: row; width: 100%; gap: 10px; margin-bottom: 8px;">
                        <div style="flex: 2; background-color: #1e222d; padding: 8px; border-radius: 4px; border: 1px solid #2a2e39;">
                            <span style="font-size:0.75rem; color:#848e9c; font-weight:bold; display:block;">🏢 {item['name']}</span>
                            <span style="font-size:0.75rem; color:#848e9c; font-weight:bold;">Calculated Corridor Entry:</span>
                            <strong style="color:#2962ff; font-size:0.9rem; display:block;">${est_entry:,.2f}</strong>
                        </div>
                        <div style="flex: 1; background-color: {'#14241c' if has_position else '#1e222d'}; padding: 4px; border-radius: 4px; border: 1px solid {'#00c853' if has_position else '#2a2e39'}; display: flex; flex-direction: column; justify-content: center; align-items: center;">
                            <span style="color: {'#00c853' if has_position else '#848e9c'}; font-weight:bold; font-size:0.8rem;">{'LIVE EXPOSURE' if has_position else 'TRACKING'}</span>
                        </div>
                    </div>
                    """
                    st.markdown(html_split_panel, unsafe_allow_html=True)
                    
                    slider_min = round(float(current_price * 0.95), 2)
                    slider_max = round(float(current_price * 1.05), 2)
                    slider_value = round(float(current_price), 2)
                    slider_value = min(max(slider_value, slider_min), slider_max)

                    st.slider(
                        f"Validation Stop (${est_stop:,.2f}) <- [Corridor] -> Target (${est_target:,.2f})",
                        slider_min,
                        slider_max,
                        slider_value,
                        step=0.01,
                        disabled=True,
                        key=f"slide_{ticker}_{index}",
                    )
                    
                    live_candles = get_live_asset_bars(ticker, current_price)
                    fig = go.Figure(data=[go.Candlestick(x=live_candles['timestamp'], open=live_candles['open'], high=live_candles['high'], low=live_candles['low'], close=live_candles['close'])])
                    fig.add_hline(y=est_target, line_dash="dash", line_color="#00c853")
                    fig.add_hline(y=est_stop, line_dash="dash", line_color="#ef5350")
                    fig.update_layout(margin=dict(l=2, r=2, t=2, b=2), height=130, template="plotly_dark", xaxis_rangeslider_visible=False, showlegend=False)
                    st.plotly_chart(fig, use_container_width=True, key=f"chart_{ticker}_{index}")
                    
                    st.markdown("---")
                    trade_action = st.radio("Action Type", ["BUY", "SELL"], horizontal=True, key=f"act_{ticker}_{index}")
                    order_qty = st.number_input("Shares Volume", min_value=1, value=10, key=f"qty_{ticker}_{index}")
                    
                    if st.button("🚀 TRANSMIT INTERFACE ORDER NOW", use_container_width=True, key=f"btn_{ticker}_{index}"):
                        if is_live_connected and alpaca_client is not None:
                            try:
                                side_code = "buy" if "BUY" in trade_action.upper() else "sell"
                                alpaca_client.submit_order(symbol=ticker, qty=int(order_qty), side=side_code, type="market", time_in_force="day")
                                st.success(f"Dispatched live {trade_action} execution for {order_qty} shares of {ticker}!")
                            except Exception as err: 
                                st.error(f"Execution Failure: {err}")
                st.markdown('</div>', unsafe_allow_html=True)

    with col_right_global_ticket:
        st.markdown("### 📝 General Order Form")
        target_ticker = st.text_input("Enter Ticker Symbol", value="NVDA").upper()
        global_action = st.radio("Action", ["BUY", "SELL"], horizontal=True, key="g_act")
        global_qty = st.number_input("Shares Count", min_value=1, value=5, key="g_qty")
        
        live_calc_unit_price = fetch_cached_market_price(target_ticker)
        st.markdown("---")
        st.markdown(f"### Total Cost: `${live_calc_unit_price * global_qty:,.2f}`")
        st.markdown("---")
        if st.button("🚀 TRANSMIT TRADING ORDER NOW", use_container_width=True, key="g_btn"):
            if is_live_connected and alpaca_client is not None:
                try:
                    alpaca_client.submit_order(symbol=target_ticker, qty=int(global_qty), side=global_action.lower(), type="market", time_in_force="day")
                    st.success("Order Dispatched Successfully!")
                except Exception as e: 
                    st.error(f"Routing Error: {e}")

# --- TAB 2: COLOR-CODED OPEN PORTFOLIO METRICS LEDGER ---
with tab_open_positions:
    st.subheader("📋 Active Open Position Metrics Ledger Room")
    st.markdown("---")
    
    def style_profit_loss_row(row):
        is_profit = "+" in str(row["Profit/Loss Incurred"]) or (hasattr(row, 'name') and str(row.get('Raw_PL', 0)).replace('-','').replace('.','').isdigit() and float(row.get('Raw_PL', 0)) >= 0)
        if isinstance(row["Profit/Loss Incurred"], str):
            is_profit = "-" not in row["Profit/Loss Incurred"]
        color_text = "#00c853" if is_profit else "#ef5350"
        return [f"color: {color_text}; font-weight: bold;" if col == "Profit/Loss Incurred" else "" for col in row.index]

    if is_live_connected and len(open_positions_list) > 0:
        open_exit_levels = build_open_exit_levels_map()
        ledger_rows = []
        for pos in open_positions_list:
            symbol = pos.symbol
            qty = int(pos.qty)
            entry_price = float(pos.avg_entry_price)
            current_price = float(pos.current_price)
            total_unrealized_pl = float(pos.unrealized_pl)

            symbol_levels = open_exit_levels.get(symbol, {})
            stop_value = symbol_levels.get("stop")
            target_value = symbol_levels.get("target")
            stop_display = f"${stop_value:,.2f}" if stop_value and stop_value > 0 else "N/A"
            target_display = f"${target_value:,.2f}" if target_value and target_value > 0 else "N/A"
            
            ledger_rows.append({
                "Stock Code": symbol,
                "Stock Name": COMPANY_DIRECTORY.get(symbol, "Unknown Asset"),
                "Shares": qty,
                "Entry Point": f"${entry_price:,.2f}",
                "Exit Floor (Stop)": stop_display,
                "Exit Ceiling (Target)": target_display,
                "Current Price": f"${current_price:,.2f}",
                "Profit/Loss Incurred": f"${total_unrealized_pl:+,.2f}"
            })
            
        positions_df = pd.DataFrame(ledger_rows)
        styled_ledger = positions_df.style.apply(style_profit_loss_row, axis=1)
        st.dataframe(styled_ledger, use_container_width=True, hide_index=True)
    else:
        st.info("No active open positions currently routed to live tape. Displaying mock algorithm rendering structure layout:")
        mock_ledger_data = pd.DataFrame([
            {"Stock Code": "NVDA", "Stock Name": "NVIDIA Corp", "Shares": 50, "Entry Point": "$120.00", "Exit Floor (Stop)": "$117.84", "Exit Ceiling (Target)": "$130.80", "Current Price": "$125.50", "Profit/Loss Incurred": "+$275.00"},
            {"Stock Code": "PLTR", "Stock Name": "Palantir Tech", "Shares": 200, "Entry Point": "$42.00", "Exit Floor (Stop)": "$41.24", "Exit Ceiling (Target)": "$45.78", "Current Price": "$40.80", "Profit/Loss Incurred": "-$240.00"}
        ])
        styled_mock = mock_ledger_data.style.apply(style_profit_loss_row, axis=1)
        st.dataframe(styled_mock, use_container_width=True, hide_index=True)

    st.markdown("---")
    with st.expander("📜 History Orders List (Last 10 Closed Orders)", expanded=False):
        closed_history_df, closed_history_message = build_closed_order_history(limit_round_trips=10)

        if closed_history_message is not None:
            st.info(closed_history_message)
        elif closed_history_df.empty:
            st.info("No closed buy/sell orders found yet. This section will populate after your first completed round-trip trade.")
        else:
            def style_closed_pnl_row(row):
                is_profit = "-" not in str(row["Realized P&L"])
                color_text = "#00c853" if is_profit else "#ef5350"
                return [f"color: {color_text}; font-weight: bold;" if col == "Realized P&L" else "" for col in row.index]

            styled_closed_history = closed_history_df.style.apply(style_closed_pnl_row, axis=1)
            st.dataframe(styled_closed_history, use_container_width=True, hide_index=True)

# --- TAB 3: LIVE BOT TERMINAL LOGS ---
with tab_scanner:
    st.subheader("📡 Real-Time Strategy Activity Stream")
    st.markdown("---")
    if not logs_df.empty:
        terminal_html = '<div class="terminal-box">'
        for idx, row in logs_df.iterrows():
            msg_color = "#00c853" if "MATCHED" in str(row['message']) or "SETUP" in str(row['message']) else "#d1d4dc"
            terminal_html += f"<p style='margin:4px 0px; color:{msg_color};'><strong>[{row['timestamp']}]</strong> {row['message']}</p>"
        terminal_html += '</div>'
        st.markdown(terminal_html, unsafe_allow_html=True)
    else:
        st.info("Awaiting live database telemetry rows... Boot your `main.py` script background terminal to initialize the data stream.")

# --- TAB 4: ACCOUNT PERFORMANCE ---
with tab_performance:
    st.subheader("📈 Performance Metrics Ledger Logs")
    selected_range = st.radio(
        "Performance Range",
        ["1D", "1W", "1M", "3M", "YTD", "1Y", "ALL"],
        horizontal=True,
        key="performance_range_selector",
        label_visibility="collapsed",
    )

    equity_history_df, equity_history_message = build_portfolio_equity_history(selected_range)
    if equity_history_message is not None:
        st.info(equity_history_message)
    elif not equity_history_df.empty:
        start_equity = float(equity_history_df.iloc[0]["equity"])
        current_equity = float(equity_history_df.iloc[-1]["equity"])
        equity_delta = current_equity - start_equity
        equity_delta_pct = (equity_delta / start_equity * 100.0) if start_equity else 0.0
        curve_color = "#00c853" if equity_delta >= 0 else "#ef5350"

        header_col1, header_col2 = st.columns([3.3, 1.7])
        with header_col1:
            st.markdown("<div class='performance-shell'>", unsafe_allow_html=True)
            st.markdown("<div class='performance-kicker'>TradotX Paper Portfolio</div>", unsafe_allow_html=True)
            st.markdown(f"<div class='performance-value'>${current_equity:,.2f}</div>", unsafe_allow_html=True)
            st.markdown(
                f"<div class='performance-delta' style='color:{curve_color};'>"
                f"${equity_delta:+,.2f} ({equity_delta_pct:+.2f}%)</div>",
                unsafe_allow_html=True,
            )
            st.markdown(
                f"<div class='performance-subdelta'>Selected range: {selected_range} | updated from Alpaca portfolio history</div>",
                unsafe_allow_html=True,
            )
            st.markdown(
                "<div class='performance-pill-row'>"
                "<span class='performance-pill'>Paper Trading</span>"
                f"<span class='performance-pill'>Buying Power ${buying_power_available:,.2f}</span>"
                f"<span class='performance-pill'>Open Positions {len(open_positions_list)}</span>"
                "</div>",
                unsafe_allow_html=True,
            )
            st.markdown("</div>", unsafe_allow_html=True)
        with header_col2:
            st.metric("Range High", f"${equity_history_df['equity'].max():,.2f}")
            st.metric("Range Low", f"${equity_history_df['equity'].min():,.2f}")
            st.metric("Net Change", f"${equity_delta:+,.2f}", f"{equity_delta_pct:+.2f}%")

        equity_fig = go.Figure()
        equity_fig.add_trace(
            go.Scatter(
                x=equity_history_df["timestamp"],
                y=equity_history_df["equity"],
                mode="lines",
                name="Portfolio Value",
                line=dict(color=curve_color, width=3, shape="spline", smoothing=0.45),
                fill="tozeroy",
                fillcolor="rgba(0, 200, 83, 0.10)" if equity_delta >= 0 else "rgba(239, 83, 80, 0.10)",
                hovertemplate="%{x|%Y-%m-%d %H:%M}<br>$%{y:,.2f}<extra></extra>",
            )
        )
        equity_fig.update_layout(
            template="plotly_dark",
            title=f"Portfolio Equity Curve ({selected_range})",
            height=440,
            margin=dict(l=10, r=10, t=42, b=8),
            showlegend=False,
            paper_bgcolor="#0b0e14",
            plot_bgcolor="#0b0e14",
            hovermode="x unified",
            hoverlabel=dict(bgcolor="#0f131b", bordercolor=curve_color, font=dict(color="#f8fafc")),
        )
        equity_fig.update_xaxes(showgrid=False, showline=False, zeroline=False, title=None, showticklabels=False)
        equity_fig.update_yaxes(showgrid=False, showline=False, zeroline=False, title=None, tickprefix="$")
        st.plotly_chart(equity_fig, use_container_width=True)

    order_flow_df, order_trend_df, order_flow_message = build_order_flow_trend(limit_orders=1000)

    if order_flow_message is not None:
        st.info(order_flow_message)
    elif order_trend_df.empty:
        st.info("No closed buy/sell orders found yet. Execute trades to populate performance flow charts.")
    else:
        flow_fig = go.Figure()
        flow_fig.add_bar(
            x=order_trend_df["day"],
            y=order_trend_df["buy_value"],
            name="Buy Value",
            marker_color="#ef5350",
        )
        flow_fig.add_bar(
            x=order_trend_df["day"],
            y=order_trend_df["sell_value"],
            name="Sell Value",
            marker_color="#00c853",
        )
        flow_fig.update_layout(
            barmode="group",
            template="plotly_dark",
            title="Daily Buy vs Sell Dollar Flow",
            xaxis_title="Trade Day",
            yaxis_title="Dollar Value",
            margin=dict(l=20, r=20, t=45, b=20),
            height=320,
        )
        st.plotly_chart(flow_fig, use_container_width=True)

        trend_fig = go.Figure()
        trend_fig.add_trace(
            go.Scatter(
                x=order_trend_df["day"],
                y=order_trend_df["cum_net_cashflow"],
                mode="lines+markers",
                name="Cumulative Net Cashflow",
                line=dict(color="#2962ff", width=3),
            )
        )
        trend_fig.add_hline(y=0, line_dash="dash", line_color="#848e9c")
        trend_fig.update_layout(
            template="plotly_dark",
            title="Account Dollar Trend (Sell Inflows - Buy Outflows)",
            xaxis_title="Trade Day",
            yaxis_title="Cumulative Net Dollar Flow",
            margin=dict(l=20, r=20, t=45, b=20),
            height=320,
        )
        st.plotly_chart(trend_fig, use_container_width=True)

        summary_col1, summary_col2, summary_col3, summary_col4 = st.columns(4)
        with summary_col1:
            st.metric("Total Buy Value", f"${order_trend_df['buy_value'].sum():,.2f}")
        with summary_col2:
            st.metric("Total Sell Value", f"${order_trend_df['sell_value'].sum():,.2f}")
        with summary_col3:
            net_flow = float(order_trend_df["net_cashflow"].sum())
            st.metric("Net Cashflow", f"${net_flow:,.2f}")
        with summary_col4:
            st.metric("Closed Orders", f"{int(order_trend_df['order_count'].sum())}")

        st.markdown("### Recent Closed Orders")
        table_df = order_flow_df.tail(50).iloc[::-1].copy()
        table_df["timestamp"] = table_df["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")
        table_df["price"] = table_df["price"].map(lambda x: f"${x:,.2f}")
        table_df["notional"] = table_df["notional"].map(lambda x: f"${x:,.2f}")
        table_df["side"] = table_df["side"].str.upper()
        table_df = table_df[["timestamp", "symbol", "side", "qty", "price", "notional"]]
        table_df.columns = ["Filled At", "Symbol", "Side", "Qty", "Avg Fill", "Dollar Value"]
        st.dataframe(table_df, use_container_width=True, hide_index=True)

    st.markdown("---")
    st.markdown("### Internal Trade Ledger")
    if not trades_df.empty:
        st.dataframe(trades_df, use_container_width=True, hide_index=True)
    else:
        st.info("Internal ledger is empty. Strategy has not logged submitted trade entries yet.")

# --- TAB 5: PLATFORM OVERRIDES ---
with tab_admin:
    st.subheader("🔒 Verification Lockbox & Security Platform Overrides")
    st.markdown("---")
    expected_hash = (config.DASHBOARD_PASSWORD_HASH or "").strip().lower()
    if not expected_hash:
        st.info("Emergency override is disabled until TRADOTX_DASHBOARD_PASSWORD_HASH is configured.")
    else:
        admin_user = st.text_input("Manager Username ID", placeholder="Type admin username...")
        admin_token = st.text_input("Security Authorization Key Token", type="password", placeholder="Type password...")

        if st.button("Verify Admin Authority Status", use_container_width=True):
            token_hash = _hash_password(admin_token).lower()
            if admin_user == "admin" and hmac.compare_digest(token_hash, expected_hash):
                st.session_state["tradotx_admin_override_verified"] = True
                st.success("🔒 Identity Verified. Emergency security override unlocked.")
            else:
                st.error("Authorization failed. Check credentials.")

        if st.session_state.get("tradotx_admin_override_verified"):
            if st.button("🛑 EMERGENCY PANIC BUTTON: CLOSE ALL PORTFOLIOS", type="primary", use_container_width=True):
                if is_live_connected:
                    alpaca_client.close_all_positions()
                    st.success("🚨 Market Order Instructions Routed: Closed out every open portfolio position globally!")


st.markdown("---")
st.subheader("📉 Trading Account Value Trend")
trend_range = st.radio(
    "Trend Window",
    ["1D", "5D", "1W", "2W", "1M", "3M", "6M", "1Y", "2Y"],
    horizontal=True,
    key="account_trend_range_selector",
)

account_trend_df, account_trend_message = build_account_trend_history(trend_range)
if account_trend_message is not None:
    st.info(account_trend_message)
elif account_trend_df.empty:
    st.info("No portfolio history is available for the selected range yet.")
else:
    trend_delta = float(account_trend_df.iloc[-1]["equity"] - account_trend_df.iloc[0]["equity"])
    trend_delta_pct = 0.0
    base_equity = float(account_trend_df.iloc[0]["equity"])
    if base_equity:
        trend_delta_pct = (trend_delta / base_equity) * 100.0

    header_col_a, header_col_b, header_col_c = st.columns(3)
    with header_col_a:
        st.metric("Current Portfolio Value", f"${float(account_trend_df.iloc[-1]['equity']):,.2f}")
    with header_col_b:
        st.metric("Range Change", f"${trend_delta:+,.2f}", f"{trend_delta_pct:+.2f}%")
    with header_col_c:
        st.metric("Data Points", f"{len(account_trend_df):,}")

    trend_color = "#00c853" if trend_delta >= 0 else "#ef5350"
    account_fig = go.Figure()
    account_fig.add_trace(
        go.Scatter(
            x=account_trend_df["timestamp"],
            y=account_trend_df["equity"],
            mode="lines",
            name="Live Portfolio Value",
            line=dict(color=trend_color, width=3),
            hovertemplate="%{x|%Y-%m-%d %H:%M}<br>$%{y:,.2f}<extra></extra>",
        )
    )
    account_fig.update_layout(
        template="plotly_dark",
        title=f"Live Portfolio Value Trend ({trend_range})",
        xaxis_title="Time",
        yaxis_title="Portfolio Value ($)",
        height=420,
        margin=dict(l=20, r=20, t=45, b=20),
        showlegend=False,
    )
    account_fig.update_yaxes(tickprefix="$")
    st.plotly_chart(account_fig, use_container_width=True)