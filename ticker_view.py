"""Ticker Lookup tab: search a symbol, see this week's trend and the bot's buy-in / sell-out levels."""
import re

import altair as alt
import pandas as pd
import streamlit as st

import config
import lookup_cache
import lookup_engine
import movers_view
import tips
import top_view
import watchlist_view
import tiles
import whatif_view
from tiles import Tile
import market_hours
from portfolio_view import GAIN, LOSS, MUTED, PORTFOLIO, TEXT, _clock, _finish, market_session

SYMBOL_RE = re.compile(r"^[A-Z][A-Z.]{0,5}$")
EMA20_C, EMA50_C = "#ff9f1c", "#6f6b5c"  # categorical slot 2, recessive gray
UP_C, DOWN_C = "#2ee59d", LOSS  # bullish green, bearish red
TONE = {"good": "#2ee59d", "warn": "#ff9f1c", "bad": LOSS, "neutral": MUTED}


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
    ctx = {}

    def lookup():
        ctx["shown"] = _render_lookup(data_client)

    def shown():
        if "shown" not in ctx:  # the lookup tile is minimized: use the open ticker without drawing it
            ctx["shown"] = _current(data_client)
        return ctx["shown"]

    def checklist():
        if shown():
            _render_checklist(*shown()[:2])
        else:
            _waiting("Entry checklist", "The 4 buy checks for the ticker you look up appear here.")

    def planner():
        if shown():
            whatif_view.render(data_client, *shown())
        else:
            _waiting("What-if planner", "Look up a ticker to try sell and buy plans in dollars.")

    tiles.board("lookup", [
        Tile("lookup", "Ticker lookup", lookup, "L", frame=True, first=True),  # feeds the checklist and planner
        Tile("recent", "Recent lookups", _render_recent, "S"),
        Tile("whatif", "What-if planner", planner, "L"),
        Tile("checklist", "Entry checklist", checklist, "S"),
        Tile("weekly", "This week's watchlist", watchlist_view.render),
        Tile("movers", "Under-$10 movers", lambda: movers_view.render(data_client)),
        Tile("top_pick", "Top-10 lists", top_view.render_picker),
        Tile("top_list", "Top-10 list", top_view.render_open, show=bool(st.session_state.get("top_list"))),
    ])
    _scroll_to_lookup()


def _waiting(title: str, text: str):
    with st.container(border=True):
        st.markdown(_title(title) + f'<div class="tx-empty">{text}</div>', unsafe_allow_html=True)


def _current(data_client):
    """(symbol, assessment, extended-hours quote) for the open ticker, without drawing anything; None if none."""
    symbol = st.session_state.get("lookup_symbol")
    if not symbol or not SYMBOL_RE.match(symbol):
        return None
    payload, err = _lookup(data_client, symbol)
    if err or not payload:
        return None
    ext = None
    if market_session() != "regular":
        ext = _ext_quote(data_client, symbol, pd.Timestamp.now(tz="UTC").strftime("%Y%m%d%H%M"))
    return symbol, payload["a"], ext


def _scroll_to_lookup():
    """After a ticker click in any table, bring the lookup card into view (set by tips.ticker_link)."""
    n = st.session_state.pop(tips.SCROLL_FLAG, None)
    if not n:
        return
    target = st.session_state.pop(tips.SCROLL_TARGET, None) or ""
    # The iframe shares the app's origin, so it can scroll the parent page. `n` changes per click, so
    # Streamlit re-mounts the frame and the script runs again. No target = the top (tab bar + lookup card).
    st.iframe(
        f"""<script>/* {n} */
        setTimeout(function () {{
          var d = window.parent.document, m = d.querySelector('[data-testid="stMain"]'), t = "{target}";
          var el = t && d.getElementById(t);
          if (el) el.scrollIntoView({{behavior: "smooth", block: "start"}});
          else if (m) m.scrollTo({{top: 0, behavior: "smooth"}});
          else {{ var a = d.getElementById("tx-lookup-top"); if (a) a.scrollIntoView({{behavior: "smooth"}}); }}
        }}, 350);
        </script>""", height=1)


def _clock_state() -> tuple[bool, object]:
    """(market is open, next open) from Alpaca's clock; (False, None) if it can't be reached."""
    try:
        c = _clock()
        return bool(c.get("is_open")), c.get("next_open")
    except Exception:
        return False, None


def _lookup(data_client, symbol: str, force: bool = False):
    """(payload, error). Saved lookups are reused until the next 9:45 ET snapshot; a ticker that isn't saved
    (or a Re-assess click) is assessed as of now, with live prices while the market is open."""
    hit = None if force else lookup_cache.get(symbol)
    if hit is not None:
        return hit, None
    is_open, next_open = _clock_state()
    payload, err = lookup_engine.assess_symbol(data_client, symbol, is_open, next_open)
    if payload:
        lookup_cache.put(symbol, payload, payload["fresh_until"])
    return payload, err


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
        st.markdown(_title("Recent lookups", RECENT_TIP, "Re-assessed 9:45–10:00 ET each trading day", align="r"),
                    unsafe_allow_html=True)
        if not rows:
            st.markdown('<div class="tx-empty">Tickers you assess appear here.</div>', unsafe_allow_html=True)
            return
        _render_recent_table(rows)


def _freshness(payload: dict) -> str:
    """' · live prices 10:02 ET · next refresh Thu 09:45 ET' (or 'computed ...' outside market hours)."""
    try:
        nxt = pd.Timestamp(payload["fresh_until"]).tz_convert("America/New_York")
        if payload.get("live") and payload.get("price_time") is not None:
            t = pd.Timestamp(payload["price_time"]).tz_convert("America/New_York")
            head = f" · live prices {t:%b %d %H:%M} ET"
        else:
            made = pd.Timestamp(payload["computed_at"]).tz_convert("America/New_York")
            head = f" · computed {made:%b %d %H:%M} ET"
        return f"{head} · next refresh {nxt:%a %H:%M} ET"
    except Exception:
        return ""


@st.cache_data(ttl=60, show_spinner=False)
def _ext_quote(_client, symbol: str, minute: str) -> dict | None:
    """Latest extended-hours price, re-fetched at most once a minute (`minute` is the cache key)."""
    return lookup_engine.extended_quote(_client, symbol, pd.Timestamp.now(tz="UTC").to_pydatetime())


def _ext_line(ext: dict) -> str:
    close = ext["close"]
    chg = ext["price"] / close - 1 if close else 0.0
    px = (lambda x: f"${x:,.4f}") if ext["price"] < 1 else _usd
    c = GAIN if chg > 0 else LOSS if chg < 0 else TEXT
    return (f'<div style="display:flex;align-items:center;flex-wrap:wrap;gap:6px;font-size:.85rem;color:#a6a18c;'
            f'margin:-4px 0 10px"><span style="color:{TEXT};font-weight:600">{market_hours.label(ext["session"])}'
            f'</span><span style="color:{TEXT};font-variant-numeric:tabular-nums;font-weight:700">{px(ext["price"])}'
            f'</span><span style="color:{c}">{chg * 100:+.1f}% vs {ext["close_day"]:%a} close {px(close)}</span>'
            f'<span>· {ext["time"]:%a %H:%M} ET, about 16 min delayed · {ext["volume"]:,.0f} shares</span>'
            f'{tips.tip(EXT_TIP, "l")}</div>')


def _reassess(symbol: str):
    st.session_state["_reassess"] = symbol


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

    force = st.session_state.pop("_reassess", None) == symbol
    with st.spinner(f"Assessing {symbol}…"):
        payload, err = _lookup(data_client, symbol, force=force)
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
    ext = None
    if market_session() != "regular":
        ext = _ext_quote(data_client, symbol, pd.Timestamp.now(tz="UTC").strftime("%Y%m%d%H%M"))
        if ext:
            st.markdown(_ext_line(ext), unsafe_allow_html=True)
    st.button("Re-assess now", key="reassess_btn", icon=":material/refresh:", type="tertiary",
              on_click=_reassess, args=(symbol,),
              help="Recompute this ticker as of this moment (live prices while the market is open) instead of "
                   "showing the saved 9:45 ET snapshot.")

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

    st.caption("TradotX's mechanical rules applied to one ticker: not a forecast or investment advice. Replay "
               "tests found no proven edge for the swing rules (about +$0.10 a trade over 2 years).")
    return symbol, a, ext


def _render_checklist(symbol: str, a: dict):
    """Entry checklist for the open lookup; lives in the side column under Recent lookups."""
    with st.container(border=True):
        passed = sum(1 for _, ok, _ in a["checks"] if ok)
        st.markdown(_title(f"Entry checklist · {symbol}", CHECKLIST_TIP,
                           f"{passed} of {len(a['checks'])} passed", align="r"), unsafe_allow_html=True)
        st.markdown("".join(
            f'<div style="display:flex;align-items:flex-start;gap:10px;padding:5px 0;font-size:.85rem;color:{TEXT}">'
            f'<span style="color:{"#2ee59d" if ok else LOSS};font-weight:700">{"✓" if ok else "✗"}</span>'
            f'<span style="flex:1"><span style="display:inline-flex;align-items:center">{name}'
            f'{tips.tip(CHECK_TIPS[name], "r") if name in CHECK_TIPS else ""}</span>'
            f'<br><span style="color:#a6a18c;font-size:.78rem">{detail}</span></span></div>'
            for name, ok, detail in a["checks"]), unsafe_allow_html=True)


# ------------------------------------------------------------------ explanations behind the i icons
ODDS_PCT_TIP = (
    "Out of every 100 past days that looked like today, this many ended **higher** (or **lower**) after "
    "this period.\n"
    "50% is a coin flip, 55% a slight lean, 65%+ a strong lean.\n"
    "Card colour: green leans up, red leans down, grey when the signals disagree.")
ODDS_USD_TIP = (
    "The typical (middle) price change after this period on those similar days: half did better, half "
    "worse. The line below shows it on a sample investment. Not a promise.")
ODDS_DETAIL_TIP = (
    "**8 in 10 outcomes:** 8 out of 10 similar past periods ended between these two prices.\n"
    "**Similar days:** how many past days matched today. The \"independent\" count is the honest sample "
    "size; under about 30 is weak evidence.\n"
    "**Any day:** how often this stock rose over this period on any day at all. If the card's % is close "
    "to it, today's setup adds little.")
RECENT_TIP = (
    "Stocks you've looked up recently. Click a ticker to reopen it; click a column header to sort.\n"
    "**Tkr colour:** what the bot would do: grey waiting, green buy, red sell signal, amber paused (shaky "
    "market).\n"
    "**Buy ≤:** the most the bot would pay. **Tgt:** where it would take profit. **Stop:** where it would "
    "cut the loss.\n"
    "**✓:** how many of the 4 buy checks pass (green all, amber one short, red more).\n"
    "**Every morning 9:45–10:00 ET** the bot re-checks every stock here with live prices.")
FRESH_TIP = (
    "**When it's checked:** saved stocks are re-checked every trading day between **9:45 and 10:00 ET**, "
    "15 minutes after the market opens. A new ticker you search is checked **right then**; **Re-assess "
    "now** does the same for a saved one.\n"
    "**Live prices** during the regular session (9:30 AM-4:00 PM ET) come from one exchange (IEX) in real time; "
    "full-market data is 15 minutes late on the free plan. Outside those hours the latest pre-market, after-hours "
    "or overnight price shows under the status.\n"
    "**Volume** is compared with what's normal by the same time of day, so early-morning readings stay "
    "fair.")
EXT_TIP = (
    "US stocks now trade about 23 hours a day, Sunday 8 PM to Friday 8 PM ET: **pre-market** 4:00-9:30 AM, the "
    "**regular session** 9:30 AM-4:00 PM, **after-hours** 4:00-8:00 PM and **overnight** 8:00 PM-4:00 AM.\n"
    "This is the latest price from outside the regular session. Far fewer shares trade then, so prices can jump "
    "around and the gap between buy and sell prices is wider; only limit orders work, and stop orders don't "
    "trigger.\n"
    "The bot's levels and odds above still use regular-session prices, which its rules were built and tested on.")
STATUS_TIP = (
    "What the bot would do with this stock today, by its own rules:\n"
    "**Waiting:** not every buy check passes yet.\n"
    "**Would buy:** every check passes.\n"
    "**Exit signal:** its sell rules fire; only matters if you already own it.\n"
    "**Paused:** it would buy, but buying is on hold while the whole market is shaky.")
TREND_TIP = (
    "Which way the price has been heading.\n"
    "**Uptrend:** rising; the price is above its longer-term average and the 20-day average went up this "
    "week. **Downtrend:** falling. **Sideways:** no clear direction.\n"
    "**Regime** (the stock's mood): **bull** = price and 20-day average above the 50-day average, "
    "**bear** = both below, **chop** = in between.")
CHANGE_TIP = (
    "How much the price moved over the last 5 trading days (about a week). Green = up, red = down. The "
    "line underneath is the same over about a month.")
RANGE_TIP = (
    "The lowest and highest price of the last 5 trading days. Compare with today's price to see whether "
    "it's near the top or bottom of the week.")
MOVE_TIP = (
    "How far the price normally swings in a week, up or down (from its average daily range, called ATR). "
    "It shows size, not direction: bigger = more jumpy. News can blow past it.")
CHART_TIP = (
    "**Yellow:** daily closing price. **Orange:** 20-day average. **Grey:** 50-day average (the "
    "longer-term trend).\n"
    "Price above both lines, with orange above grey, = uptrend.\n"
    "**Shaded band:** where the bot would buy. **Dashed lines:** profit target (top) and stop-loss "
    "(bottom). Hover for daily values.")
LEVELS_TIP = (
    "The plan the bot would follow if it bought today: where to buy, where to take profit, where to cut "
    "the loss.\n"
    "**ATR** ({atr}, {pct:.1f}% of the price) is how much this stock typically moves in a day. The levels "
    "are spaced by it, so jumpy stocks get wider levels.")
ZONE_TIP = (
    "The price range the bot is willing to pay: a small dip toward the 20-day average. Paying more is "
    "chasing. If the price is below the 20-day average, the bot waits for it to climb back.")
TARGET_TIP = (
    "Take-profit: the bot sells here to lock in the gain (middle of the buy zone + {m:g}× ATR). The % and "
    "$ show the gain on a sample investment.")
STOP_TIP = (
    "Stop-loss: the bot sells here to cap the loss (middle of the buy zone − {m:g}× ATR). The % and $ "
    "show the loss on a sample investment. A big overnight drop can sell below it.")
RR_TIP = (
    "How much you aim to win for each $1 you risk: {rr:.1f} : 1 means risking $1 to make ${rr:.2f}.\n"
    "You'd break even if only about **{be:.0f}% of trades** hit the target before the stop. A good ratio "
    "doesn't make the target likely.")
EXIT_TIP = (
    "The bot may sell before the target or stop: when the stock looks overheated (RSI this high), when "
    "trading dries up, or when the price closes below its 20-day average.")
CHECKLIST_TIP = (
    "The 4 tests a stock must pass (✓) before the bot buys. Each ✗ shows what's missing; the grey line "
    "gives today's reading and what the rule needs.")
CHECK_TIPS = {
    "RSI in buy band": (
        "RSI is a 0–100 gauge of recent push. The bot buys only inside this band: not overheated, but "
        "showing some strength. The band shifts with the stock's mood (regime)."),
    "Volume participation": (
        "Is enough trading happening? RVOL compares today's volume with normal (1.0 = normal). Above the "
        "bar means real buyers are behind the move."),
    "RSI turning up": ("RSI must be rising today, so the bot buys as the stock turns up, not while it's still sliding."),
    "Uptrend": (
        "The price and its 20-day average must both be above the 50-day average: the stock is in a "
        "longer-term climb."),
}
