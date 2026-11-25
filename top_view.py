"""Top-10 list cards for the Ticker Lookup tab: Steady Uptrend and Under $5 Uptrend. Each card opens its
list. Reads models/top_odds*.json, written by `python -m research.top_odds` (the bot refreshes both
once a day after the close)."""
import json
from pathlib import Path

import streamlit as st

import config
import tips

MODELS = Path(__file__).resolve().parent / "models"
LISTS = {
    "steady": {"file": "top_odds.json", "title": "Steady Uptrend", "sub": "Liquid US stocks priced $10+"},
    "under5": {"file": "top_odds_under5.json", "title": "Under $5 Uptrend", "sub": "Stocks trading between $1 and $5"},
}
UP_C, DOWN_C, MUTED_C, TEXT_C = "#0ca30c", "#e66767", "#9a998f", "#f0efec"
HORIZONS = ["1 week", "2 weeks", "1 month"]


@st.cache_data(ttl=600, show_spinner=False)
def _load(path: str, mtime: float) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None


def load(key: str = "steady") -> dict | None:
    path = MODELS / LISTS[key]["file"]
    return _load(str(path), path.stat().st_mtime) if path.exists() else None


def _verdict(m: dict) -> tuple[str, str, str]:
    """(short label, long text, colour) for how the ranking did on unseen data."""
    h1 = m["methods"][m["chosen"]]["holdout"].get("1 month", {})
    if m.get("proven"):
        return ("Edge held up", f"Over 1 month the picks beat the average stock in this list by "
                f"{h1.get('hit_lift', 0) * 100:.1f} points, a small but statistically solid edge; over 1-2 weeks "
                "the edge could be luck.", UP_C)
    if m.get("beats_average"):
        return ("Small edge, could be luck", "Beat the average stock in this list on unseen data, but the edge is "
                "small enough that it could be luck. Treat it as a tilt, not a sure thing.", "#e0a400")
    if h1.get("hit_lift", 0) > 0 and h1.get("big_loss", 1) < 0.3:
        return ("Steadier, not proven", f"On unseen data the picks rose a bit more often than the average stock in "
                f"this list ({h1.get('hit_lift', 0) * 100:+.1f} points) and fell 5%+ less often, but gained less on "
                "average, and the edge is small enough to be luck. Not a proven edge.", "#e0a400")
    return ("No proven edge", "Did NOT beat simply owning the average stock in this list on unseen data. Shown "
            "for reference only.", DOWN_C)


def _money(x: float) -> str:
    return f"{'+' if x >= 0 else '-'}${abs(x):,.2f}"


def _pill(p_up: float, usd: float) -> str:
    up = p_up >= 0.5
    if up != (usd >= 0):  # odds and typical move disagree: call it even rather than pick a side
        return (f'<div style="display:inline-block;padding:4px 10px;border-radius:9px;border:1px solid {MUTED_C};'
                f'color:{MUTED_C};white-space:nowrap;line-height:1.25"><div style="font-weight:700;font-size:.85rem">'
                f'≈ 50/50</div><div style="font-size:.76rem;font-weight:600">{_money(usd)}</div></div>')
    c = UP_C if up else DOWN_C
    p = p_up if up else 1 - p_up
    return (f'<div style="display:inline-block;padding:4px 10px;border-radius:9px;border:1px solid {c};'
            f'color:{c};font-variant-numeric:tabular-nums;white-space:nowrap;line-height:1.25">'
            f'<div style="font-weight:700;font-size:.85rem">{"▲" if up else "▼"} {p * 100:.0f}% {"up" if up else "down"}</div>'
            f'<div style="font-size:.76rem;font-weight:600">{_money(usd)}</div></div>')


def _banner(m: dict, pos: float) -> str:
    chosen = m["methods"][m["chosen"]]
    rows = []
    for h in HORIZONS:
        s = chosen["holdout"].get(h)
        if not s:
            continue
        c = UP_C if s["hit"] >= 0.5 else DOWN_C
        lift_c = UP_C if s["hit_lift"] > 0 else DOWN_C
        rows.append(
            f'<td style="padding:6px 10px"><b style="color:{TEXT_C}">{h}</b></td>'
            f'<td style="padding:6px 10px;color:{c};font-weight:700">{s["hit"] * 100:.0f}% rose</td>'
            f'<td style="padding:6px 10px;color:{MUTED_C}">{s["u_hit"] * 100:.0f}% in this list</td>'
            f'<td style="padding:6px 10px;color:{lift_c};font-weight:600">{s["hit_lift"] * 100:+.1f} pts</td>'
            f'<td style="padding:6px 10px;color:{c};font-weight:700">{_money(s["ret"] * pos)}</td>'
            f'<td style="padding:6px 10px;color:{MUTED_C}">{_money(s["u_ret"] * pos)} in this list</td>'
            f'<td style="padding:6px 10px;color:{MUTED_C}">{s["big_loss"] * 100:.0f}% fell 5%+</td>')
        spy = (m.get("index") or {}).get(h)
        if spy:
            rows.append(
                f'<td style="padding:6px 10px;color:{MUTED_C}">&nbsp;&nbsp;vs S&amp;P 500 fund (SPY)</td>'
                f'<td style="padding:6px 10px;color:{TEXT_C};font-weight:600">{spy["hit"] * 100:.0f}% rose</td>'
                f'<td style="padding:6px 10px"></td><td style="padding:6px 10px"></td>'
                f'<td style="padding:6px 10px;color:{TEXT_C};font-weight:600">{_money(spy["ret"] * pos)}</td>'
                f'<td style="padding:6px 10px"></td>'
                f'<td style="padding:6px 10px;color:{MUTED_C}">{spy["big_loss"] * 100:.0f}% fell 5%+</td>')
    head = "".join(f'<th style="padding:4px 10px;text-align:left;font-weight:600">{t}</th>' for t in
                   ["Holding", "Past top-10 picks", "Average stock", "Edge", f"Avg on ${pos:,.0f}", "Benchmark", "Bad outcomes"])
    return (f'<div style="overflow-x:auto"><table style="border-collapse:collapse;font-size:.8rem;color:{MUTED_C};width:100%">'
            f'<tr style="border-bottom:1px solid #2a2a28">{head}</tr>'
            + "".join(f'<tr style="border-bottom:1px solid #222">{r}</tr>' for r in rows) + "</table></div>")


def _card(key: str, m: dict | None, is_open: bool) -> None:
    meta = LISTS[key]
    with st.container(border=True):
        if not m or not m.get("top"):
            st.markdown(f'<div class="tx-card-title">{meta["title"]}</div><div class="tx-card-note">{meta["sub"]}</div>'
                        '<div class="tx-empty" style="padding:14px">Not built yet. The bot builds it after the close.</div>',
                        unsafe_allow_html=True)
            return
        h1 = m["methods"][m["chosen"]]["holdout"].get("1 month", {})
        spy1 = (m.get("index") or {}).get("1 month", {})
        label, verdict_text, vc = _verdict(m)
        hit = h1.get("hit", 0)
        hc = UP_C if hit >= 0.5 else DOWN_C
        chips = "".join(f'<span style="padding:2px 8px;border:1px solid #2a2a28;border-radius:99px;font-size:.75rem;'
                        f'color:{TEXT_C}">{t["symbol"]}</span>' for t in m["top"][:5])
        spy_txt = f" · S&amp;P 500 fund {spy1['hit'] * 100:.0f}%" if spy1 else ""
        st.markdown(
            f'<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">'
            f'<div><div class="tx-card-title" style="font-size:1.05rem">{meta["title"]}</div>'
            f'<div class="tx-card-note">{meta["sub"]} · ranked by {m["chosen_name"].lower()}</div></div>'
            f'<span style="display:inline-flex;align-items:center;gap:6px;font-size:.72rem;color:{TEXT_C};'
            f'border:1px solid {vc};border-radius:99px;padding:3px 9px;white-space:nowrap">'
            f'<i style="width:7px;height:7px;border-radius:99px;background:{vc}"></i>{label}{tips.tip(verdict_text, "r")}</span></div>'
            f'<div style="display:flex;align-items:baseline;gap:8px;margin-top:6px">'
            f'<span style="font-size:1.7rem;font-weight:700;color:{hc};font-variant-numeric:tabular-nums">{hit * 100:.0f}%</span>'
            f'<span style="font-size:.8rem;color:{MUTED_C};display:inline-flex;align-items:center">of past picks rose within a month'
            f'{tips.tip(PICKS_TIP, "l" if key == next(iter(LISTS)) else "r")}</span></div>'
            f'<div style="font-size:.78rem;color:{MUTED_C}">Average stock in this list {h1.get("u_hit", 0) * 100:.0f}%'
            f'{spy_txt} · {h1.get("big_loss", 0) * 100:.0f}% of picks fell 5%+</div>'
            f'<div style="display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 4px">{chips}'
            f'<span style="font-size:.75rem;color:{MUTED_C};padding:2px 4px">+{max(0, len(m["top"]) - 5)} more</span></div>',
            unsafe_allow_html=True)
        if st.button("Hide list" if is_open else "View list", key=f"open_{key}", width="stretch",
                     type="primary" if is_open else "secondary"):
            st.session_state["top_list"] = None if is_open else key
            st.rerun()


def render():
    models = {k: load(k) for k in LISTS}
    st.markdown('<div class="tx-card-title" style="margin:4px 0 8px;display:flex;align-items:center">'
                f'Top 10 lists: most likely to go up{tips.tip(LISTS_TIP, "l")}</div>', unsafe_allow_html=True)
    open_key = st.session_state.get("top_list")
    cols = st.columns(len(LISTS))
    for col, key in zip(cols, LISTS):
        with col:
            _card(key, models[key], open_key == key)
    if open_key and models.get(open_key) and models[open_key].get("top"):
        st.write("")
        _render_list(open_key, models[open_key])


def _render_list(key: str, m: dict):
    meta = LISTS[key]
    with st.container(border=True):
        st.markdown(f'<div class="tx-card-title" style="display:flex;align-items:center">{meta["title"]}: top 10'
                    f'{tips.tip(TABLE_TIP, "l")}</div>', unsafe_allow_html=True)
        pos = config.BASE_CAPITAL * 0.25
        chosen = m["methods"][m["chosen"]]
        h1 = chosen["holdout"].get("1 month", {})
        spy1 = (m.get("index") or {}).get("1 month", {})
        _, verdict, vc = _verdict(m)
        tested = m.get("universe_total", m["universe"])
        if key == "under5":
            st.markdown(
                f'<div style="display:flex;gap:8px;align-items:flex-start;padding:8px 12px;border-radius:10px;'
                f'border:1px solid {DOWN_C};color:{TEXT_C};font-size:.83rem;margin:4px 0 10px">'
                f'<i style="width:8px;height:8px;margin-top:6px;border-radius:99px;background:{DOWN_C};flex:none"></i>'
                '<span><b>Higher risk:</b> stocks under $5 swing far more, cost more to trade (0.5% round trip is '
                'already deducted), and are delisted much more often. Delisted stocks are missing from this history, '
                'so the real results would have been worse than shown.</span></div>', unsafe_allow_html=True)
        st.markdown(
            f'<div class="tx-card-note">Ranked by <b style="color:{TEXT_C}">{m["chosen_name"]}</b>, the method that '
            f'did best out of 5 tested on {tested} US stocks over 5 years (chosen on data before '
            f'{chosen["cut"]}, then checked on data after it). Prices as of {m["as_of"]}; refreshed {m["generated"][:16].replace("T", " ")}.</div>'
            f'<div style="display:flex;gap:8px;align-items:flex-start;padding:8px 12px;border-radius:10px;'
            f'border:1px solid {vc};color:{TEXT_C};font-size:.83rem;margin:4px 0 10px">'
            f'<i style="width:8px;height:8px;margin-top:6px;border-radius:99px;background:{vc};flex:none"></i>'
            f'<span><b>How these picks did on unseen data:</b> {verdict}</span></div>'
            + (f'<div style="display:flex;gap:8px;align-items:flex-start;padding:8px 12px;border-radius:10px;'
               f'border:1px solid #3987e5;color:{TEXT_C};font-size:.83rem;margin:0 0 10px">'
               f'<i style="width:8px;height:8px;margin-top:6px;border-radius:99px;background:#3987e5;flex:none"></i>'
               f'<span><b>Highest odds of all:</b> an S&amp;P 500 index fund rose in {spy1["hit"] * 100:.0f}% of months '
               f'in the same period, against {h1.get("hit", 0) * 100:.0f}% for these picks, and fell 5%+ far less often. '
               'Owning many stocks at once beats picking any 10 for the odds of not losing.</span></div>'
               if spy1 else ""),
            unsafe_allow_html=True)
        st.markdown(f'<div style="display:flex;align-items:center;font-size:.8rem;color:{TEXT_C};font-weight:600;'
                    f'margin-bottom:2px">How past top-10 picks did{tips.tip(BANNER_TIP.format(pos=pos), "l")}</div>',
                    unsafe_allow_html=True)
        st.markdown(_banner(m, pos), unsafe_allow_html=True)
        st.write("")

        th = "".join(f'<th style="padding:6px 10px;text-align:left;font-size:.7rem;letter-spacing:.06em;'
                     f'text-transform:uppercase;color:{MUTED_C};font-weight:600;white-space:nowrap">{t}</th>'
                     for t in ["#", "Ticker", "Price", "1-mo", "Next 1 week", "Next 2 weeks", "Next 1 month"])
        body = []
        for i, t in enumerate(m["top"], 1):
            r = t["r1m"]
            odds = t.get("odds") or {}
            cells = [f'<td style="padding:8px 10px;color:{MUTED_C}">{i}</td>',
                     f'<td style="padding:8px 10px;color:{TEXT_C};font-weight:700">{t["symbol"]}</td>',
                     f'<td style="padding:8px 10px;color:{TEXT_C};font-variant-numeric:tabular-nums">${t["price"]:,.2f}</td>',
                     f'<td style="padding:8px 10px;color:{UP_C if r >= 0 else DOWN_C};font-variant-numeric:tabular-nums">{r * 100:+.1f}%</td>']
            for h in HORIZONS:
                o = odds.get(h)
                cells.append(f'<td style="padding:6px 8px">{_pill(o["p_up"], o["usd_position"]) if o else "–"}</td>')
            body.append(f'<tr style="border-top:1px solid #2a2a28">{"".join(cells)}</tr>')
        st.markdown(f'<div style="overflow-x:auto"><table style="border-collapse:collapse;width:100%">'
                    f'<tr>{th}</tr>{"".join(body)}</table></div>', unsafe_allow_html=True)
        pick = st.pills("Open a pick in the lookup above", [t["symbol"] for t in m["top"]], key=f"top_pick_{key}")
        # Apply a chip only when it changes, so a later typed search isn't overridden by an old chip.
        if pick and pick != st.session_state.get("_top_pick_applied"):
            st.session_state["_top_pick_applied"] = pick
            st.session_state["lookup_symbol"] = pick
            st.rerun()
        st.caption(f"Each pill: how often this stock rose (green) or fell (red) over that period on days like today in "
                   f"its own 5-year history, and its typical move on a ${pos:,.0f} position. The table above is the "
                   "honest test of the ranking itself. Historical frequencies, not predictions or advice; past "
                   "results come from stocks still listed today, which flatters them.")


# ------------------------------------------------------------------ explanations behind the i icons
LISTS_TIP = ("Two rankings rebuilt every evening after the close. Each was chosen and then tested on years of "
             "past data it never saw. The badge on each card says whether its edge held up; **View list** shows "
             "the ten names and the full test.")
PICKS_TIP = ("**Backtest hit rate:** of the stocks this ranking put in its top 10 in the past (on data it hadn't "
             "seen), this share were higher one month later.\nCompare it with the **average stock in this list** "
             "underneath: the gap between the two is the ranking's real edge. The S&P 500 fund figure is the "
             "easy alternative. **Fell 5%+** is how often a pick lost 5% or more.")
TABLE_TIP = ("**1-mo:** the stock's return over the past month.\n**Next 1 week / 2 weeks / 1 month:** like the "
             "odds cards above: how often this stock rose (green) or fell (red) over that period on past days like "
             "today, and its typical $ move on a sample position. **≈ 50/50** when the odds and the typical move "
             "disagree.\nTap a ticker under the table to open it in the lookup.")
BANNER_TIP = ("**Holding:** how long each past pick was held.\n**Past top-10 picks:** share that rose. "
              "**Average stock:** the same for every stock in this list, the bar to beat. **Edge:** the difference "
              "in points; positive means the ranking helped.\n**Avg on ${pos:,.0f}:** average gain or loss on that "
              "position, with the list average and the S&P 500 fund as benchmarks. **Bad outcomes:** share that fell "
              "5% or more.")
