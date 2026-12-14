"""Overview tab: a live, chart-first view of the portfolio and the market around it.

Layout (each block is a card):
  1. Stat tiles with sparklines: equity, today, this week, unrealized, buying power
  2. Portfolio vs S&P 500 (SPY), both indexed to % change, plus the weekly-governor meter
     and where the money sits (cash vs each position)
  3. Live P&L per open position
  4. Market pulse: today's top gainers from the full-market scan, and a watchlist heatmap
  5. Momentum trades today with execution latency

Account data refreshes on a timer (Streamlit fragment). Market panels are cached for
30-60s so the refresh stays light. Everything shown is real data; with no trades yet the
portfolio panels say so, while the market panels are always populated.
"""
import sqlite3
from datetime import datetime, timedelta

import altair as alt
import pandas as pd
import streamlit as st

import config
import database
import market_hours
import theme
import tiles
from tiles import Tile
from scrub_chart import scrub_chart

# ---- Palette (reference dark-mode palette; categorical slots in fixed order) ----
PORTFOLIO = theme.PORTFOLIO  # series 1 (yellow)
BENCH = theme.BENCH          # series 2 (cyan)
GAIN = theme.GAIN            # money up
LOSS = theme.LOSS            # money down
MID = theme.NEUTRAL          # diverging neutral midpoint
CASH = theme.CASH            # recessive neutral for "unallocated"
TEXT = theme.TEXT
MUTED = theme.MUTED
GRID = theme.BORDER
SURFACE = theme.SURFACE
ET = "America/New_York"

RANGES = {"1D": ("1D", "5Min"), "1W": ("1W", "1H"), "1M": ("1M", "1D"), "3M": ("3M", "1D"), "1Y": ("1A", "1D")}
REFRESH = {"5s": 5, "15s": 15, "60s": 60, "Off": None}
BAR_TIMEFRAME = {"5Min": (5, "Minute"), "1H": (1, "Hour"), "1D": (1, "Day")}


# ============================== data ==============================
@st.cache_resource
def _trading():
    from alpaca.trading.client import TradingClient
    return TradingClient(config.API_KEY, config.SECRET_KEY, paper=config.ALPACA_PAPER, raw_data=True)


@st.cache_resource
def _market_data():
    from alpaca.data.historical import StockHistoricalDataClient
    return StockHistoricalDataClient(config.DATA_API_KEY, config.DATA_SECRET_KEY, raw_data=True)


@st.cache_resource
def _scanner():
    import scanner
    return scanner.MarketScanner(config.API_KEY, config.SECRET_KEY, config.DATA_API_KEY, config.DATA_SECRET_KEY,
                                 log=lambda _m: None)


@st.cache_data(ttl=60, show_spinner=False)
def _history(period, timeframe) -> pd.DataFrame:
    raw = _trading().get("/account/portfolio/history",
                         {"period": period, "timeframe": timeframe, "intraday_reporting": "market_hours"})
    df = pd.DataFrame({"time": pd.to_datetime(raw.get("timestamp") or [], unit="s", utc=True),
                       "equity": raw.get("equity") or []}).dropna()
    df = df[df["equity"] > 0].copy()
    df["time"] = df["time"].dt.tz_convert(ET)
    df.attrs["base"] = float(raw.get("base_value") or (df["equity"].iloc[0] if len(df) else 0))
    return df


@st.cache_data(ttl=60, show_spinner=False)
def _benchmark(range_key: str, start_iso: str) -> pd.DataFrame:
    """SPY closes over the same window as the equity history."""
    from alpaca.data.enums import DataFeed
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
    amount, unit = BAR_TIMEFRAME[RANGES[range_key][1]]
    req = StockBarsRequest(symbol_or_symbols="SPY", timeframe=TimeFrame(amount, TimeFrameUnit[unit]),
                           start=pd.Timestamp(start_iso).tz_convert("UTC").to_pydatetime(),
                           feed=DataFeed.SIP if config.DATA_FEED == "sip" else DataFeed.IEX)
    try:
        bars = (_market_data().get_stock_bars(req) or {}).get("SPY", [])
    except Exception:
        return pd.DataFrame(columns=["time", "close"])
    df = pd.DataFrame({"time": pd.to_datetime([b["t"] for b in bars], utc=True), "close": [b["c"] for b in bars]})
    df["time"] = df["time"].dt.tz_convert(ET)
    if RANGES[range_key][1] != "1D":  # regular session only, matching the equity history
        t = df["time"].dt.time
        df = df[(t >= datetime.strptime("09:30", "%H:%M").time()) & (t < datetime.strptime("16:00", "%H:%M").time())]
    return df


@st.cache_data(ttl=30, show_spinner=False)
def _watchlist_moves(symbols: tuple) -> pd.DataFrame:
    from alpaca.data.enums import DataFeed
    from alpaca.data.requests import StockSnapshotRequest
    try:
        snaps = _market_data().get_stock_snapshot(StockSnapshotRequest(
            symbol_or_symbols=list(symbols),
            feed=DataFeed.SIP if config.DATA_FEED == "sip" else DataFeed.IEX)) or {}
    except Exception:
        return pd.DataFrame()
    rows = []
    for sym, s in snaps.items():
        price = float((s.get("latestTrade") or {}).get("p") or (s.get("dailyBar") or {}).get("c") or 0)
        prev = float((s.get("prevDailyBar") or {}).get("c") or 0)
        if price > 0 and prev > 0:
            rows.append({"Symbol": sym, "Price": price, "Change %": (price / prev - 1) * 100})
    return pd.DataFrame(rows)


@st.cache_data(ttl=60, show_spinner=False)
def _top_gainers(equity: float, limit: int = 12) -> pd.DataFrame:
    try:
        found = _scanner().scan(equity)
    except Exception:
        return pd.DataFrame()
    return pd.DataFrame([{"Symbol": c.symbol, "Gain %": c.gap_pct * 100, "Price": c.price,
                          "Traded $M": c.est_dollar_volume / 1e6} for c in found[:limit]])


@st.cache_data(ttl=60, show_spinner=False)
def _clock() -> dict:
    return _trading().get("/clock")


@st.cache_data(ttl=3600, show_spinner=False)
def _calendar(day: str) -> dict:
    """Trading days around `day` from Alpaca's calendar (cached for an hour; `day` is the cache key)."""
    start, end = market_hours.calendar_window(pd.Timestamp(day, tz=ET))
    return market_hours.parse_calendar(_trading().get("/calendar", {"start": start, "end": end}))


def market_session() -> str:
    """'regular' | 'pre' | 'after' | 'overnight' | 'closed' right now (23/5 trading)."""
    now = pd.Timestamp.now(tz=ET)
    try:
        return market_hours.session(now, _calendar(now.strftime("%Y-%m-%d")))
    except Exception:
        try:
            return "regular" if _clock().get("is_open") else "closed"
        except Exception:
            return "closed"


def _bot_status() -> str:
    """Heartbeat written by the background bot each loop."""
    try:
        with sqlite3.connect(database.DB_NAME, timeout=5) as conn:
            row = conn.execute("SELECT last_beat, started_at FROM bot_status WHERE id=1").fetchone()
    except sqlite3.Error:
        row = None
    if not row:
        return "<span style='color:#e66767'>● Bot not running</span>"
    age = datetime.now().timestamp() - float(row[0])
    if age > 180:
        return f"<span style='color:#e66767'>● Bot stopped</span> (last seen {int(age // 60)} min ago)"
    return f"<span style='color:#0ca30c'>● Bot running</span> since {row[1]}"


def _momentum_rows(where: str, params=()) -> pd.DataFrame:
    try:
        with sqlite3.connect(database.DB_NAME, timeout=10) as conn:
            return pd.read_sql_query(f"SELECT * FROM momentum_positions WHERE {where}", conn, params=params)
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=1800, show_spinner=False)
def _week_start_equity(equity_now: float) -> float:
    df = _history("1M", "1D")
    now = pd.Timestamp.now(tz=ET)
    monday = (now - timedelta(days=now.weekday())).normalize()
    before = df[df["time"] < monday]
    return float(before["equity"].iloc[-1]) if len(before) else equity_now


PERIOD_LABEL = {"1D": "Today", "1W": "Past week", "1M": "Past month", "3M": "Past 3 months", "1Y": "Past year"}
SESSION_SLOTS_5MIN = 79  # 09:30-16:00 in 5-minute steps, so the 1D line fills left to right


def _session_slots(times: pd.Series, range_key: str):
    """5-minute slot index (0 = 09:30) for each 1D point; None for other ranges."""
    if range_key != "1D" or not len(times):
        return None
    minutes = (times.dt.hour * 60 + times.dt.minute - 570) // 5
    return minutes.clip(0, SESSION_SLOTS_5MIN - 1).astype(int).tolist()


def _point_labels(times: pd.Series, range_key: str) -> list:
    if range_key == "1D":
        return times.dt.strftime("%I:%M %p").str.lstrip("0").tolist()
    if range_key == "1W":
        return times.dt.strftime("%b %d, %I:%M %p").tolist()
    return times.dt.strftime("%b %d, %Y").tolist()


@st.cache_data(ttl=30, show_spinner=False)
def _stock_series(symbol: str, range_key: str):
    """(times, closes, baseline) for one stock; 1D baseline is the previous session's close."""
    from alpaca.data.enums import DataFeed
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
    feed = DataFeed.SIP if config.DATA_FEED == "sip" else DataFeed.IEX
    now = pd.Timestamp.now(tz="UTC")

    def bars(tf, days):
        req = StockBarsRequest(symbol_or_symbols=symbol, timeframe=tf, feed=feed,
                               start=(now - pd.Timedelta(days=days)).to_pydatetime())
        rows = (_market_data().get_stock_bars(req) or {}).get(symbol, [])
        df = pd.DataFrame({"time": pd.to_datetime([b["t"] for b in rows], utc=True), "close": [b["c"] for b in rows]})
        df["time"] = df["time"].dt.tz_convert(ET)
        return df

    def session(df):
        t = df["time"].dt.time
        return df[(t >= datetime.strptime("09:30", "%H:%M").time()) & (t < datetime.strptime("16:00", "%H:%M").time())]

    try:
        if range_key == "1D":
            intraday = session(bars(TimeFrame(5, TimeFrameUnit.Minute), 6))
            if intraday.empty:
                return pd.Series(dtype="datetime64[ns, America/New_York]"), [], 0.0
            last_day = intraday["time"].dt.date.max()
            today = intraday[intraday["time"].dt.date == last_day]
            daily = bars(TimeFrame.Day, 10)
            prior = daily[daily["time"].dt.date < last_day]
            baseline = float(prior["close"].iloc[-1]) if len(prior) else float(today["close"].iloc[0])
            return today["time"], today["close"].tolist(), baseline
        if range_key == "1W":
            df = session(bars(TimeFrame(1, TimeFrameUnit.Hour), 7))
        else:
            df = bars(TimeFrame.Day, {"1M": 31, "3M": 92, "1Y": 366}[range_key])
        return df["time"], df["close"].tolist(), float(df["close"].iloc[0]) if len(df) else 0.0
    except Exception:
        return pd.Series(dtype="datetime64[ns, America/New_York]"), [], 0.0


CRYPTO_STABLES = {"USDC/USD", "USDT/USD", "USDG/USD", "PAXG/USD", "DAI/USD"}


@st.cache_resource
def _crypto_data():
    from alpaca.data.historical import CryptoHistoricalDataClient
    return CryptoHistoricalDataClient(config.DATA_API_KEY, config.DATA_SECRET_KEY)


@st.cache_data(ttl=3600, show_spinner=False)
def _crypto_pairs() -> list:
    assets = _trading().get("/assets", {"status": "active", "asset_class": "crypto"}) or []
    pairs = [a["symbol"] for a in assets
             if a.get("tradable") and a["symbol"].endswith("/USD") and a["symbol"] not in CRYPTO_STABLES]
    majors = ["BTC/USD", "ETH/USD", "SOL/USD"]
    return [p for p in majors if p in pairs] + sorted(p for p in pairs if p not in majors)


@st.cache_data(ttl=300, show_spinner=False)
def _crypto_moves(pairs: tuple) -> pd.DataFrame:
    """24h change for every pair from one hourly-bars request (refreshed every 5 minutes)."""
    from alpaca.data.requests import CryptoBarsRequest
    from alpaca.data.timeframe import TimeFrame
    try:
        df = _crypto_data().get_crypto_bars(CryptoBarsRequest(
            symbol_or_symbols=list(pairs), timeframe=TimeFrame.Hour,
            start=(pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=25)).to_pydatetime())).df
    except Exception:
        return pd.DataFrame()
    rows = []
    for pair in pairs:
        try:
            d = df.xs(pair, level="symbol")
        except KeyError:
            continue
        if len(d) >= 2:
            rows.append({"Symbol": pair.replace("/USD", ""), "Price": float(d["close"].iloc[-1]),
                         "Change %": (d["close"].iloc[-1] / d["close"].iloc[0] - 1) * 100})
    return pd.DataFrame(rows)


@st.cache_data(ttl=30, show_spinner=False)
def _crypto_series(pair: str, range_key: str):
    """(times, closes, baseline) for a crypto pair; 1D = rolling 24h, baseline = price 24h ago."""
    from alpaca.data.requests import CryptoBarsRequest
    from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
    tf, hours = {"1D": (TimeFrame(5, TimeFrameUnit.Minute), 24), "1W": (TimeFrame.Hour, 24 * 7),
                 "1M": (TimeFrame(4, TimeFrameUnit.Hour), 24 * 31), "3M": (TimeFrame.Day, 24 * 92),
                 "1Y": (TimeFrame.Day, 24 * 366)}[range_key]
    try:
        df = _crypto_data().get_crypto_bars(CryptoBarsRequest(
            symbol_or_symbols=pair, timeframe=tf,
            start=(pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=hours)).to_pydatetime())).df
        d = df.xs(pair, level="symbol").reset_index()
    except Exception:
        return pd.Series(dtype="datetime64[ns, America/New_York]"), [], 0.0
    times = pd.to_datetime(d["timestamp"], utc=True).dt.tz_convert(ET)
    return times, d["close"].tolist(), float(d["close"].iloc[0]) if len(d) else 0.0


def _crypto_rows(where: str, params=()) -> pd.DataFrame:
    try:
        with sqlite3.connect(database.DB_NAME, timeout=10) as conn:
            return pd.read_sql_query(f"SELECT * FROM crypto_positions WHERE {where}", conn, params=params)
    except Exception:
        return pd.DataFrame()


# ============================== charts ==============================
def _finish(chart, height):
    return chart.properties(height=height).configure_view(strokeWidth=0).configure(
        background="transparent", font="Inter, system-ui, sans-serif").configure_axis(
        labelColor=MUTED, labelFontSize=11, labelFont="JetBrains Mono, monospace", gridColor=GRID,
        gridDash=[2, 4], domain=False, ticks=False, titleColor=MUTED).configure_legend(
        labelColor=MUTED, titleColor=MUTED, labelFont="Inter, system-ui, sans-serif")


def _x_time(df):
    fmt = "%H:%M" if df["time"].dt.date.nunique() <= 1 else "%b %d"
    return alt.X("time:T", title=None, axis=alt.Axis(format=fmt, grid=False, labelOverlap=True, tickCount=6))


def performance_chart(hist: pd.DataFrame, bench: pd.DataFrame):
    """Portfolio and SPY on one % axis (indexed to the window start), never two y-scales."""
    frames = []
    if len(hist):
        frames.append(pd.DataFrame({"time": hist["time"], "Series": "Portfolio",
                                    "Change %": (hist["equity"] / hist["equity"].iloc[0] - 1) * 100,
                                    "Value": hist["equity"]}))
    if len(bench):
        frames.append(pd.DataFrame({"time": bench["time"], "Series": "S&P 500 (SPY)",
                                    "Change %": (bench["close"] / bench["close"].iloc[0] - 1) * 100,
                                    "Value": bench["close"]}))
    data = pd.concat(frames, ignore_index=True)
    color = alt.Color("Series:N", scale=alt.Scale(domain=["Portfolio", "S&P 500 (SPY)"], range=[PORTFOLIO, BENCH]),
                      legend=alt.Legend(orient="top", title=None, labelColor=TEXT, symbolType="stroke",
                                        symbolStrokeWidth=3))
    y = alt.Y("Change %:Q", title=None, axis=alt.Axis(format="+.1f", labelExpr="datum.label + '%'", tickCount=5))
    x = _x_time(data)
    hover = alt.selection_point(fields=["time"], nearest=True, on="pointerover", empty=False, clear="pointerout")

    zero = alt.Chart(pd.DataFrame({"z": [0]})).mark_rule(color=MID, strokeDash=[4, 4]).encode(y="z:Q")
    lines = alt.Chart(data).mark_line(strokeWidth=2, interpolate="monotone").encode(x=x, y=y, color=color)
    # Direct label at each line's end, in text ink.
    ends = data.sort_values("time").groupby("Series").tail(1)
    end_labels = alt.Chart(ends).mark_text(align="left", dx=8, color=TEXT, fontSize=12, fontWeight=600).encode(
        x="time:T", y="Change %:Q", text=alt.Text("Change %:Q", format="+.2f"))
    targets = alt.Chart(data).mark_rule(strokeWidth=14, opacity=0).encode(
        x="time:T",
        tooltip=[alt.Tooltip("time:T", title="Time", format="%b %d %H:%M"), "Series:N",
                 alt.Tooltip("Change %:Q", format="+.2f"), alt.Tooltip("Value:Q", format="$,.2f")],
    ).add_params(hover)
    rule = alt.Chart(data).mark_rule(color=MUTED, strokeWidth=1).encode(x="time:T").transform_filter(hover)
    dots = alt.Chart(data).mark_point(filled=True, size=70, stroke=SURFACE, strokeWidth=2).encode(
        x="time:T", y=y, color=color).transform_filter(hover)
    return _finish(alt.layer(zero, lines, end_labels, targets, rule, dots), 300)


ALLOC_COLORS = theme.CATEGORICAL


def allocation_html(cash: float, positions: list) -> str:
    """Tall segmented bar (cash vs each position) with a legend; 2px gaps between segments."""
    parts = sorted(((p["symbol"], abs(float(p.get("market_value") or 0))) for p in positions), key=lambda r: -r[1])
    # Beyond 7 holdings, fold the tail into "Other" instead of inventing new hues.
    if len(parts) > 7:
        parts = parts[:6] + [("Other", sum(v for _, v in parts[6:]))]
    parts.append(("Cash", max(0.0, cash)))
    total = sum(v for _, v in parts) or 1.0
    segs, chips = [], []
    for i, (name, value) in enumerate(parts):
        color = CASH if name == "Cash" else ALLOC_COLORS[i % len(ALLOC_COLORS)]
        share = value / total * 100
        if share > 0:
            segs.append(f"<div title='{name}: ${value:,.2f} ({share:.1f}%)' "
                        f"style='flex:{share:.4f} 1 0;background:{color};min-width:4px'></div>")
        chips.append(f"<span class='tx-chip'><i style='background:{color}'></i>{name} "
                     f"<b>{share:.0f}%</b> <em>${value:,.0f}</em></span>")
    return (f"<div class='tx-seg'>{''.join(segs)}</div>"
            f"<div class='tx-chips'>{''.join(chips)}</div>")


def pnl_chart(pos_df: pd.DataFrame):
    data = pos_df.assign(direction=pos_df["Unrealized P&L"].map(lambda v: "Gain" if v >= 0 else "Loss"),
                         label=pos_df.apply(lambda r: f"{r['Unrealized P&L']:+,.2f}  ({r['Return %']:+.2f}%)", axis=1))
    order = data.sort_values("Unrealized P&L", ascending=False)["Symbol"].tolist()
    span = max(1.0, data["Unrealized P&L"].abs().max()) * 1.7
    y = alt.Y("Symbol:N", sort=order, title=None)
    bars = alt.Chart(data).mark_bar(cornerRadiusEnd=4, height={"band": 0.6}).encode(
        x=alt.X("Unrealized P&L:Q", title=None, scale=alt.Scale(domain=[-span, span]),
                axis=alt.Axis(format="+$,.0f", tickCount=5)),
        y=y,
        color=alt.Color("direction:N", scale=alt.Scale(domain=["Gain", "Loss"], range=[GAIN, LOSS]), legend=None),
        tooltip=["Symbol", "Strategy", alt.Tooltip("Unrealized P&L:Q", format="+$,.2f"),
                 alt.Tooltip("Return %:Q", format="+.2f"), alt.Tooltip("Market Value:Q", format="$,.2f")])
    style = dict(color=TEXT, fontSize=12)
    gains = alt.Chart(data[data["direction"] == "Gain"]).mark_text(align="left", dx=6, **style).encode(
        x="Unrealized P&L:Q", y=y, text="label:N")
    losses = alt.Chart(data[data["direction"] == "Loss"]).mark_text(align="right", dx=-6, **style).encode(
        x="Unrealized P&L:Q", y=y, text="label:N")
    zero = alt.Chart(pd.DataFrame({"z": [0]})).mark_rule(color=MUTED).encode(x="z:Q")
    return _finish(alt.layer(zero, bars, gains, losses), max(140, 36 * len(data)))


def gainers_chart(df: pd.DataFrame):
    order = df["Symbol"].tolist()
    y = alt.Y("Symbol:N", sort=order, title=None)
    bars = alt.Chart(df).mark_bar(cornerRadiusEnd=4, height={"band": 0.62}, color=GAIN).encode(
        x=alt.X("Gain %:Q", title=None, axis=alt.Axis(labelExpr="'+' + datum.label + '%'", tickCount=4),
                scale=alt.Scale(domain=[0, df["Gain %"].max() * 1.3])),
        y=y,
        tooltip=["Symbol", alt.Tooltip("Gain %:Q", format="+.2f"), alt.Tooltip("Price:Q", format="$,.2f"),
                 alt.Tooltip("Traded $M:Q", format=",.1f", title="Est. traded ($M)")])
    labels = alt.Chart(df).mark_text(align="left", dx=6, color=TEXT, fontSize=12).encode(
        x="Gain %:Q", y=y, text=alt.Text("Gain %:Q", format="+.1f"))
    return _finish(alt.layer(bars, labels), max(160, 26 * len(df)))


def heatmap_chart(df: pd.DataFrame, columns: int = 8):
    data = df.sort_values("Change %", ascending=False).reset_index(drop=True)
    data["col"] = data.index % columns
    data["row"] = data.index // columns
    data["label"] = data.apply(lambda r: f"{r['Symbol']}\n{r['Change %']:+.1f}%", axis=1)
    lim = max(1.0, data["Change %"].abs().quantile(0.9))
    base = alt.Chart(data).encode(x=alt.X("col:O", axis=None), y=alt.Y("row:O", axis=None))
    cells = base.mark_rect(cornerRadius=6, stroke=SURFACE, strokeWidth=3).encode(
        color=alt.Color("Change %:Q", scale=alt.Scale(domain=[-lim, 0, lim], range=[LOSS, MID, GAIN], clamp=True),
                        legend=alt.Legend(orient="bottom", title="Day change %", titleColor=MUTED, labelColor=MUTED,
                                          gradientLength=220, format="+.1f")),
        tooltip=["Symbol", alt.Tooltip("Change %:Q", format="+.2f"), alt.Tooltip("Price:Q", format="$,.2f")])
    text = base.mark_text(color=TEXT, fontSize=11, fontWeight=600, lineBreak="\n").encode(text="label:N")
    rows = int(data["row"].max()) + 1 if len(data) else 1
    return _finish(alt.layer(cells, text), 52 * rows)


# ============================== layout ==============================
CARD_TIPS = {  # title prefix -> info-icon text
    "Performance vs S&P 500": (
        "Your account (yellow) against the S&P 500 (blue): the 500 biggest US companies bundled together, "
        "the \"average market\". Both start at 0% on the left.\n"
        "**How to read it:** yellow above blue = you're beating the market over this period."),
    "Weekly risk governor": (
        "A weekly safety brake on new buys.\n"
        "**Profit lock:** once the week is up this much, the bot stops buying to protect the gain.\n"
        "**Drawdown brake:** once the week is down this much, it stops buying to limit the damage.\n"
        "Stocks you already own keep their own safety exits. Resets every Monday."),
    "Where the money is": (
        "How your money is split. Each colour is one stock you own; the grey end is cash not invested "
        "yet."),
    "Open positions": (
        "One bar per stock you own: how much you're up (green) or down (red) in dollars at today's price. "
        "Open the table below for shares, buy price and % return."),
    "Top gainers": (
        "Today's biggest risers out of ~6,000 US stocks, after leaving out very cheap or barely traded "
        "ones. This is the pool the Momentum strategy hunts in."),
    "Swing watchlist": (
        "Today's % move for each stock the Swing strategy watches. Green up, red down; darker = bigger "
        "move."),
    "Crypto · 24h": (
        "How much each cryptocurrency the crypto bot watches moved in the last 24 hours. Crypto trades "
        "around the clock, weekends included."),
    "Crypto bot": (
        "The crypto bot's recent trades. Its safety sell orders (stop-losses) wait on the broker's "
        "servers, so they work even if this computer is off."),
    "Momentum trades today": (
        "Today's fast morning trades by the Momentum strategy, and how quickly they happened.\n"
        "**Quote age:** how old the price was when the bot decided. **Order ack:** how long the broker "
        "took to accept the order. **Slippage:** price actually paid vs the price the bot saw; small is "
        "good."),
    "Account vs S&P 500": (
        "Your whole paper account against simply buying the S&P 500 (SPY) on the same day, both starting "
        "at 0%. Above the market line = the bot is adding value."),
    "Scorecard by strategy": (
        "Finished trades grouped by the strategy that made them: which ones make money and which don't.\n"
        "**Edge vs SPY:** the strategy's average return minus what the market did over the same days. "
        "Positive = it beat just owning the market.\n"
        "Click a column header to sort."),
    "Steady Uptrend": (
        "Stocks the Steady Uptrend strategy holds: calm, steadily rising stocks kept for about a month. "
        "Shows what was paid, what they're worth now, the safety sell price (stop) and the planned sell "
        "date."),
    "Session simulator": (
        "A what-if replay with no real orders. After each close, the day's minute-by-minute prices run "
        "through the Momentum rules in four time slots, each with its own pretend $1,000. It shows which "
        "part of the day the rules work best in."),
    "Last ": (
        "What the four simulated time slots made together each day. Hover a bar for the split; the table "
        "below totals each slot."),
}


def _card_title(title: str, note: str = "", tip: str | None = None):
    import tips as _tips
    if tip is None:
        tip = next((t for k, t in CARD_TIPS.items() if title.startswith(k)), "")
    st.markdown(f"<div class='tx-card-title' style='display:flex;align-items:center'>{title}"
                f"{_tips.tip(tip, 'l') if tip else ''}</div>"
                + (f"<div class='tx-card-note'>{note}</div>" if note else ""), unsafe_allow_html=True)


def _meter(label: str, used: float, limit: float, color: str, figure: str):
    pct = max(0.0, min(1.0, used / limit)) * 100 if limit else 0
    st.markdown(f"""
        <div class='tx-meter'>
          <div class='tx-meter-head'><span>{label}</span><span class='tx-meter-fig'>{figure}</span></div>
          <div class='tx-meter-track'><div class='tx-meter-fill' style='width:{pct:.1f}%;background:{color}'></div></div>
        </div>""", unsafe_allow_html=True)


def render(watchlist, lead: list | None = None):
    """Overview board; `lead` tiles (e.g. the signals strip) go first."""
    if config.BROKER != "alpaca":
        st.info("The overview uses Alpaca account and market data; it isn't available for Robinhood.")
        return

    refresh_key = st.session_state.get("pv_refresh") or "5s"
    run_every = REFRESH[refresh_key]
    try:
        market_open = bool(_clock().get("is_open"))
    except Exception:
        market_open = True
    if not market_open and run_every:
        run_every = max(run_every, 60)  # nothing moves while closed; save API calls

    @st.fragment(run_every=run_every)
    def live():
        range_key = st.session_state.get("pv_range") or "1D"
        client = _trading()
        try:
            account = client.get("/account")
            clock = _clock()
            positions = client.get("/positions") or []
            hist = _history(*RANGES[range_key])
        except Exception as exc:
            st.error(f"Could not reach Alpaca: {exc}")
            return

        equity = float(account["equity"])
        last_close = float(account.get("last_equity") or equity)
        cash = float(account["cash"])
        today_pl = equity - last_close
        week_start = _week_start_equity(equity)
        week_pl = equity - week_start
        capital_ref = equity if config.COMPOUND_WITH_EQUITY else config.BASE_CAPITAL
        target = capital_ref * config.TARGET_WEEKLY_RETURN_PCT * config.WEEKLY_PROFIT_LOCK_MULTIPLIER
        max_dd = capital_ref * config.MAX_WEEKLY_DRAWDOWN_PCT
        unrealized = sum(float(p.get("unrealized_pl") or 0) for p in positions)
        is_open = bool(clock.get("is_open"))
        if range_key == "1D" and is_open:
            hist = pd.concat([hist, pd.DataFrame({"time": [pd.Timestamp.now(tz=ET)], "equity": [equity]})],
                             ignore_index=True)

        # Every card below is a tile: the user can reorder, resize and minimize it (tiles.py).
        def hero():
            status = market_hours.label(market_session())
            base = hist.attrs.get("base") if range_key == "1D" else None
            base = base or (float(hist["equity"].iloc[0]) if len(hist) else equity)
            scrub_chart(hist["equity"].tolist(), _point_labels(hist["time"], range_key), base,
                        label=f"Portfolio value · {status}", period_label=PERIOD_LABEL[range_key],
                        slots=SESSION_SLOTS_5MIN if range_key == "1D" else None,
                        xs=_session_slots(hist["time"], range_key), live=is_open,
                        empty="No account history for this range yet.")
            rc, fc = st.columns([6, 4])
            rc.segmented_control("Range", list(RANGES), default="1D", key="pv_range", label_visibility="collapsed")
            fc.segmented_control("Auto-refresh", list(REFRESH), default="5s", key="pv_refresh",
                                 label_visibility="collapsed", help="How often account figures refresh")
            st.markdown(f"<div class='tx-status'>{_bot_status()} · updated {datetime.now().strftime('%H:%M:%S')}"
                        + (f" · refreshing every {run_every}s" if run_every else " · auto-refresh off")
                        + (" (slowed while market is closed)" if run_every and run_every != REFRESH[refresh_key]
                           else "") + "</div>", unsafe_allow_html=True)

        def stats():
            t = st.columns(4)
            t[0].metric("Today", f"{today_pl:+,.2f}", f"{(today_pl / last_close * 100) if last_close else 0:+.2f}%",
                        border=True, help="How much the account gained or lost since yesterday's close.")
            t[1].metric("This week", f"{week_pl:+,.2f}", f"{(week_pl / week_start * 100) if week_start else 0:+.2f}%",
                        border=True, help="Gain or loss since Monday. If the week hits its safety limits, the bot "
                        "stops buying until next week (see Weekly risk governor).")
            t[2].metric("Unrealized", f"{unrealized:+,.2f}", f"{len(positions)} open", delta_color="off",
                        border=True, help="Gain or loss on stocks you still own, if you sold them at today's price. "
                        "It isn't locked in until you sell.")
            t[3].metric("Buying power", f"${float(account.get('buying_power') or cash):,.2f}",
                        f"cash ${cash:,.0f}", delta_color="off", border=True,
                        help="Cash available to buy more stocks right now.")

        def performance():
            with st.container(border=True):
                start = hist["time"].iloc[0] if len(hist) else pd.Timestamp.now(tz=ET) - timedelta(days=1)
                bench = _benchmark(range_key, start.isoformat())
                p_chg = (hist["equity"].iloc[-1] / hist["equity"].iloc[0] - 1) * 100 if len(hist) else 0
                b_chg = (bench["close"].iloc[-1] / bench["close"].iloc[0] - 1) * 100 if len(bench) else 0
                _card_title(f"Performance vs S&P 500 · {range_key}",
                            f"Portfolio {p_chg:+.2f}% · SPY {b_chg:+.2f}% · both indexed to 0% at the start")
                if len(hist) or len(bench):
                    st.altair_chart(performance_chart(hist, bench), width="stretch")
                with st.expander("Data table"):
                    st.dataframe(hist.assign(time=hist["time"].dt.strftime("%Y-%m-%d %H:%M")).iloc[::-1],
                                 hide_index=True, width="stretch")

        def governor():
            with st.container(border=True):
                _card_title("Weekly risk governor", "New entries pause at either limit")
                _meter("Profit lock", max(0.0, week_pl), target, GAIN, f"{max(0.0, week_pl):+,.2f} / +{target:,.0f}")
                _meter("Drawdown brake", max(0.0, -week_pl), max_dd, LOSS,
                       f"{min(0.0, week_pl):+,.2f} / -{max_dd:,.0f}")

        def allocation():
            with st.container(border=True):
                invested = sum(abs(float(p.get("market_value") or 0)) for p in positions)
                _card_title("Where the money is", f"{invested / equity * 100 if equity else 0:.0f}% invested · "
                                                  f"{len(positions)} positions")
                st.markdown(allocation_html(cash, positions), unsafe_allow_html=True)

        def open_positions():
            with st.container(border=True):
                momentum_syms = set(_momentum_rows("status IN ('pending','open')").get("symbol", pd.Series()).tolist())
                import uptrend
                uptrend_syms = uptrend.owned_symbols()
                import probes
                recent = (pd.Timestamp.now(tz=ET) - pd.Timedelta(days=30)).date().isoformat()
                probe_syms = {r["symbol"] for r in probes.rows("entry_date >= ?", (recent,))}  # probes held now
                import reversal
                reversal_syms = reversal.owned_symbols()
                _card_title("Open positions · live P&L", "Green = gain, red = loss; values are signed")
                if not positions:
                    st.markdown("<div class='tx-empty'>No open positions yet. Bars appear here as soon as the bot "
                                "buys.</div>", unsafe_allow_html=True)
                    return
                pos_df = pd.DataFrame([{
                    "Symbol": p["symbol"],
                    "Strategy": ("Crypto" if p.get("asset_class") == "crypto"
                                 else ("Probe · " + ("Momentum" if p["symbol"] in momentum_syms else "Swing"))
                                 if p["symbol"] in probe_syms
                                 else "Reversal (Q1)" if p["symbol"] in reversal_syms
                                 else "Momentum" if p["symbol"] in momentum_syms
                                 else "Steady Uptrend" if p["symbol"] in uptrend_syms else "Swing"),
                    "Shares": float(p["qty"]), "Avg Entry": float(p["avg_entry_price"]),
                    "Price": float(p.get("current_price") or 0), "Market Value": float(p.get("market_value") or 0),
                    "Unrealized P&L": float(p.get("unrealized_pl") or 0),
                    "Return %": float(p.get("unrealized_plpc") or 0) * 100,
                    "Today %": float(p.get("change_today") or 0) * 100,
                } for p in positions])
                st.altair_chart(pnl_chart(pos_df), width="stretch")
                with st.expander("Positions table"):
                    st.dataframe(pos_df.style.format({
                        "Shares": "{:g}", "Avg Entry": "${:,.2f}", "Price": "${:,.2f}", "Market Value": "${:,.2f}",
                        "Unrealized P&L": "{:+,.2f}", "Return %": "{:+.2f}%", "Today %": "{:+.2f}%"}),
                        hide_index=True, width="stretch")

        crypto_pairs = _crypto_pairs() if config.CRYPTO_ENABLED else []

        def price_chart():
            with st.container(border=True):
                gainers_df = _top_gainers(equity)
                held = [p["symbol"].replace("USD", "/USD") if p.get("asset_class") == "crypto" else p["symbol"]
                        for p in positions]
                options = list(dict.fromkeys(held + gainers_df.get("Symbol", pd.Series(dtype=str)).tolist()
                                             + ["SPY"] + crypto_pairs[:3] + list(watchlist) + crypto_pairs[3:]))
                sc, _ = st.columns([3, 7])
                symbol = sc.selectbox("Symbol", options, key="pv_symbol", label_visibility="collapsed",
                                      help="Positions, today's top gainers, SPY, major crypto, the watchlist, "
                                           "then all crypto pairs")
                if "/" in symbol:  # crypto trades 24/7: rolling windows, always live
                    times, closes, s_base = _crypto_series(symbol, range_key)
                    if len(closes):
                        labels = (times.dt.strftime("%a %I:%M %p").tolist() if range_key in ("1D", "1W")
                                  else _point_labels(times, range_key))
                    else:
                        labels = []
                    scrub_chart(closes, labels, s_base, label=f"{symbol} · crypto, 24/7",
                                period_label="Past 24 hours" if range_key == "1D" else PERIOD_LABEL[range_key],
                                live=True, value_size=30, height=220, bg=theme.SURFACE,
                                empty=f"No {range_key} price data for {symbol}.")
                else:
                    times, closes, s_base = _stock_series(symbol, range_key)
                    scrub_chart(closes, _point_labels(times, range_key) if len(closes) else [], s_base,
                                label=symbol, period_label=PERIOD_LABEL[range_key],
                                slots=SESSION_SLOTS_5MIN if range_key == "1D" else None,
                                xs=_session_slots(times, range_key), live=is_open, value_size=30, height=220,
                                bg=theme.SURFACE, empty=f"No {range_key} price data for {symbol}.")

        def gainers_card():
            with st.container(border=True):
                gainers = _top_gainers(equity)
                _card_title("Top gainers · full-market scan",
                            "Common stocks passing the momentum filters (price, gap, liquidity)")
                if gainers.empty:
                    st.markdown("<div class='tx-empty'>No stocks pass the filters right now.</div>",
                                unsafe_allow_html=True)
                else:
                    st.altair_chart(gainers_chart(gainers), width="stretch")

        def watch_heat():
            with st.container(border=True):
                moves = _watchlist_moves(tuple(watchlist))
                if moves.empty:
                    _card_title("Swing watchlist · day change")
                    st.markdown("<div class='tx-empty'>Watchlist quotes unavailable.</div>", unsafe_allow_html=True)
                else:
                    up = int((moves["Change %"] > 0).sum())
                    _card_title("Swing watchlist · day change", f"{up} up · {len(moves) - up} down")
                    st.altair_chart(heatmap_chart(moves), width="stretch")

        def crypto_heat():
            with st.container(border=True):
                cmoves = _crypto_moves(tuple(crypto_pairs))
                if cmoves.empty:
                    _card_title("Crypto · 24h change")
                    st.markdown("<div class='tx-empty'>Crypto prices unavailable.</div>", unsafe_allow_html=True)
                else:
                    up = int((cmoves["Change %"] > 0).sum())
                    _card_title("Crypto · 24h change", f"{up} up · {len(cmoves) - up} down · trades 24/7")
                    st.altair_chart(heatmap_chart(cmoves, columns=6), width="stretch")

        def crypto_trades():
            with st.container(border=True):
                since = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=2)).timestamp()
                rows = _crypto_rows("status='open' OR opened_at>=? ORDER BY opened_at DESC", (since,))
                realized = float(rows.loc[rows["status"] == "closed", "realized_pl"].sum()) if not rows.empty else 0.0
                _card_title("Crypto bot · trades (48h)", f"Realized {realized:+,.2f} · stops live on Alpaca's servers")
                if rows.empty:
                    st.markdown("<div class='tx-empty'>No crypto trades yet. The bot buys pairs that are up on the "
                                "day and breaking their 4h high on rising volume.</div>", unsafe_allow_html=True)
                    return
                view = rows.assign(opened=pd.to_datetime(rows["opened_at"], unit="s", utc=True)
                                   .dt.tz_convert(ET).dt.strftime("%a %H:%M"))
                st.dataframe(view[["pair", "status", "opened", "entry_price", "stop_price", "peak_price",
                                   "exit_price", "exit_reason", "realized_pl", "ack_ms"]].rename(columns={
                    "entry_price": "entry", "stop_price": "stop", "peak_price": "peak", "exit_price": "exit",
                    "exit_reason": "reason", "realized_pl": "P&L", "ack_ms": "ack ms"}),
                    hide_index=True, width="stretch")

        def momentum_trades():
            today = pd.Timestamp.now(tz=ET).date().isoformat()
            mom = _momentum_rows("trade_date=? ORDER BY submitted_at", (today,))
            with st.container(border=True):
                _card_title("Momentum trades today", "Execution latency per order")
                if mom.empty:
                    st.markdown("<div class='tx-empty'>No momentum trades yet today. Entries run 09:32-11:00 ET."
                                "</div>", unsafe_allow_html=True)
                    return
                mom["slippage %"] = (mom["fill_price"] / mom["decision_price"] - 1) * 100
                st.dataframe(mom[["symbol", "status", "qty", "decision_price", "limit_price", "fill_price",
                                  "slippage %", "quote_age_ms", "ack_ms", "breakeven_set"]].rename(columns={
                    "decision_price": "decided at", "limit_price": "limit", "fill_price": "filled at",
                    "quote_age_ms": "quote age ms", "ack_ms": "order ack ms", "breakeven_set": "stop at breakeven"}),
                    hide_index=True, width="stretch")

        crypto = bool(config.CRYPTO_ENABLED)
        tiles.board("overview", list(lead or []) + [
            Tile("hero", "Portfolio value", hero, frame=True),
            Tile("stats", "Today · week · unrealized · buying power", stats),
            Tile("performance", "Performance vs S&P 500", performance, "L"),
            Tile("governor", "Weekly risk governor", governor, "S"),
            Tile("allocation", "Where the money is", allocation, "S"),
            Tile("positions", "Open positions · live P&L", open_positions, "L"),
            Tile("chart", "Price chart", price_chart),
            Tile("gainers", "Top gainers", gainers_card, "M"),
            Tile("watch_heat", "Swing watchlist · day change", watch_heat, "M"),
            Tile("crypto_heat", "Crypto · 24h change", crypto_heat, "M", show=crypto),
            Tile("crypto_trades", "Crypto bot · trades", crypto_trades, "M", show=crypto),
            Tile("momentum", "Momentum trades today", momentum_trades),
        ])

    live()
