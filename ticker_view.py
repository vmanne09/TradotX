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
import lookup_cache
import movers_view
import tips
import top_view
from portfolio_view import GAIN, LOSS, MUTED, PORTFOLIO, TEXT, _clock, _finish

SYMBOL_RE = re.compile(r"^[A-Z][A-Z.]{0,5}$")
EMA20_C, EMA50_C = "#ff9f1c", "#6f6b5c"  # categorical slot 2, recessive gray
UP_C, DOWN_C = "#2ee59d", LOSS  # bullish green, bearish red
TONE = {"good": "#2ee59d", "warn": "#ff9f1c", "bad": LOSS, "neutral": MUTED}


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


LABEL = "font-size:.72rem;letter-spacing:.06em;text-transform:uppercase;color:#a6a18c;font-weight:600"
CARD = "background:#0e0e0c;border:1px solid #2b2814;border-radius:14px;padding:14px 16px"


def _odds_card(h: dict, position_usd: float, align: str = "c") -> str:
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
    row = "display:flex;justify-content:space-between;align-items:center;gap:6px"
    return (f'<div style="{CARD};border-top:3px solid {c}">'
            f'<div style="{row}"><span style="{LABEL}">Next {h["label"]}</span>'
            f'<span style="font-size:.75rem;font-weight:600;color:{c};white-space:nowrap">{"▲" if up else "▼"} {lean}</span></div>'
            f'<div style="display:flex;align-items:center;font-size:1.6rem;font-weight:700;color:{c};'
            f'font-variant-numeric:tabular-nums;margin-top:6px">{p * 100:.0f}% {word}{tips.tip(ODDS_PCT_TIP, align)}</div>'
            f'<div style="display:flex;align-items:center;flex-wrap:wrap;font-size:1.05rem;font-weight:700;color:{c};'
            f'font-variant-numeric:tabular-nums">{sign}${abs(h["usd_per_share"]):,.2f}'
            f'<span style="font-size:.78rem;font-weight:500;color:#a6a18c;margin-left:5px">per share, typical</span>'
            f'{tips.tip(ODDS_USD_TIP, align)}</div>'
            f'<div style="font-size:.8rem;color:#a6a18c;margin-top:2px">{pos_sign}${abs(h["usd_position"]):,.2f} on a ${position_usd:,.0f} position</div>'
            f'<div style="display:flex;gap:2px;height:8px;border-radius:99px;overflow:hidden;margin:10px 0 4px">'
            f'<i style="width:{h["p_up"] * 100:.1f}%;background:{UP_C}"></i><i style="width:{h["p_down"] * 100:.1f}%;background:{DOWN_C}"></i></div>'
            f'<div style="display:flex;justify-content:space-between;font-size:.75rem;color:#a6a18c">'
            f'<span>Up {h["p_up"] * 100:.0f}%</span><span>Down {h["p_down"] * 100:.0f}%</span></div>'
            f'<div style="font-size:.76rem;line-height:1.55;color:#a6a18c;margin-top:8px;padding-top:8px;'
            f'border-top:1px solid #2b2814">'
            f'<div style="display:flex;align-items:center">Range and sample{tips.tip(ODDS_DETAIL_TIP, align)}</div>'
            f'<div>8 in 10: <b style="color:#a6a18c;font-weight:500;font-variant-numeric:tabular-nums">'
            f'${h["price_lo"]:,.2f}–${h["price_hi"]:,.2f}</b></div>'
            f'<div><b style="color:#a6a18c;font-weight:500">{h["similar_days"]}</b> similar days '
            f'(≈{h["independent"]} independent)</div>'
            f'<div>Any day: <b style="color:#a6a18c;font-weight:500">{h["p_up_overall"] * 100:.0f}% up</b></div>'
            f'</div></div>')


def _compute_odds(data_client, symbol: str) -> dict:
    try:
        hist = _long_history(data_client, symbol)
    except Exception as exc:
        return {"ok": False, "reason": f"couldn't load long history ({exc})."}
    return assessment.forward_odds(hist)


def _title(text: str, tip_text: str = "", note: str = "", align: str = "l") -> str:
    t = tips.tip(tip_text, align) if tip_text else ""
    return (f'<div class="tx-card-title" style="display:flex;align-items:center">{text}{t}</div>'
            + (f'<div class="tx-card-note">{note}</div>' if note else ""))


def _render_odds(o: dict, symbol: str):
    if not o["ok"]:
        st.info(f"Odds unavailable: {o['reason']}")
        return
    zone = {"low": "RSI under 40", "mid": "RSI 40-60", "high": "RSI over 60"}[o["rsi_zone"]]
    pos = config.BASE_CAPITAL * 0.25
    how = (f"**How these odds are made:** TradotX looked back {o['years']:.1f} years at {symbol} and picked out "
           f"the days that looked like today: same trend regime ({o['regime']}) and same RSI zone ({zone}). For "
           "each one it checked where the price was 1 week, 2 weeks and 1 month later.\n"
           "**Small samples** are pulled toward the stock's overall up-rate, so a handful of lucky days can't "
           "look like a sure thing.\nHistorical frequencies, not predictions.")
    with st.container(border=True):
        st.markdown(_title("Odds of going up or down", how,
                           f"Past days like today: {o['regime']} regime, {zone} · hover the i icons to read a card"),
                    unsafe_allow_html=True)
        cols = st.columns(len(o["horizons"]))
        for i, (col, h) in enumerate(zip(cols, o["horizons"])):
            align = "l" if i == 0 else "r" if i == len(cols) - 1 else "c"
            col.markdown(_odds_card(h, pos, align), unsafe_allow_html=True)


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


def _tile(label: str, value: str, note: str = "", color: str = TEXT, tip_text: str = "", align: str = "c") -> str:
    t = tips.tip(tip_text, align) if tip_text else ""
    return (f'<div style="{CARD};height:100%">'
            f'<div style="{LABEL};display:flex;align-items:center">{label}{t}</div>'
            f'<div style="font-family:JetBrains Mono,monospace;font-size:clamp(1rem,1.45vw,1.25rem);font-weight:600;color:{color};font-variant-numeric:tabular-nums;margin-top:4px;overflow-wrap:normal;word-break:keep-all">{value}</div>'
            f'<div style="font-size:.78rem;color:#a6a18c;margin-top:2px">{note}</div></div>')


def render(data_client):
    st.markdown('<div id="tx-lookup-top"></div>', unsafe_allow_html=True)
    main, side = st.columns([2.5, 1.5], gap="medium")
    with main:
        _render_lookup(data_client)
    with side:
        _render_recent()  # after the lookup, so a new search shows up in the list right away
    st.write("")
    movers_view.render(data_client)
    st.write("")
    top_view.render()
    _scroll_to_lookup()


def _scroll_to_lookup():
    """After a ticker click in any table, bring the lookup card into view (set by tips.ticker_link)."""
    n = st.session_state.pop(tips.SCROLL_FLAG, None)
    if not n:
        return
    # The iframe shares the app's origin, so it can scroll the parent page. `n` changes per click, so
    # Streamlit re-mounts the frame and the script runs again.
    st.iframe(
        f"""<script>/* {n} */
        setTimeout(function () {{
          var d = window.parent.document, m = d.querySelector('[data-testid="stMain"]');
          if (m) m.scrollTo({{top: 0, behavior: "smooth"}});  // tab bar + lookup card
          else {{ var a = d.getElementById("tx-lookup-top"); if (a) a.scrollIntoView({{behavior: "smooth"}}); }}
        }}, 250);
        </script>""", height=1)


def _next_open():
    try:
        return _clock().get("next_open")
    except Exception:
        return None


def _lookup(data_client, symbol: str):
    """(payload, error). Served from the once-per-trading-day cache when possible."""
    hit = lookup_cache.get(symbol)
    if hit is not None:
        return hit, None
    try:
        data = _bars(data_client, symbol)
    except Exception as exc:
        return None, f"Couldn't load {symbol}: {exc}"
    if symbol not in data:
        return None, f"No daily data for {symbol}. Check the symbol."
    a = assessment.assess(data[symbol], market_stressed=_stressed(data.get("SPY")))
    if not a["ok"]:
        return None, f"{symbol}: {a['reason']}"
    fresh_until = lookup_cache.next_refresh(_next_open())
    payload = {"a": a, "odds": _compute_odds(data_client, symbol), "fresh_until": fresh_until,
               "computed_at": datetime.now().astimezone()}
    lookup_cache.put(symbol, payload, fresh_until)
    return payload, None


def _recent_df(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame([{"Tkr": r["symbol"], "Buy ≤": r["zone_high"], "Tgt": r["target"],
                          "Stop": r["stop"], "✓": sum(1 for _, ok in r["checks"] if ok), "_tone": r["tone"],
                          "_n": len(r["checks"])} for r in rows])


def _render_recent_table(rows: list[dict]):
    df = _recent_df(rows)
    tone = dict(zip(df["Tkr"], df["_tone"]))
    n = int(df["_n"].max()) if len(df) else 4
    price = "{:,.2f}"
    st.dataframe(tips.sortable(df.drop(columns=["_tone", "_n"]),
                               {"Buy ≤": price, "Tgt": price, "Stop": price, "✓": f"{{:.0f}}/{n}"},
                               colors={"Tkr": lambda v: TONE.get(tone.get(v), MUTED),
                                       "✓": lambda v: "#2ee59d" if v >= n else ("#ff9f1c" if v >= n - 1 else LOSS)}),
                 hide_index=True, width="stretch", **tips.ticker_link("recent_table", df["Tkr"], "Tkr"))


def _render_recent():
    rows = lookup_cache.recent()
    with st.container(border=True):
        st.markdown(_title("Recent lookups", RECENT_TIP, "Saved once per trading day", align="r"),
                    unsafe_allow_html=True)
        if not rows:
            st.markdown('<div class="tx-empty">Tickers you assess appear here.</div>', unsafe_allow_html=True)
            return
        _render_recent_table(rows)


def _freshness(payload: dict) -> str:
    """' · computed Nov 25 10:02 · refreshes Wed 9:30 ET' for cached lookups."""
    try:
        made = pd.Timestamp(payload["computed_at"]).tz_convert("America/New_York")
        nxt = pd.Timestamp(payload["fresh_until"]).tz_convert("America/New_York")
        return f" · computed {made:%b %d %H:%M} · refreshes {nxt:%a %H:%M} ET"
    except Exception:
        return ""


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
        st.markdown('<div class="tx-empty">Type a US stock ticker and press Assess to see this week’s trend '
                    'and where the bot would buy and sell.</div>', unsafe_allow_html=True)
        return
    if not SYMBOL_RE.match(symbol):
        st.warning(f"“{symbol}” doesn't look like a US stock ticker.")
        return

    with st.spinner(f"Loading {symbol}…"):
        payload, err = _lookup(data_client, symbol)
    if err:
        st.warning(err)
        return
    a = payload["a"]

    tone = TONE[a["tone"]]
    st.markdown(
        f'<div style="display:flex;align-items:baseline;gap:12px;flex-wrap:wrap;margin:6px 0 0">'
        f'<span style="font-size:1.6rem;font-weight:700;color:{TEXT}">{symbol}</span>'
        f'<span style="font-size:1.6rem;font-weight:700;color:{TEXT};font-variant-numeric:tabular-nums">{_usd(a["close"])}</span></div>'
        f'<div style="display:flex;align-items:center;flex-wrap:wrap;color:#a6a18c;font-size:.8rem;margin-bottom:8px">'
        f'Last daily bar {a["as_of"]:%b %d}{_freshness(payload)}{tips.tip(FRESH_TIP, "l")}</div>'
        f'<div style="display:inline-flex;align-items:center;gap:8px;padding:6px 12px;border-radius:99px;'
        f'border:1px solid {tone};color:{TEXT};font-size:.85rem;margin:0 0 14px">'
        f'<i style="width:8px;height:8px;border-radius:99px;background:{tone};display:inline-block"></i>{a["status"]}'
        f'{tips.tip(STATUS_TIP, "l")}</div>',
        unsafe_allow_html=True)

    wk_color = GAIN if a["week_change"] >= 0 else LOSS
    cols = st.columns(4)
    tiles = [
        ("Trend", a["trend"], f"{a['regime'].title()} regime · 20-day avg {a['ema20_slope'] * 100:+.1f}% this week",
         TEXT, TREND_TIP, "l"),
        ("5-day change", f"{a['week_change'] * 100:+.2f}%", f"1 month {a['month_change'] * 100:+.1f}%", wk_color,
         CHANGE_TIP, "c"),
        ("Week range", f"{_usd(a['week_low'])} – {_usd(a['week_high'])}", "Low and high, last 5 sessions", TEXT,
         RANGE_TIP, "c"),
        ("Typical week move", f"±{_usd(a['range_high'] - a['close'])}",
         f"{_usd(a['range_low'])} – {_usd(a['range_high'])} if volatility holds", TEXT, MOVE_TIP, "r"),
    ]
    for col, t in zip(cols, tiles):
        col.markdown(_tile(*t), unsafe_allow_html=True)

    st.write("")
    _render_odds(payload["odds"], symbol)
    st.write("")
    left, right = st.columns([3, 2])
    with left:
        with st.container(border=True):
            st.markdown(_title("Price, last 90 sessions", CHART_TIP,
                               "Band = buy-in zone · dashed lines = target and stop"), unsafe_allow_html=True)
            st.altair_chart(_price_chart(a), width="stretch")
    with right:
        rr = a["reward_risk"]
        with st.container(border=True):
            st.markdown(_title("Buy and sell levels", LEVELS_TIP.format(atr=_usd(a["atr"]), pct=a["atr_pct"] * 100),
                               f"If the bot bought now · ATR {_usd(a['atr'])} ({a['atr_pct'] * 100:.1f}% of price)",
                               align="r"), unsafe_allow_html=True)
            rows = [
                ("Buy-in zone", f"{_usd(a['zone_low'])} – {_usd(a['zone_high'])}", a["zone_note"], ZONE_TIP),
                ("Sell target", _usd(a["target"]),
                 f"{a['reward_pct'] * 100:+.1f}% · {a['reward_usd']:+,.2f} USD on {_usd(a['position_usd'])}",
                 TARGET_TIP.format(m=config.TAKE_PROFIT_ATR_MULTIPLIER)),
                ("Stop-loss", _usd(a["stop"]),
                 f"{a['risk_pct'] * 100:+.1f}% · {a['risk_usd']:+,.2f} USD on {_usd(a['position_usd'])}",
                 STOP_TIP.format(m=config.STOP_LOSS_ATR_MULTIPLIER)),
                ("Reward : risk", f"{rr:.1f} : 1", "From the middle of the buy-in zone",
                 RR_TIP.format(rr=rr, be=100 / (1 + rr))),
                ("Early exit", f"RSI above {a['exit_rsi']:.0f}", "Or volume fades, or a close under the 20-day avg",
                 EXIT_TIP),
            ]
            st.markdown("".join(
                f'<div style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 12px;padding:9px 0;border-bottom:1px solid #2b2814">'
                f'<div style="flex:1 1 140px;min-width:0"><div style="display:flex;align-items:center;color:{TEXT};'
                f'font-size:.88rem;font-weight:600">{k}{tips.tip(t, "l")}</div>'
                f'<div style="color:#a6a18c;font-size:.76rem">{n}</div></div>'
                f'<div style="color:{TEXT};font-weight:700;font-variant-numeric:tabular-nums">{v}</div></div>'
                for k, v, n, t in rows), unsafe_allow_html=True)
        with st.container(border=True):
            passed = sum(1 for _, ok, _ in a["checks"] if ok)
            st.markdown(_title("Entry checklist", CHECKLIST_TIP, f"{passed} of {len(a['checks'])} passed", align="r"),
                        unsafe_allow_html=True)
            st.markdown("".join(
                f'<div style="display:flex;align-items:flex-start;gap:10px;padding:5px 0;font-size:.85rem;color:{TEXT}">'
                f'<span style="color:{"#2ee59d" if ok else LOSS};font-weight:700">{"✓" if ok else "✗"}</span>'
                f'<span style="flex:1"><span style="display:inline-flex;align-items:center">{name}'
                f'{tips.tip(CHECK_TIPS[name], "r") if name in CHECK_TIPS else ""}</span>'
                f'<br><span style="color:#a6a18c;font-size:.78rem">{detail}</span></span></div>'
                for name, ok, detail in a["checks"]), unsafe_allow_html=True)

    st.caption("TradotX's mechanical rules applied to one ticker: not a forecast or investment advice. Replay "
               "tests found no proven edge for the swing rules (about +$0.10 a trade over 2 years).")


# ------------------------------------------------------------------ explanations behind the i icons
ODDS_PCT_TIP = ("Out of every 100 past days that looked like today, this many ended **higher** (or lower) after "
                "this period.\n50% is a coin flip, 55% a slight lean, 65%+ a strong lean.\n"
                "Card colour: green leans up, red leans down, grey when the odds and the typical $ move disagree.")
ODDS_USD_TIP = ("The **middle (median)** price change after this period on those similar days: half did better, "
                "half worse. The line below scales it to a sample position. Not a promise.")
ODDS_DETAIL_TIP = ("**8 in 10 outcomes:** 80% of similar past periods ended between these two prices; 1 in 10 "
                   "ended below the low figure and 1 in 10 above the high one.\n"
                   "**Similar days:** how many past days matched today. Neighbouring days overlap (a 1-month window "
                   "shares most days with the next), so the independent count is the honest sample size; under "
                   "about 30 is weak evidence.\n"
                   "**Any day:** how often this stock rose over this period on any day. If the card's % is close to "
                   "it, today's setup adds little.")
RECENT_TIP = ("Click a ticker to reopen it; click any column header to sort.\n**Tkr:** ticker, coloured by what the bot would do: grey waiting, "
              "green buy, red exit signal, amber paused by market stress.\n**Buy ≤:** top of the buy-in zone, the most the bot would pay (the full zone is on the ticker card). **Tgt:** "
              "sell target. **Stop:** stop-loss.\n**✓:** entry checks passed (green all, amber one short, red more).\n"
              "Each ticker is computed once per trading day and shown from the saved copy until the next market "
              "open. Click a ticker in the table to reopen it.")
FRESH_TIP = ("Each ticker is computed **once per trading day** and saved. Searching it again shows the saved copy "
             "until the next market open, so prices here can lag the live quote during the day.")
STATUS_TIP = ("What the swing bot would do with this stock today, by its own rules:\n"
              "**Waiting:** not every entry check passes yet.\n**Would buy:** every check passes.\n"
              "**Exit signal:** its sell rules fire; only matters if you already own it.\n"
              "**Paused:** setup met, but new buys are blocked while the market is under stress.")
TREND_TIP = ("**Uptrend:** bull regime and the 20-day average rose over the last 5 sessions. **Downtrend:** bear "
             "regime and falling. Anything else is **Sideways**.\nRegime: **bull** when price and the 20-day "
             "average are above the 50-day average, **bear** when both are below, **chop** in between.")
CHANGE_TIP = ("Today's close vs the close 5 trading days ago (about a week). Green = up, red = down. The line "
              "underneath is the same over about a month (21 sessions).")
RANGE_TIP = ("Lowest low and highest high of the last 5 sessions. Compare with today's price to see whether it "
             "sits near the top or bottom of the week.")
MOVE_TIP = ("How far the price might normally swing in a week, either way: the average daily range (ATR) scaled "
            "to 5 days. It shows size, not direction. Bigger = more volatile; news can blow past it.")
CHART_TIP = ("**Yellow:** daily close. **Orange:** 20-day average. **Grey:** 50-day average.\nPrice above both "
             "averages, with orange above grey, is an uptrend.\n**Shaded band:** the buy-in zone. "
             "**Dashed lines:** sell target (top) and stop-loss (bottom). Hover the chart for daily values.")
LEVELS_TIP = ("The bracket order the bot would place if it bought today.\n**ATR** ({atr}, {pct:.1f}% of price) is "
              "the stock's average daily range. Every level is a multiple of it, so levels sit further away on "
              "stocks that normally move more.")
ZONE_TIP = ("The price range the bot is willing to pay: a pullback toward the 20-day average, never more than one "
            "ATR below today's price. Above it is chasing. If the price is under the 20-day average, the bot waits "
            "for it to get back above.")
TARGET_TIP = ("Take-profit price: the middle of the buy-in zone plus {m:g}× ATR. The % and $ figures are the gain "
              "if it's reached, on a sample position.")
STOP_TIP = ("Where the bot sells to cap the loss: the middle of the buy-in zone minus {m:g}× ATR. The % and $ "
            "figures are the loss if it's hit. An overnight gap can fill below this price.")
RR_TIP = ("Distance to the target ÷ distance to the stop. {rr:.1f} : 1 means each $1 risked aims to make "
          "${rr:.2f}.\nTo break even, only about **{be:.0f}% of trades** need to reach the target before the stop. "
          "A good ratio doesn't make the target likely.")
EXIT_TIP = ("The bot may sell before the target or stop: when RSI climbs this high (stretched), when volume dries "
            "up, or when the price closes below the 20-day average.")
CHECKLIST_TIP = ("Every check must pass (✓) before the bot buys. Each ✗ shows what is still missing; the grey line "
                 "under it gives today's value and what the rule needs.")
CHECK_TIPS = {
    "RSI in buy band": ("RSI (0–100) measures recent momentum. The bot buys only inside this band: low enough that "
                        "the stock isn't overheated, high enough to show strength. The band shifts with the regime."),
    "Volume participation": ("RVOL = today's volume ÷ its usual volume. Above the threshold means real buying "
                             "interest is behind the move, not a thin drift."),
    "RSI turning up": ("RSI must be rising today, so the bot buys as momentum turns up rather than while it is "
                       "still falling."),
    "Uptrend": "Price and the 20-day average must both be above the 50-day average.",
}
