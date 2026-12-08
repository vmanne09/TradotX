"""What-if planner on the Ticker Lookup tab: try sell and buy scenarios for the looked-up ticker in dollars, next
to how often its own past price action reached each level (math in whatif.py)."""
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

import config
import lookup_engine
import market_hours
import tips
import whatif
from portfolio_view import GAIN, LOSS, MUTED, TEXT

HISTORY_DAYS = 3 * 365
CARD = "background:#0e0e0c;border:1px solid #2b2814;border-radius:12px;padding:10px 12px;height:100%"
LABEL = "font-size:.7rem;letter-spacing:.06em;text-transform:uppercase;color:#a6a18c;font-weight:600"


@st.cache_data(ttl=3600, show_spinner=False)
def _history(_client, symbol: str, day: str) -> pd.DataFrame | None:
    """~3 years of split-adjusted daily bars, cached per symbol per day (`day` is only the cache key)."""
    try:
        return lookup_engine.daily_history(_client, [symbol], datetime.now(timezone.utc), HISTORY_DAYS).get(symbol)
    except Exception:
        return None


def _px(x: float) -> str:
    return f"${x:,.4f}" if abs(x) < 1 else f"${x:,.2f}"


def _usd(x: float) -> str:
    return f"{'+' if x >= 0 else '-'}${abs(x):,.2f}"


def _col(x: float) -> str:
    return GAIN if x > 0 else LOSS if x < 0 else TEXT


def _tile(label: str, value: str, note: str = "", color: str = TEXT, tip_text: str = "", align: str = "c") -> str:
    t = tips.tip(tip_text, align) if tip_text else ""
    return (f'<div style="{CARD}"><div style="{LABEL};display:flex;align-items:center">{label}{t}</div>'
            f'<div style="font-family:JetBrains Mono,monospace;font-size:1.1rem;font-weight:600;color:{color};'
            f'font-variant-numeric:tabular-nums;margin-top:3px">{value}</div>'
            f'<div style="font-size:.76rem;color:#a6a18c;margin-top:1px">{note}</div></div>')


def _tiles(items):
    for col, it in zip(st.columns(len(items)), items):
        col.markdown(_tile(*it), unsafe_allow_html=True)


def _defaults(a: dict) -> tuple[float, float]:
    """Starting target and stop: the bot's levels when they sit on the right side of today's price, else one
    ATR above and below."""
    price, atr = a["close"], a["atr"] or a["close"] * 0.05
    target = a["target"] if a["target"] > price else price + atr
    stop = a["stop"] if 0 < a["stop"] < price else max(price - atr, price * 0.5)
    return round(target, 4), round(stop, 4)


def _price_input(col, label: str, key: str, value: float, help_text: str, ref: float):
    """Price box; stocks under $10 get 4 decimals so penny-stock levels aren't rounded away."""
    cheap = ref < 10
    return col.number_input(label, min_value=0.0001, value=float(value), step=0.005 if ref < 1 else 0.01,
                            format="%.4f" if cheap else "%.2f", key=key, help=help_text)


def _race_line(bars, entry_ref: float, target: float, stop: float, horizon: int, shares: float, cost: float,
               hname: str):
    """Target-vs-stop race from `entry_ref` with the average $ outcome, as a stacked bar and a sentence."""
    if not (stop < entry_ref < target):
        st.caption("Set the target above and the stop below the price to see which tends to come first.")
        return
    r = whatif.race(bars, target / entry_ref, stop / entry_ref, horizon)
    if not r:
        return
    seg = [("Target first", r["target"], GAIN), ("Stop first", r["stop"], LOSS), ("Neither", r["neither"], MUTED)]
    bar = "".join(f'<div title="{n} {p * 100:.0f}%" style="flex:{max(p, 0.0001)};background:{c};height:10px"></div>'
                  for n, p, c in seg)
    legend = " · ".join(f'<span style="color:{c}">■</span> {n} <b style="color:{TEXT}">{p * 100:.0f}%</b>'
                        for n, p, c in seg)
    avg_usd = shares * (r["avg_exit"] * entry_ref - cost)
    days = []
    if r["days_target"]:
        days.append(f"target took {r['days_target']:.0f} sessions on average")
    if r["days_stop"]:
        days.append(f"stop {r['days_stop']:.0f}")
    st.markdown(
        f'<div style="display:flex;align-items:center;font-size:.85rem;color:{TEXT};font-weight:600;margin:10px 0 4px">'
        f'Target or stop first, within {hname}?{tips.tip(RACE_TIP, "l")}</div>'
        f'<div style="display:flex;gap:2px;border-radius:5px;overflow:hidden">{bar}</div>'
        f'<div style="font-size:.8rem;color:#a6a18c;margin-top:5px">{legend}</div>'
        f'<div style="font-size:.8rem;color:#a6a18c;margin-top:3px">Average result over {r["starts"]:,} past starts '
        f'with this plan: <b style="color:{_col(avg_usd)}">{_usd(avg_usd)}</b>'
        f'{" · " + ", ".join(days) if days else ""}. "Neither" sells at the last close of the window.</div>',
        unsafe_allow_html=True)


def _ladder(bars, price: float, shares: float, cost: float, horizon: int, levels: dict, key: str):
    df = whatif.ladder(bars, price, shares, cost, horizon, levels)
    sign = tips.sign_color(GAIN, LOSS)
    fmt = "${:,.4f}" if price < 1 else "${:,.2f}"
    st.dataframe(tips.sortable(df, {"Price": fmt, "Move %": "{:+.1f}", "P&L $": "{:+,.2f}", "P&L %": "{:+.1f}",
                                    "Reached %": "{:.0f}"},
                               colors={"P&L $": sign, "P&L %": sign, "Move %": sign}),
                 hide_index=True, width="stretch", key=key)


def _own(bars, symbol: str, a: dict, horizon: int, hname: str):
    price = a["close"]
    target0, stop0 = _defaults(a)
    c = st.columns(4)
    shares = c[0].number_input("Shares you own", min_value=0.0, value=100.0, step=1.0, key=f"wi_sh_{symbol}",
                               help="How many shares you hold.")
    cost = _price_input(c[1], "Your average cost", f"wi_cost_{symbol}", price, "What you paid per share.", price)
    target = _price_input(c[2], "Sell target", f"wi_tgt_{symbol}", target0,
                          "Price you'd take profit at. Starts at the bot's target.", price)
    stop = _price_input(c[3], "Stop (cut loss)", f"wi_stp_{symbol}", stop0,
                        "Price you'd sell at to limit the loss. Starts at the bot's stop.", price)
    now_usd, now_pct = whatif.pnl(shares, cost, price)
    t_usd, t_pct = whatif.pnl(shares, cost, target)
    s_usd, s_pct = whatif.pnl(shares, cost, stop)
    _tiles([
        ("Position now", _usd(now_usd), f"{now_pct * 100:+.1f}% · worth ${shares * price:,.2f}", _col(now_usd),
         NOW_TIP, "l"),
        ("Break-even", _px(cost), f"price needs {(cost / price - 1) * 100:+.1f}% from {_px(price)}", TEXT),
        ("If target hits", _usd(t_usd), f"{t_pct * 100:+.1f}% at {_px(target)}", _col(t_usd)),
        ("If stop hits", _usd(s_usd), f"{s_pct * 100:+.1f}% at {_px(stop)}", _col(s_usd), STOP_TIP, "r"),
    ])
    _race_line(bars, price, target, stop, horizon, shares, cost, hname)

    rng = whatif.close_range(bars, horizon)
    levels = {"Sell target": target, "Now": price, "Stop": stop, "Break-even": cost}
    if rng:
        levels |= {f"Good {hname} (top 10%)": price * rng["high"], f"Bad {hname} (bottom 10%)": price * rng["low"]}
    for p in (0.10, 0.20):
        levels |= {f"+{p * 100:.0f}%": price * (1 + p), f"−{p * 100:.0f}%": price * (1 - p)}
    st.markdown(f'<div style="display:flex;align-items:center;font-size:.85rem;color:{TEXT};font-weight:600;'
                f'margin:12px 0 2px">Price ladder{tips.tip(LADDER_TIP.format(h=hname), "l")}</div>',
                unsafe_allow_html=True)
    _ladder(bars, price, shares, cost, horizon, levels, f"wi_lad_own_{symbol}")

    left, right = st.columns(2, gap="medium")
    with left, st.container(border=True):
        st.markdown(f'<div style="display:flex;align-items:center;font-size:.85rem;color:{TEXT};font-weight:600">'
                    f'Sell part now{tips.tip(TRIM_TIP, "l")}</div>', unsafe_allow_html=True)
        part = st.slider("Share of your position to sell now", 0, 100, 50, 5, format="%d%%",
                         key=f"wi_trim_{symbol}")
        sell = round(shares * part / 100)
        locked, _ = whatif.pnl(sell, cost, price)
        left_sh = shares - sell
        st.markdown(
            f'<div style="font-size:.82rem;color:#a6a18c;line-height:1.7">Locks in <b style="color:{_col(locked)}">'
            f'{_usd(locked)}</b> selling {sell:,.0f} shares now, keeps {left_sh:,.0f}.<br>Then at target: <b style="color:{GAIN}">'
            f'{_usd(locked + whatif.pnl(left_sh, cost, target)[0])}</b> total · at stop: <b style="color:'
            f'{_col(locked + whatif.pnl(left_sh, cost, stop)[0])}">{_usd(locked + whatif.pnl(left_sh, cost, stop)[0])}'
            f'</b> total</div>', unsafe_allow_html=True)
    with right, st.container(border=True):
        st.markdown(f'<div style="display:flex;align-items:center;font-size:.85rem;color:{TEXT};font-weight:600">'
                    f'Buy more{tips.tip(ADD_TIP, "r")}</div>', unsafe_allow_html=True)
        b1, b2 = st.columns(2)
        more = b1.slider("Add, as % of your shares", 0, 200, 50, 10, format="%d%%", key=f"wi_add_{symbol}")
        add = round(shares * more / 100)
        add_px = _price_input(b2, "At price", f"wi_addpx_{symbol}", round(price * 0.95, 4),
                              "A limit price for the extra shares.", price)
        total, avg = whatif.average_in(shares, cost, add, add_px)
        fill = whatif.touch_odds(bars, add_px / price, horizon) if add_px < price else 1.0
        st.markdown(
            f'<div style="font-size:.82rem;color:#a6a18c;line-height:1.7">New average cost <b style="color:{TEXT}">'
            f'{_px(avg)}</b> on {total:,.0f} shares ({add:,.0f} more cost ${add * add_px:,.2f}).<br>Price reached {_px(add_px)} within '
            f'{hname} on <b style="color:{TEXT}">{(fill or 0) * 100:.0f}%</b> of past days · then at target '
            f'<b style="color:{_col(whatif.pnl(total, avg, target)[0])}">{_usd(whatif.pnl(total, avg, target)[0])}</b>'
            f' · at stop <b style="color:{_col(whatif.pnl(total, avg, stop)[0])}">{_usd(whatif.pnl(total, avg, stop)[0])}'
            f'</b></div>', unsafe_allow_html=True)


def _buy(bars, symbol: str, a: dict, horizon: int, hname: str):
    price = a["close"]
    target0, stop0 = _defaults(a)
    c = st.columns(4)
    buy_px = _price_input(c[0], "Buy price", f"wi_bpx_{symbol}", price,
                          "Your limit price. Below today's price = waiting for a dip.", price)
    budget = config.BASE_CAPITAL * 0.25
    shares = c[1].number_input("Shares", min_value=0.0, value=float(max(1, int(budget / max(price, 0.0001)))),
                               step=1.0, key=f"wi_bsh_{symbol}", help=f"Starts at about ${budget:,.0f} worth.")
    target = _price_input(c[2], "Sell target", f"wi_btgt_{symbol}", target0, "Where you'd take profit.", price)
    stop = _price_input(c[3], "Stop (cut loss)", f"wi_bstp_{symbol}", stop0, "Where you'd sell to limit the loss.", price)
    risk, _ = whatif.pnl(shares, buy_px, stop)
    reward, _ = whatif.pnl(shares, buy_px, target)
    rr = reward / -risk if risk < 0 else 0.0
    fill = whatif.touch_odds(bars, buy_px / price, horizon) if buy_px < price else None
    _tiles([
        ("Cost", f"${shares * buy_px:,.2f}", f"{shares:,.0f} shares at {_px(buy_px)}", TEXT),
        ("Chance to fill", "Now" if fill is None else f"{fill * 100:.0f}%",
         "at or above today's price" if fill is None else f"dipped to {_px(buy_px)} within {hname}", TEXT,
         FILL_TIP, "c"),
        ("Reward : risk", f"{rr:.1f} : 1", f"{_usd(reward)} at target · {_usd(risk)} at stop", TEXT, RR_TIP, "c"),
        ("Wins needed", f"{100 / (1 + rr):.0f}%" if rr else "—", "to break even at this reward : risk", TEXT,
         WINS_TIP, "r"),
    ])
    _race_line(bars, buy_px, target, stop, horizon, shares, buy_px, hname)
    rng = whatif.close_range(bars, horizon)
    levels = {"Sell target": target, "Buy price": buy_px, "Stop": stop}
    if abs(buy_px - price) > 1e-9:
        levels["Now"] = price
    if rng:
        levels |= {f"Good {hname} (top 10%)": price * rng["high"], f"Bad {hname} (bottom 10%)": price * rng["low"]}
    st.markdown(f'<div style="display:flex;align-items:center;font-size:.85rem;color:{TEXT};font-weight:600;'
                f'margin:12px 0 2px">Price ladder{tips.tip(LADDER_TIP.format(h=hname), "l")}</div>',
                unsafe_allow_html=True)
    _ladder(bars, price, shares, buy_px, horizon, levels, f"wi_lad_buy_{symbol}")


def render(data_client, symbol: str, a: dict, ext: dict | None = None):
    with st.container(border=True):
        st.markdown(f'<div class="tx-card-title" style="display:flex;align-items:center">What-if planner · {symbol}'
                    f'{tips.tip(PLANNER_TIP, "l")}</div><div class="tx-card-note">Try a sell or buy plan in dollars, '
                    'next to how often this stock\'s own past moves reached each price</div>', unsafe_allow_html=True)
        m1, m2 = st.columns([3, 2])
        mode = m1.segmented_control("Mode", ["I own it", "Thinking of buying"], default="I own it",
                                    key="wi_mode", label_visibility="collapsed") or "I own it"
        hname = m2.segmented_control("Horizon", list(whatif.HORIZONS), default="1 week", key="wi_h",
                                     label_visibility="collapsed") or "1 week"
        horizon = whatif.HORIZONS[hname]
        if ext:  # outside the regular session: plan from the latest extended-hours price by default
            latest = f"{market_hours.label(ext['session'])} {_px(ext['price'])}"
            closing = f"{ext['close_day']:%a} close {_px(ext['close'])}"
            basis = st.segmented_control("Price to plan from", [latest, closing],
                                         default=latest, key=f"wi_basis_{symbol}",
                                         help="Trading continues outside 9:30 AM-4:00 PM ET. Plan from the latest "
                                              "extended-hours price (about 16 min delayed) or the official close.")
            a = {**a, "close": ext["close"] if basis == closing else ext["price"]}
        bars = _history(data_client, symbol, datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        if not whatif.enough(bars, horizon):
            st.markdown('<div class="tx-empty">Not enough price history for this ticker to test scenarios.</div>',
                        unsafe_allow_html=True)
            return
        (_own if mode == "I own it" else _buy)(bars, symbol, a, horizon, hname)
        years = len(bars) / 252
        st.caption(f"Odds come from this stock's last {years:.1f} years of daily prices (each past session as a "
                   "starting point). Past frequencies, not predictions or investment advice; trading costs and "
                   "taxes aren't included.")


# ------------------------------------------------------------------ explanations behind the i icons
PLANNER_TIP = (
    "Type in your shares and prices to see what each choice would mean in dollars.\n"
    "**I own it:** profit or loss now, at your target and at your stop, plus selling part now or buying more.\n"
    "**Thinking of buying:** cost, risk and reward, and how often a lower buy price actually got filled.\n"
    "The odds come from this stock's own past: every past day is treated as a starting point, and we count how "
    "often price got to each level within the chosen time.")
NOW_TIP = "Your gain or loss if you sold everything at today's price."
STOP_TIP = (
    "What you'd lose if the stop sells you out. A stock that opens below your stop sells at that lower price, "
    "so real losses can be bigger.")
RACE_TIP = (
    "From every past day, did price reach your **target** or your **stop** first, within the chosen time?\n"
    "**Neither** = it stayed between them; the result then uses the price at the end of the window.\n"
    "A day that touched both counts as the stop first, to be careful.\n"
    "**Average result** = what this exact plan made on average across all those past starts.")
LADDER_TIP = (
    "Possible prices, highest first. **P&L** = your gain or loss if you sold there.\n"
    "**Reached %** = how often price got to that level at some point within {h}, on past days.\n"
    "**Good / Bad (top/bottom 10%)** = where the price ended {h} later on the best and worst tenth of past days.")
TRIM_TIP = (
    "Selling some shares now locks in that part's result; the rest still rides to your target or stop. "
    "A common way to reduce risk while keeping some upside.")
ADD_TIP = (
    "Buying more at a lower price lowers your average cost (averaging down), but it also makes the position "
    "bigger, so a fall to the stop costs more. The odds show how often price actually dipped that far.")
FILL_TIP = (
    "If your buy price is below today's price, the order only fills if the stock dips there. This is how often "
    "it did within the chosen time, on past days.")
RR_TIP = "How much you stand to win at the target for each $1 you'd lose at the stop."
WINS_TIP = (
    "With this reward : risk, the share of trades that must hit the target (not the stop) just to break even. "
    "Compare it with the target-first odds below.")
