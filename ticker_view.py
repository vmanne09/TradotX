"""Ticker Lookup tab: search a symbol, see this week's trend and the bot's buy-in / sell-out levels."""
import re
from datetime import datetime, timedelta

import altair as alt
import pandas as pd
import streamlit as st
from alpaca.data.enums import Adjustment, DataFeed
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

import assessment
import config
import indicators
import top_view
from portfolio_view import GAIN, LOSS, MUTED, PORTFOLIO, TEXT, _finish

SYMBOL_RE = re.compile(r"^[A-Z][A-Z.]{0,5}$")
EMA20_C, EMA50_C = "#d95926", "#7a7970"  # categorical slot 2, recessive gray
UP_C, DOWN_C = "#0ca30c", LOSS  # bullish green, bearish red
TONE = {"good": "#0ca30c", "warn": "#e0a400", "bad": LOSS, "neutral": MUTED}


@st.cache_data(ttl=300, show_spinner=False)
def _bars(_client, symbol: str) -> dict:
    req = StockBarsRequest(symbol_or_symbols=[symbol, "SPY"], timeframe=TimeFrame.Day,
                           start=datetime.now() - timedelta(days=200))
    df = _client.get_stock_bars(req).df
    out = {}
    if df.empty:
        return out
    for sym in df.index.get_level_values("symbol").unique():
        out[sym] = df.xs(sym, level="symbol").copy()
    return out


@st.cache_data(ttl=3600, show_spinner=False)
def _long_history(_client, symbol: str) -> pd.DataFrame:
    """5 years of split-adjusted daily bars (SIP is free once data is 15+ minutes old)."""
    req = StockBarsRequest(symbol_or_symbols=symbol, timeframe=TimeFrame.Day, feed=DataFeed.SIP,
                           adjustment=Adjustment.SPLIT, start=datetime.now() - timedelta(days=5 * 365 + 90),
                           end=datetime.now() - timedelta(minutes=16))
    df = _client.get_stock_bars(req).df
    return df.xs(symbol, level="symbol").copy() if not df.empty else df


def _odds_card(h: dict, position_usd: float) -> str:
    up = h["bullish"]
    c = UP_C if up else DOWN_C
    if up != (h["usd_per_share"] >= 0):  # odds and typical move disagree: no clear lean
        c = MUTED
    p = h["p_up"] if up else h["p_down"]
    word = "up" if up else "down"
    sign = "+" if h["usd_per_share"] >= 0 else "-"
    lean = "Bullish" if up else "Bearish"
    if abs(h["p_up"] - 0.5) < 0.05:
        lean = "Slightly " + lean.lower()
    if c == MUTED:
        lean = "About even"
    pos_sign = "+" if h["usd_position"] >= 0 else "-"
    return (f'<div style="background:#1a1a19;border:1px solid #2a2a28;border-top:3px solid {c};border-radius:14px;padding:14px 16px">'
            f'<div style="display:flex;justify-content:space-between;align-items:center">'
            f'<span style="font-size:.72rem;letter-spacing:.06em;text-transform:uppercase;color:#9a998f;font-weight:600">Next {h["label"]}</span>'
            f'<span style="font-size:.75rem;font-weight:600;color:{c}">{"▲" if up else "▼"} {lean}</span></div>'
            f'<div style="font-size:1.6rem;font-weight:700;color:{c};font-variant-numeric:tabular-nums;margin-top:6px">{p * 100:.0f}% {word}</div>'
            f'<div style="font-size:1.05rem;font-weight:700;color:{c};font-variant-numeric:tabular-nums">'
            f'{sign}${abs(h["usd_per_share"]):,.2f}<span style="font-size:.78rem;font-weight:500;color:#9a998f"> per share (typical)</span></div>'
            f'<div style="font-size:.8rem;color:#c3c2b7;margin-top:2px">{pos_sign}${abs(h["usd_position"]):,.2f} on a ${position_usd:,.0f} position</div>'
            f'<div style="display:flex;gap:2px;height:8px;border-radius:99px;overflow:hidden;margin:10px 0 4px">'
            f'<i style="width:{h["p_up"] * 100:.1f}%;background:{UP_C}"></i><i style="width:{h["p_down"] * 100:.1f}%;background:{DOWN_C}"></i></div>'
            f'<div style="display:flex;justify-content:space-between;font-size:.75rem;color:#9a998f">'
            f'<span>Up {h["p_up"] * 100:.0f}%</span><span>Down {h["p_down"] * 100:.0f}%</span></div>'
            f'<div style="font-size:.76rem;color:#9a998f;margin-top:8px">8 in 10 outcomes: ${h["price_lo"]:,.2f} – ${h["price_hi"]:,.2f}<br>'
            f'{h["similar_days"]} similar days (≈{h["independent"]} independent) · all days {h["p_up_overall"] * 100:.0f}% up</div></div>')


def _render_odds(data_client, symbol: str):
    try:
        hist = _long_history(data_client, symbol)
    except Exception as exc:
        st.info(f"Odds unavailable: couldn't load long history ({exc}).")
        return
    o = assessment.forward_odds(hist)
    if not o["ok"]:
        st.info(f"Odds unavailable: {o['reason']}")
        return
    zone = {"low": "RSI under 40", "mid": "RSI 40-60", "high": "RSI over 60"}[o["rsi_zone"]]
    pos = config.BASE_CAPITAL * 0.25
    with st.container(border=True):
        st.markdown('<div class="tx-card-title">Odds of going up or down</div>'
                    f'<div class="tx-card-note">How often {symbol} rose or fell over each period in the last '
                    f'{o["years"]:.1f} years, on days like today ({o["regime"]} regime, {zone}). '
                    'Green = more often up, red = more often down; dollar figure is the typical (median) move.</div>',
                    unsafe_allow_html=True)
        cols = st.columns(len(o["horizons"]))
        for col, h in zip(cols, o["horizons"]):
            col.markdown(_odds_card(h, pos), unsafe_allow_html=True)


def _stressed(spy: pd.DataFrame | None) -> bool:
    if spy is None or spy.empty:
        return False
    today = datetime.now().date()
    closes = spy["close"]
    closes = closes[closes.index.tz_convert("America/New_York").date < today]
    return indicators.market_stress(closes)[0]


def _usd(x: float) -> str:
    return f"${x:,.2f}"


def _price_chart(a: dict):
    c = a["chart"].rename_axis("date").reset_index()
    long = c.melt("date", ["close", "ema20", "ema50"], var_name="key", value_name="price")
    names = {"close": "Price", "ema20": "20-day avg", "ema50": "50-day avg"}
    long["Series"] = long["key"].map(names)
    color = alt.Color("Series:N", scale=alt.Scale(domain=list(names.values()), range=[PORTFOLIO, EMA20_C, EMA50_C]),
                      legend=alt.Legend(orient="top", title=None, labelColor=TEXT, symbolType="stroke"))
    lo = min(long["price"].min(), a["stop"]) * 0.98
    hi = max(long["price"].max(), a["target"]) * 1.02
    sc = alt.Scale(domain=[lo, hi], zero=False, nice=False)
    y = alt.Y("price:Q", title=None, scale=sc, axis=alt.Axis(format="$,.0f", tickCount=5))
    x = alt.X("date:T", title=None, axis=alt.Axis(format="%b %d", grid=False, labelOverlap=True, tickCount=6))
    lines = alt.Chart(long).mark_line(strokeWidth=2, interpolate="monotone").encode(
        x=x, y=y, color=color, strokeWidth=alt.condition("datum.key == 'close'", alt.value(2.2), alt.value(1.4)))
    zone = alt.Chart(pd.DataFrame({"lo": [a["zone_low"]], "hi": [a["zone_high"]]})).mark_rect(
        color=PORTFOLIO, opacity=0.14).encode(y=alt.Y("lo:Q", scale=sc), y2="hi:Q")
    levels = pd.DataFrame({"price": [a["target"], a["stop"]], "label": [
        f"Sell target {_usd(a['target'])}", f"Stop {_usd(a['stop'])}"], "c": [GAIN, LOSS]})
    rules = alt.Chart(levels).mark_rule(strokeDash=[5, 4], strokeWidth=1.5).encode(
        y=alt.Y("price:Q", scale=sc), color=alt.Color("c:N", scale=None, legend=None))
    labels = alt.Chart(levels).mark_text(align="left", dx=4, dy=-7, fontSize=11, color=TEXT).encode(
        x=alt.value(0), y=alt.Y("price:Q", scale=sc), text="label:N")
    hover = alt.selection_point(fields=["date"], nearest=True, on="pointerover", empty=False, clear="pointerout")
    wide = c.rename(columns=names)
    targets = alt.Chart(wide).mark_rule(strokeWidth=14, opacity=0).encode(
        x="date:T", tooltip=[alt.Tooltip("date:T", title="Date", format="%b %d"),
                             *[alt.Tooltip(f"{n}:Q", format="$,.2f") for n in names.values()]]).add_params(hover)
    rule = alt.Chart(wide).mark_rule(color=MUTED, strokeWidth=1).encode(x="date:T").transform_filter(hover)
    return _finish(alt.layer(zone, rules, labels, lines, targets, rule), 320)


def _tile(label: str, value: str, note: str = "", color: str = TEXT) -> str:
    return (f'<div style="background:#1a1a19;border:1px solid #2a2a28;border-radius:14px;padding:14px 16px;height:100%">'
            f'<div style="font-size:.72rem;letter-spacing:.06em;text-transform:uppercase;color:#9a998f;font-weight:600">{label}</div>'
            f'<div style="font-size:1.35rem;font-weight:700;color:{color};font-variant-numeric:tabular-nums;margin-top:4px">{value}</div>'
            f'<div style="font-size:.78rem;color:#9a998f;margin-top:2px">{note}</div></div>')


def render(data_client):
    _render_lookup(data_client)
    st.write("")
    top_view.render()


def _render_lookup(data_client):
    with st.form("ticker_lookup", border=False):
        c1, c2 = st.columns([4, 1])
        raw = c1.text_input("Ticker", placeholder="Search a ticker, e.g. NVDA", label_visibility="collapsed")
        go = c2.form_submit_button("Assess", width="stretch", type="primary")
    symbol = (raw or "").strip().upper()
    if go and symbol:
        st.session_state["lookup_symbol"] = symbol
    symbol = st.session_state.get("lookup_symbol")
    if not symbol:
        st.markdown('<div class="tx-empty">Type a US stock ticker and press Assess to see this week\'s trend '
                    'and where the bot would buy and sell.</div>', unsafe_allow_html=True)
        return
    if not SYMBOL_RE.match(symbol):
        st.warning(f"“{symbol}” doesn't look like a US stock ticker.")
        return

    with st.spinner(f"Loading {symbol}…"):
        try:
            data = _bars(data_client, symbol)
        except Exception as exc:
            st.error(f"Couldn't load {symbol}: {exc}")
            return
    if symbol not in data:
        st.warning(f"No daily data for {symbol}. Check the symbol.")
        return
    a = assessment.assess(data[symbol], market_stressed=_stressed(data.get("SPY")))
    if not a["ok"]:
        st.warning(f"{symbol}: {a['reason']}")
        return

    tone = TONE[a["tone"]]
    st.markdown(
        f'<div style="display:flex;align-items:baseline;gap:14px;flex-wrap:wrap;margin:6px 0 2px">'
        f'<span style="font-size:1.6rem;font-weight:700;color:{TEXT}">{symbol}</span>'
        f'<span style="font-size:1.6rem;font-weight:700;color:{TEXT};font-variant-numeric:tabular-nums">{_usd(a["close"])}</span>'
        f'<span style="color:#9a998f;font-size:.85rem">last daily bar {a["as_of"]:%b %d}</span></div>'
        f'<div style="display:inline-flex;align-items:center;gap:8px;padding:6px 12px;border-radius:99px;'
        f'border:1px solid {tone};color:{TEXT};font-size:.85rem;margin:6px 0 14px">'
        f'<i style="width:8px;height:8px;border-radius:99px;background:{tone};display:inline-block"></i>{a["status"]}</div>',
        unsafe_allow_html=True)

    wk_color = GAIN if a["week_change"] >= 0 else LOSS
    cols = st.columns(4)
    tiles = [
        ("This week's trend", a["trend"], f"{a['regime'].title()} regime · 20-day avg {a['ema20_slope'] * 100:+.1f}% this week"),
        ("5-day change", f"{a['week_change'] * 100:+.2f}%", f"1 month {a['month_change'] * 100:+.1f}%", wk_color),
        ("This week's range", f"{_usd(a['week_low'])} – {_usd(a['week_high'])}", "Low and high of the last 5 sessions"),
        ("Typical move next week", f"±{_usd(a['range_high'] - a['close'])}",
         f"{_usd(a['range_low'])} – {_usd(a['range_high'])} if volatility holds"),
    ]
    for col, t in zip(cols, tiles):
        col.markdown(_tile(*t), unsafe_allow_html=True)

    st.write("")
    _render_odds(data_client, symbol)
    st.write("")
    left, right = st.columns([3, 2])
    with left:
        with st.container(border=True):
            st.markdown('<div class="tx-card-title">Price, last 90 sessions</div>'
                        '<div class="tx-card-note">Shaded band is the buy-in zone; dashed lines are the bot\'s stop and target.</div>',
                        unsafe_allow_html=True)
            st.altair_chart(_price_chart(a), width="stretch")
    with right:
        with st.container(border=True):
            st.markdown('<div class="tx-card-title">Buy-in and sell-out levels</div>'
                        f'<div class="tx-card-note">The bot\'s bracket rules: stop 1.5× and target 4× the daily range '
                        f'(ATR {_usd(a["atr"])}, {a["atr_pct"] * 100:.1f}% of price).</div>', unsafe_allow_html=True)
            rows = [
                ("Buy-in zone", f"{_usd(a['zone_low'])} – {_usd(a['zone_high'])}", a["zone_note"]),
                ("Sell target", _usd(a["target"]),
                 f"{a['reward_pct'] * 100:+.1f}% · {a['reward_usd']:+,.2f} USD on {_usd(a['position_usd'])}"),
                ("Stop-loss", _usd(a["stop"]),
                 f"{a['risk_pct'] * 100:+.1f}% · {a['risk_usd']:+,.2f} USD on {_usd(a['position_usd'])}"),
                ("Reward : risk", f"{a['reward_risk']:.1f} : 1", "Measured from the middle of the buy-in zone"),
                ("Early exit", f"RSI above {a['exit_rsi']:.0f}", "Or volume fades, or price closes under the 20-day avg"),
            ]
            st.markdown("".join(
                f'<div style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 12px;padding:9px 0;border-bottom:1px solid #2a2a28">'
                f'<div style="flex:1 1 140px;min-width:0"><div style="color:{TEXT};font-size:.88rem;font-weight:600">{k}</div>'
                f'<div style="color:#9a998f;font-size:.76rem">{n}</div></div>'
                f'<div style="color:{TEXT};font-weight:700;font-variant-numeric:tabular-nums">{v}</div></div>'
                for k, v, n in rows), unsafe_allow_html=True)
        with st.container(border=True):
            st.markdown('<div class="tx-card-title">Entry checklist</div>', unsafe_allow_html=True)
            st.markdown("".join(
                f'<div style="display:flex;gap:10px;padding:5px 0;font-size:.85rem;color:{TEXT}">'
                f'<span style="color:{"#0ca30c" if ok else LOSS};font-weight:700">{"✓" if ok else "✗"}</span>'
                f'<span>{name} <span style="color:#9a998f">· {detail}</span></span></div>'
                for name, ok, detail in a["checks"]), unsafe_allow_html=True)

    st.caption("These are TradotX's mechanical rules applied to one ticker, not a forecast or investment advice. "
               "Replay tests found no proven edge for the swing rules (about +$0.10 a trade over 2 years). "
               "The odds are historical frequencies for this stock, not predictions; overlapping periods mean "
               "far fewer independent samples than days, and 55% is close to a coin flip.")
