import subprocess
import sys

# 📦 AUTOMATED DEPENDENCY ANCHOR: Verifies and installs the autorefresh module if missing inside the .venv
try:
    from streamlit_autorefresh import st_autorefresh
except ModuleNotFoundError:
    print("📦 Autorefresh module missing. Automatically installing to environment...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "streamlit-autorefresh"])
    from streamlit_autorefresh import st_autorefresh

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
    </style>
""", unsafe_allow_html=True)

# 🌐 CONNECTIVITY LAYER: ENV-BASED CREDENTIALS
ALPACA_BASE_URL = config.BASE_URL
ALPACA_API_KEY = config.API_KEY
ALPACA_SECRET_KEY = config.SECRET_KEY

alpaca_client = None
is_live_connected = False
PAPER_START_BASIS = 100000.00

try:
    alpaca_client = tradeapi.REST(ALPACA_API_KEY, ALPACA_SECRET_KEY, ALPACA_BASE_URL, api_version='v2')
    alpaca_account_profile = alpaca_client.get_account()
    portfolio_net_worth = float(alpaca_account_profile.equity)
    liquid_cash_available = float(alpaca_account_profile.cash)
    current_capital_invested = portfolio_net_worth - liquid_cash_available
    open_positions_list = alpaca_client.list_positions()
    is_live_connected = True
except Exception as init_err:
    st.sidebar.error(f"⚠️ Network Authorization Failure: {init_err}")
    portfolio_net_worth, liquid_cash_available, current_capital_invested = PAPER_START_BASIS, PAPER_START_BASIS, 0.00
    open_positions_list = []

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

database.initialize_database()

# Main Header Controls
st.title("🚀 TradotX Beta Control Desk")
st.caption("Verified beta baseline for live paper trading and historical simulation on the broader S&P 100–style watchlist.")
st.markdown("---")

# Scoreboard Ribbon
col1, col2, col3, col4, col5, col6 = st.columns(6)
with col1: st.metric(label="📊 Live Portfolio Value", value=f"${portfolio_net_worth:,.2f}")
with col2: st.metric(label="💰 Available Cash Balance", value=f"${liquid_cash_available:,.2f}")
with col3: st.metric(label="🔒 Total Assets Invested", value=f"${current_capital_invested:,.2f}")
with col4:
    net_diff = portfolio_net_worth - PAPER_START_BASIS
    st.metric(label="📈 Net Performance Return", value=f"${net_diff:+,.2f}", delta=f"{(net_diff/PAPER_START_BASIS)*100:+.2f}% Growth")
with col5: st.metric(label="💼 Open Positions Count", value=f"{len(open_positions_list)} Active")
with col6: st.metric(label="🎯 Strategy Status Pulse", value="LIVE INTERFACE" if is_live_connected else "SIMULATING")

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
            est_stop, est_target = est_entry * 0.977, est_entry * 1.045
            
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
                    
                    st.slider(f"Stop (${est_stop:,.2f}) <- [Corridor] -> Target (${est_target:,.2f})", current_price * 0.95, current_price * 1.05, current_price, disabled=True, key=f"slide_{ticker}_{index}")
                    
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
        ledger_rows = []
        for pos in open_positions_list:
            symbol = pos.symbol
            qty = int(pos.qty)
            entry_price = float(pos.avg_entry_price)
            current_price = float(pos.current_price)
            total_unrealized_pl = float(pos.unrealized_pl)
            
            algo_stop_loss = entry_price * 0.982
            algo_profit_target = entry_price * 1.090  
            
            ledger_rows.append({
                "Stock Code": symbol,
                "Stock Name": COMPANY_DIRECTORY.get(symbol, "Unknown Asset"),
                "Shares": qty,
                "Entry Point": f"${entry_price:,.2f}",
                "Exit Floor (Stop)": f"${algo_stop_loss:,.2f}",
                "Exit Ceiling (Target)": f"${algo_profit_target:,.2f}",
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
    if not trades_df.empty: st.dataframe(trades_df, use_container_width=True, hide_index=True)
    else: st.info("Ledger completely empty. Awaiting engine breakout entry signals...")

# --- TAB 5: PLATFORM OVERRIDES ---
with tab_admin:
    st.subheader("🔒 Verification Lockbox & Security Platform Overrides")
    st.markdown("---")
    admin_user = st.text_input("Manager Username ID", placeholder="Type admin username...")
    admin_token = st.text_input("Security Authorization Key Token", type="password", placeholder="Type password...")
    if st.button("Verify Admin Authority Status", use_container_width=True):
        if admin_user == "admin" and admin_token == "caterpillar5to1":
            st.success("🔒 Identity Verified. Emergency security override unlocked.")
            if st.button("🛑 EMERGENCY PANIC BUTTON: CLOSE ALL PORTFOLIOS", type="primary", use_container_width=True):
                if is_live_connected:
                    alpaca_client.close_all_positions()
                    st.success("🚨 Market Order Instructions Routed: Closed out every open portfolio position globally!")