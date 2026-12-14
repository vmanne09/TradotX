import sqlite3
import pandas as pd
import streamlit as st
from datetime import datetime, timedelta

import agents_view
import alerts
import assessment
import config
import broker
import engine
import indicators
import market_hours
import database
import portfolio_view
import results_view
import reversal
import simulator_view
import ticker_view
import theme
import tiles
import tips
import uptrend
from tiles import Tile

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


GUIDE_MD = """
**TradotX** is a robot that trades stocks with **pretend money** (a "paper" account), following fixed rules.
Nothing here is real money or investment advice. Hover any **ⓘ** for a plain-English explanation.

**Six words to know**
- **Position:** a stock you own. **P&L:** profit and loss; *unrealized* = not sold yet.
- **S&P 500 / SPY:** the 500 biggest US companies bundled together, the "average market" to beat.
- **Trend:** which way the price has been heading (up, down, sideways).
- **RSI:** a 0–100 gauge of recent push. Low = beaten down, high = overheated.
- **RVOL:** how busy trading is vs normal. 2.0 = twice as busy.
- **Stop-loss / target:** automatic sells that cap a loss / lock in a gain.

**The robot's strategies** (each owns its own stocks)
- **Swing:** buys healthy watchlist stocks after a small dip.
- **Momentum:** chases fast movers 9:32–11:00 AM, sells all by 3:50 PM.
- **Steady Uptrend:** holds up to 5 calm risers for about a month.
- **Reversal (test):** buys 10 big weekly losers before the close, sells 5 days later.
- **Crypto:** a small bot trading cryptocurrency around the clock.

**What each tab answers**
- **Overview:** How am I doing, and am I beating the market?
- **Results:** Are the experiments working?
- **Ticker Lookup:** Should I care about this one stock? Plus cheap movers and Top-10 lists.
- **Action Desk:** Buy or sell by hand, with safety exits attached.
- **Positions:** What do I own, and which strategy is earning its keep?
- **Bot Logs:** What has the robot been doing, and why?

**Trading hours** (US Eastern time)
Stocks now trade about 23 hours a day, Sunday 8 PM to Friday 8 PM: **pre-market** 4:00–9:30 AM, the **regular
session** 9:30 AM–4:00 PM, **after-hours** 4:00–8:00 PM and **overnight** 8:00 PM–4:00 AM. The robot trades only
in the regular session, when most shares change hands and its rules were tested. Outside it, the Ticker Lookup
shows the latest price, about 16 minutes late.

**Make it your own**
Every section is a widget. Click **Customize dashboard** in the sidebar, then drag a widget's **⠿⠿** grip to move
it, drag its yellow corner to resize it, and **✕** to remove it; **Add widget** brings removed ones back and
**Reset this tab** restores the original layout. Press **Done** (or Esc) when finished. The **▾** on any widget
minimizes it. Layout changes are instant and don't reload any data; they're saved in this browser.

**A simple daily routine**
1. **Overview:** up or down today? Beating SPY?
2. **Bot Logs:** anything paused or unusual?
3. **Ticker Lookup** after 9:45 AM: how did your saved stocks open?
4. **Positions:** which strategies are working?

**Tip:** click a yellow ticker in any table to open it; click a column header to sort.
"""

# ---------------------------------------------------------
# Top Bar & Navigation
# ---------------------------------------------------------
with st.sidebar:
    st.markdown('<div class="tx-brand">TRADOT<b>X</b></div>'
                '<div class="tx-brand-sub">Quant command deck</div>', unsafe_allow_html=True)
    st.write("")
    if st.button("Refresh signals", icon=":material/refresh:", width="stretch", type="primary",
                 help="Reloads every panel with fresh market data right now."):
        st.cache_data.clear()
        st.rerun()
    with st.popover("New here? Quick guide", icon=":material/school:", width="stretch"):
        st.markdown(GUIDE_MD)
    st.markdown(tiles.CSS + tiles.SIDEBAR_BUTTON, unsafe_allow_html=True)  # layout edits run in the browser

    def _kv(label, value, ok=True, tip=""):
        return (f'<div class="tx-kv"><span style="display:inline-flex;align-items:center">{label}'
                f'{tips.tip(tip, "l") if tip else ""}</span><b class="{"" if ok else "off"}">{value}</b></div>')

    st.markdown(
        '<div class="tx-card-title" style="display:flex;align-items:center;margin:14px 0 6px">System</div>'
        + _kv("Market", market_hours.label(portfolio_view.market_session()).upper(),
              portfolio_view.market_session() == "regular",
              "Which trading session is live. **Regular session** 9:30 AM–4:00 PM ET is the only one the bot "
              "trades in. **Pre-market** 4:00–9:30 AM, **after-hours** 4:00–8:00 PM and **overnight** 8:00 PM–4:00 "
              "AM trade on far fewer shares, with limit orders only.")
        + _kv("Broker", "ALPACA", tip="The brokerage (the company that holds the account and places "
              "trades) the bot uses.")
        + _kv("Account", "PAPER" if config.ALPACA_PAPER else "LIVE MONEY", config.ALPACA_PAPER,
              "**PAPER** = pretend money for practice. Nothing here touches real funds.")
        + _kv("Order routing", "ON" if config.ENABLE_LIVE_TRADING else "OFF", config.ENABLE_LIVE_TRADING,
              "**ON** = the bot actually places its (paper) trades. **OFF** = it only writes down what it would do.")
        + _kv("Regime filter", "ACTIVE" if config.ENABLE_REGIME_SWITCH else "OFF", config.ENABLE_REGIME_SWITCH,
              "Makes the buy rules stricter or looser depending on the market's mood: rising (bull), falling "
              "(bear) or sideways (chop).")
        + _kv("Max positions", str(config.MAX_OPEN_POSITIONS),
              tip="The most stocks the Swing strategy will own at the same time."),
        unsafe_allow_html=True)
    st.markdown(f'<div class="tx-status" style="margin-top:14px"><span class="tx-live"></span>'
                f'Last sync {datetime.now().strftime("%H:%M:%S")}</div>', unsafe_allow_html=True)
    st.iframe(tips.EDGE_JS, height=1)  # keeps info bubbles inside the window
    st.iframe(tiles.SCRIPT, height=1)  # customizable dashboard grid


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
near_misses = []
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
                # Near miss: every buy check passes but one. Shows what could become a setup next.
                try:
                    a = assessment.assess(bars_dict[symbol])
                    failed = [(n, d) for n, ok, d in a.get("checks", []) if not ok] if a.get("ok") else []
                    if len(failed) == 1:
                        near_misses.append({"symbol": symbol, "price": current_price, "missing": failed[0][0],
                                            "detail": failed[0][1], "zone_high": a["zone_high"],
                                            "target": a["target"], "stop": a["stop"], "rr": a["reward_risk"],
                                            "regime": regime})
                except Exception:
                    pass
    except Exception:
        continue

# ---------------------------------------------------------
# Tabs: Workflow Navigation
# ---------------------------------------------------------
attention = alerts.unseen()
ACTION_LABEL = f":material/bolt: Action Desk ({len(entry_suggestions) + len(exit_suggestions)})"
LOGS_LABEL = ":material/terminal: Bot Logs" + (f" · {len(attention)} ⚠" if attention else "")
TAB_LABELS = [
    ":material/radar: Overview",
    ":material/science: Results",
    ":material/travel_explore: Ticker Lookup",
    ACTION_LABEL,
    f":material/account_balance_wallet: Positions ({len(pos_map)})",
    LOGS_LABEL,
]


tab_live, tab_results, tab_lookup, tab_action, tab_positions, tab_logs = st.tabs(TAB_LABELS)

# Jump to a tab when asked (Overview "Signals" card, ticker links on other tabs). Tabs switch in the browser
# without a rerun, so the jump is a click on the tab button from a tiny same-origin script.
_goto = st.session_state.pop("_goto_tab", None)
if _goto:
    with st.sidebar:
        st.iframe(f"""<script>/* {datetime.now().timestamp()} */
        setTimeout(function () {{
          var d = window.parent.document, want = {_goto.upper()!r};
          var b = Array.from(d.querySelectorAll('button[data-baseweb="tab"]'))
                       .find(function (x) {{ return x.innerText.toUpperCase().indexOf(want) >= 0; }});
          if (b && b.getAttribute('aria-selected') !== 'true') b.click();
        }}, 250);
        </script>""", height=1)


def section_title(title: str, tip: str = "", note: str = ""):
    """Card heading in the deck style, with an optional info icon and a one-line note."""
    st.markdown(f'<div class="tx-card-title" style="display:flex;align-items:center">{title}'
                f'{tips.tip(tip, "l") if tip else ""}</div>'
                + (f'<div class="tx-card-note">{note}</div>' if note else ""), unsafe_allow_html=True)


def empty_state(text: str):
    st.markdown(f'<div class="tx-empty">{text}</div>', unsafe_allow_html=True)


SIGNALS_TIP = (
    "What the Swing strategy sees on its watchlist right now.\n**Buy setups:** stocks passing every buy rule. "
    "**Sell signals:** stocks you own that hit a sell rule. **Near misses:** stocks one check away from a buy, "
    "the ones to watch.\nThe buy and sell buttons are on the **Action Desk**, so nothing can be ordered by "
    "accident from this page.")
NEAR_TIP = (
    "Watchlist stocks that pass every buy check but one. They're the likeliest to turn into a buy setup soon.\n"
    "**Missing:** the one check that fails, with today's reading. **Buy ≤ / Target / Stop / R:R:** the plan the "
    "bot would use if it bought (R:R = how much it aims to win for each $1 it risks).\nVolume is often the missing "
    "check early in the day, because the day's trading has only just started.")
ACTION_TIP = (
    "Trade by hand instead of waiting for the bot. Every order goes to the **paper** (pretend-money) "
    "account.\n"
    "**Entry setups:** watchlist stocks that pass every buy rule right now. The button buys with a safety "
    "net already attached: an automatic sell at a profit target (TP) and at a loss limit, the stop-loss "
    "(SL).\n"
    "**Exit signals:** stocks you own that hit a sell rule. The button sells the whole position.")
POSITIONS_TIP = (
    "Every stock the account owns right now.\n"
    "**Agent:** which bot strategy bought it; that strategy also decides when to sell.\n"
    "**Unrealized P&L:** your gain (green) or loss (red) if you sold at today's price. It isn't locked in "
    "until you sell.\n"
    "Click a column header to sort.")
LOGS_TIP = (
    "The bot's diary, newest first: every scan, buy, sell, pause and error.\n"
    "**⚠ counter** (on the tab): things worth a look from the last 7 days: errors, failed or blocked orders, the "
    "bot restarting, and the weekly safety brake kicking in. **Needs attention** lists just those; **Mark as seen** "
    "clears the counter.\n**Trades:** only buys, sells and fills. Search finds a ticker or a word such as "
    "**PROBE** or **error**.")

# --- TAB 0: LIVE PORTFOLIO ---
def _goto_action():
    st.session_state["_goto_tab"] = "Action Desk"


def _names(rows, key="symbol", n=4):
    names = [r[key] for r in rows[:n]]
    return ", ".join(names) + (f" +{len(rows) - n}" if len(rows) > n else "")


def _signals():
    # Signals at a glance; the buttons that place orders stay on the Action Desk, away from an auto-refreshing page.
    sc = st.columns([1.3, 1.3, 1.3, 1.1], vertical_alignment="center")
    sc[0].markdown(f'<div class="tx-kicker">Buy setups{tips.tip(SIGNALS_TIP, "l")}</div>'
                   f'<div class="tx-sig" style="color:{theme.GAIN if entry_suggestions else theme.MUTED}">'
                   f'{len(entry_suggestions)}<span>{_names(entry_suggestions) or "none right now"}</span></div>',
                   unsafe_allow_html=True)
    sc[1].markdown(f'<div class="tx-kicker">Sell signals</div>'
                   f'<div class="tx-sig" style="color:{theme.LOSS if exit_suggestions else theme.MUTED}">'
                   f'{len(exit_suggestions)}<span>{_names(exit_suggestions) or "none right now"}</span></div>',
                   unsafe_allow_html=True)
    sc[2].markdown(f'<div class="tx-kicker">Near misses</div>'
                   f'<div class="tx-sig" style="color:{theme.WARN if near_misses else theme.MUTED}">'
                   f'{len(near_misses)}<span>{_names(near_misses) or "none right now"}</span></div>',
                   unsafe_allow_html=True)
    # Inside the Overview's auto-refresh fragment, so a full rerun is needed for the tab jump to fire.
    if sc[3].button("Action Desk", icon=":material/arrow_forward:", width="stretch",
                    type="primary" if entry_suggestions or exit_suggestions else "secondary"):
        _goto_action()
        st.rerun()


with tab_live:
    portfolio_view.render(TARGET_WATCHLIST, lead=[Tile("signals", "Signals", _signals, frame=True)])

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

    def _entries():
        with st.container(border=True):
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
                        help=("Already holding the most stocks allowed (see Max positions in the sidebar)." if btn_disabled
                              else "Buys in the paper account with two automatic sells attached: one at the profit "
                                   "target (TP), one at the stop-loss (SL)."),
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

    def _exits():
        with st.container(border=True):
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
                                     width="stretch", help="Sells all your shares of this stock right away at the current price."):
                            try:
                                trading_broker.submit_exit_order(sym, x["signed_qty"], position_side=x["side"])
                                st.success(f"Exit order sent for {sym}!")
                                st.cache_data.clear()
                                st.rerun()
                            except Exception as e:
                                st.error(f"Failed to submit exit for {sym}: {e}")

    def _near():
        with st.container(border=True):
            section_title(f"Near misses ({len(near_misses)})", NEAR_TIP,
                          "Watchlist stocks one check away from a buy setup. Click a ticker to open it in Ticker Lookup.")
            if near_misses:
                nm = pd.DataFrame([{"Ticker": r["symbol"], "Price": r["price"], "Missing": r["missing"],
                                    "Today": r["detail"], "Buy ≤": r["zone_high"], "Target": r["target"],
                                    "Stop": r["stop"], "R:R": r["rr"]} for r in near_misses])
                price = "${:,.2f}"
                st.dataframe(tips.sortable(nm, {"Price": price, "Buy ≤": price, "Target": price, "Stop": price,
                                                "R:R": "{:.1f}"}, colors={"Missing": lambda v: theme.WARN})
                             .map(lambda v: tips.TICKER_STYLE, subset=["Ticker"]),
                             width="stretch", hide_index=True, **tips.ticker_link("near_table", nm["Ticker"]))
            else:
                empty_state("No watchlist stock is one check away from a buy right now.")

    tiles.board("action", [Tile("entries", "Entry setups", _entries, "M"),
                           Tile("exits", "Exit signals", _exits, "M"),
                           Tile("near", "Near misses", _near)])

# --- TAB 2: ACTIVE PORTFOLIO ---
def _holdings():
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


with tab_positions:
    tiles.board("positions", [Tile("holdings", "Active holdings", _holdings)] + results_view.tiles())

# --- BOT LOGS ---
def _mark_seen(up_to: int):
    alerts.mark_seen(up_to)
    st.session_state["log_view"] = "All"


def _telemetry():
    with st.container(border=True):
        section_title("Bot telemetry", LOGS_TIP, "Latest 200 entries from the background bot, newest first.")
        try:
            with sqlite3.connect(database.DB_NAME, timeout=10) as conn:
                logs_df = pd.read_sql_query("SELECT id, timestamp, message FROM bot_logs ORDER BY id DESC LIMIT 200", conn)
            if not logs_df.empty:
                kinds = logs_df["message"].map(alerts.kind)
                n_att = len(attention)
                views = {f"Needs attention ({n_att})": "att", "Trades": "trade", "All": "all"}
                default = next(iter(views)) if n_att else "All"
                if st.session_state.get("log_view") not in views:
                    st.session_state["log_view"] = default
                f1, f2, f3 = st.columns([3, 3, 1.2], vertical_alignment="center")
                view = views[f1.segmented_control("Show", list(views), key="log_view", label_visibility="collapsed")
                             or "All"]
                q = f2.text_input("Filter logs", placeholder="Search: ticker, ENTRY, PROBE, error…",
                                  label_visibility="collapsed", key="log_filter")
                f3.button("Mark as seen", key="logs_seen", icon=":material/done_all:", width="stretch",
                          disabled=not n_att, on_click=_mark_seen, args=(int(logs_df["id"].max()),),
                          help="Clears the ⚠ counter on the tab. New problems will show up again.")
                if view == "att":
                    shown = (pd.DataFrame(attention) if attention else logs_df.iloc[0:0])[["timestamp", "message"]]
                elif view == "trade":
                    shown = logs_df[kinds == "trade"][["timestamp", "message"]]
                else:
                    shown = logs_df[["timestamp", "message"]]
                if q:
                    shown = shown[shown["message"].str.contains(q, case=False, regex=False, na=False)]
                if shown.empty:
                    empty_state("Nothing needs your attention: no errors, blocked orders or restarts since you last "
                                "marked the log as seen." if view == "att" else "No log lines match.")
                else:
                    st.dataframe(shown, width="stretch", hide_index=True, height=520,
                                 column_config={"timestamp": st.column_config.TextColumn("Time", width="small"),
                                                "message": st.column_config.TextColumn("Message", width="large")})
            else:
                empty_state("No bot activity logged yet. Lines appear once the background bot is running.")
        except Exception as exc:
            st.warning(f"Could not load bot logs: {exc}")


with tab_logs:
    tiles.board("logs", [Tile("agents", "Agent grid · live", agents_view.render),
                         Tile("telemetry", "Bot telemetry", _telemetry)])
