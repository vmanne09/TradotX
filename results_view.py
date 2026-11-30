"""Paper account results (Positions tab): is the bot beating the S&P 500?

  1. Account vs SPY since the first trade (both indexed to 0%)
  2. Scorecard per strategy: trades, win rate, average return vs SPY over the same dates, total P&L
  3. Steady Uptrend: today's status and the picks it holds

Every closed trade comes from Alpaca's filled orders, so exits on Alpaca's servers (bracket stops and
targets) are counted too.
"""
from datetime import date

import pandas as pd
import streamlit as st

import config
import portfolio_view as pv
import results
import uptrend

ET = pv.ET


# ------------------------------------------------------------------ data
@st.cache_data(ttl=60, show_spinner=False)
def _filled_orders() -> pd.DataFrame:
    """All closed orders (newest 5,000), oldest first."""
    out, until = [], None
    for _ in range(10):
        params = {"status": "closed", "limit": 500, "direction": "desc", "nested": "false"}
        if until:
            params["until"] = until
        page = pv._trading().get("/orders", params) or []
        out += page
        if len(page) < 500:
            break
        until = page[-1]["submitted_at"]
    return results.orders_frame(out)


@st.cache_data(ttl=600, show_spinner=False)
def _spy_daily(start_iso: str) -> pd.Series:
    from alpaca.data.enums import DataFeed
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame
    req = StockBarsRequest(symbol_or_symbols="SPY", timeframe=TimeFrame.Day,
                           start=pd.Timestamp(start_iso).tz_localize("UTC").to_pydatetime(),
                           feed=DataFeed.SIP if config.DATA_FEED == "sip" else DataFeed.IEX)
    try:
        bars = (pv._market_data().get_stock_bars(req) or {}).get("SPY", [])
    except Exception:
        return pd.Series(dtype=float)
    idx = pd.to_datetime([b["t"] for b in bars], utc=True).tz_convert(ET)
    return pd.Series([b["c"] for b in bars], index=idx, dtype=float)


def _positions() -> dict:
    try:
        return {p["symbol"]: p for p in (pv._trading().get("/positions") or [])}
    except Exception:
        return {}


def _momentum_rows() -> list[dict]:
    df = pv._momentum_rows("1=1")
    return df.to_dict("records") if not df.empty else []


# ------------------------------------------------------------------ formatting
def _pct(x, signed=True):
    return "—" if x != x else (f"{x * 100:+.2f}%" if signed else f"{x * 100:.0f}%")


def _scorecard_html(card: pd.DataFrame) -> str:
    def edge_cell(v):
        if v != v:
            return "<td>—</td>"
        color = pv.GAIN if v > 0 else pv.LOSS
        word = "ahead" if v > 0 else "behind"
        return (f"<td><span class='tx-dot' style='background:{color}'></span>{v * 100:+.2f} pts "
                f"<span class='tx-muted'>{word}</span></td>")

    head = ("<tr><th>Strategy</th><th>Closed trades</th><th>Win rate</th><th>Avg return</th>"
            "<th>SPY, same dates</th><th>Edge vs SPY</th><th>Total P&amp;L</th><th>Best / worst</th></tr>")
    body = ""
    for _, r in card.iterrows():
        strong = " class='tx-total'" if r["Strategy"] == "All strategies" else ""
        body += (f"<tr{strong}><td>{r['Strategy']}</td><td>{r['Trades']}</td><td>{_pct(r['Win rate'], False)}</td>"
                 f"<td>{_pct(r['Avg return'])}</td><td>{_pct(r['SPY same dates'])}</td>{edge_cell(r['Edge vs SPY'])}"
                 f"<td>{r['Total P&L']:+,.2f}</td><td>{_pct(r['Best'])} / {_pct(r['Worst'])}</td></tr>")
    return f"<div class='tx-scroll'><table class='tx-table'>{head}{body}</table></div>"


CSS = f"""
<style>
.tx-table {{ width:100%; border-collapse:collapse; font-size:13px; color:{pv.TEXT}; }}
.tx-table th {{ text-align:left; font-weight:500; color:{pv.MUTED}; padding:6px 10px; border-bottom:1px solid {pv.GRID}; white-space:nowrap; }}
.tx-table td {{ padding:7px 10px; border-bottom:1px solid {pv.GRID}; white-space:nowrap; font-variant-numeric:tabular-nums; }}
.tx-table tr.tx-total td {{ font-weight:600; }}
.tx-scroll {{ overflow-x:auto; }}
.tx-dot {{ display:inline-block; width:8px; height:8px; border-radius:50%; margin-right:6px; }}
.tx-muted {{ color:{pv.MUTED}; font-size:12px; }}
.tx-banner {{ border-radius:8px; padding:10px 14px; margin:2px 0 10px; font-size:13px; color:{pv.TEXT};
              border:1px solid {pv.GRID}; background:#20201e; }}
</style>
"""


# ------------------------------------------------------------------ sections
def _account_vs_spy(orders: pd.DataFrame, spy: pd.Series):
    hist = pv._history("1A", "1D")
    start = orders["time"].min().normalize() if len(orders) else None
    month_ago = pd.Timestamp.now(tz=ET).normalize() - pd.Timedelta(days=30)
    window = min(start, month_ago) if start is not None else month_ago  # at least a month, so the chart reads
    hist = hist[hist["time"] >= window]
    bench = pd.DataFrame({"time": spy.index, "close": spy.values})
    if len(hist):
        bench = bench[bench["time"] >= hist["time"].iloc[0].normalize()]
    acct = (hist["equity"].iloc[-1] / hist["equity"].iloc[0] - 1) if len(hist) > 1 else 0.0
    idx = (bench["close"].iloc[-1] / bench["close"].iloc[0] - 1) if len(bench) > 1 else 0.0
    if start is None:
        since = "Past month · no trades yet, so the account is all cash"
    elif start > month_ago:
        since = f"Past month · first trade {start:%b %d}"
    else:
        since = f"Since the first trade, {start:%b %d, %Y}"

    with st.container(border=True):
        pv._card_title("Account vs S&P 500", f"{since} · both start at 0%")
        t = st.columns(3)
        t[0].metric("Account", _pct(acct), border=True)
        t[1].metric("SPY (buy and hold)", _pct(idx), border=True)
        gap = acct - idx
        t[2].metric("Bot vs SPY", f"{gap * 100:+.2f} pts", "ahead" if gap > 0 else "behind" if gap < 0 else "even",
                    delta_color="normal" if gap else "off", border=True)
        if len(hist) or len(bench):
            st.altair_chart(pv.performance_chart(hist, bench), width="stretch")


def _scorecard(trips: pd.DataFrame):
    with st.container(border=True):
        pv._card_title("Scorecard by strategy",
                       "Closed trades only. Each trade is compared with SPY from its buy day to its sell day; "
                       "averages are weighted by dollars invested.")
        if trips.empty:
            st.markdown("<div class='tx-empty'>No closed trades yet. Rows appear here after the first sale, "
                        "with the win rate and how each strategy did against simply holding SPY over the "
                        "same dates.</div>", unsafe_allow_html=True)
            return
        card = results.scorecard(trips)
        st.markdown(_scorecard_html(card), unsafe_allow_html=True)
        with st.expander(f"All closed trades ({len(trips)})"):
            view = trips.sort_values("exit_time", ascending=False).assign(
                bought=lambda d: d["entry_time"].dt.strftime("%Y-%m-%d"),
                sold=lambda d: d["exit_time"].dt.strftime("%Y-%m-%d %H:%M"),
                ret=lambda d: d["ret"] * 100, spy=lambda d: d["spy_ret"] * 100)
            st.dataframe(view[["strategy", "symbol", "bought", "sold", "qty", "entry", "exit", "pnl", "ret", "spy"]]
                         .rename(columns={"qty": "shares", "pnl": "P&L", "ret": "return %", "spy": "SPY %"})
                         .style.format({"shares": "{:g}", "entry": "${:,.2f}", "exit": "${:,.2f}", "P&L": "{:+,.2f}",
                                        "return %": "{:+.2f}", "SPY %": "{:+.2f}"}),
                         hide_index=True, width="stretch")


def _uptrend_section(positions: dict):
    model = uptrend.load_model()
    ok, why = uptrend.gate(model, pd.Timestamp.now(tz=ET).date())
    active = uptrend.rows("status IN ('pending','open','closing') ORDER BY id")
    on = config.UPTREND_ENABLED and config.ENABLE_LIVE_TRADING

    with st.container(border=True):
        pv._card_title("Steady Uptrend · bot picks",
                       f"Buys up to {config.UPTREND_MAX_POSITIONS} of the Steady Uptrend list "
                       f"({config.UPTREND_BUDGET_FRACTION:.0%} of the account, split evenly) after "
                       f"{config.UPTREND_ENTRY_AFTER} ET and sells each one {config.UPTREND_HOLD_SESSIONS} trading "
                       f"days after its ranking date, the 1-month horizon the backtest validated.")
        if not on:
            state = (f"<b style='color:{pv.LOSS}'>Off</b>: "
                     + ("set TRADOTX_UPTREND_ENABLED=true" if not config.UPTREND_ENABLED else "order routing is off"))
        elif ok:
            state = f"<b style='color:{pv.GAIN}'>Buying</b> when a slot is free"
        else:
            state = f"<b style='color:{pv.LOSS}'>New buys paused</b>: {why}"
        as_of = (model or {}).get("as_of", "—")
        st.markdown(f"<div class='tx-banner'>{state} · {len(active)}/{config.UPTREND_MAX_POSITIONS} slots used · "
                    f"list as of {as_of} · stop {config.UPTREND_STOP_MIN_PCT:.0%}–{config.UPTREND_STOP_MAX_PCT:.0%} "
                    f"below entry, set from each stock's volatility</div>", unsafe_allow_html=True)
        if not active:
            st.markdown("<div class='tx-empty'>No picks held yet. On trading days after 9:45 ET the bot buys "
                        "the top-ranked names it doesn't already own, one per cycle.</div>", unsafe_allow_html=True)
            return
        today = date.today()
        out = []
        for r in active:
            p = positions.get(r["symbol"], {})
            cost = (r["fill_price"] or r["decision_price"] or 0) * (r["qty"] or 0) or r["notional"]
            value = float(p.get("market_value") or 0)
            due = date.fromisoformat(r["exit_due"])
            out.append({"Symbol": r["symbol"], "Rank": r["rank"], "Status": r["status"], "Bought": r["entry_date"],
                        "Cost": cost, "Value now": value or None,
                        "Return %": float(p["unrealized_plpc"]) * 100 if p.get("unrealized_plpc") else None,
                        "Stop": r["stop_price"], "Sell on": r["exit_due"],
                        "Sells in": f"{max(0, (due - today).days)} days"})
        st.dataframe(pd.DataFrame(out).style.format({
            "Cost": "${:,.2f}", "Value now": "${:,.2f}", "Return %": "{:+.2f}", "Stop": "${:,.2f}"}, na_rep="—"),
            hide_index=True, width="stretch")


def render():
    if config.BROKER != "alpaca":
        st.info("Results use Alpaca account data; they aren't available for Robinhood.")
        return
    st.markdown(CSS, unsafe_allow_html=True)
    try:
        orders = _filled_orders()
    except Exception as exc:
        st.error(f"Could not load orders from Alpaca: {exc}")
        return
    month_back = pd.Timestamp.now(tz=ET) - pd.Timedelta(days=40)
    first = min(orders["time"].min(), month_back) if len(orders) else month_back  # covers the chart window
    spy = _spy_daily((first - pd.Timedelta(days=7)).strftime("%Y-%m-%d"))
    import probes
    import reversal
    trips = results.label(results.round_trips(orders), uptrend.rows(), _momentum_rows(), probes.rows(),
                          reversal.rows())
    trips = results.add_spy(trips, pd.Series(spy.values, index=spy.index.date))

    _account_vs_spy(orders, spy)
    _scorecard(trips)
    _uptrend_section(_positions())
