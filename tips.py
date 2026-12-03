"""Hover info icons: a small (i) next to a label that opens a plain-language explanation.

    st.markdown(f"Win rate {tips.tip('Share of trades that made money.')}", unsafe_allow_html=True)

Works on hover and on keyboard focus/tap (the icon is focusable). CSS is injected once by dashboard.py
(tips.CSS). align: "c" centres the bubble under the icon, "l" opens it to the right of the icon
(use near a left edge), "r" opens it to the left (use near a right edge).
"""
import html
import time

CSS = """
.tx-tip { position:relative; display:inline-flex; align-items:center; justify-content:center; width:15px; height:15px;
  margin-left:5px; border-radius:99px; border:1px solid #4a4318; color:#a6a18c; font:700 10px/1 Inter, system-ui, sans-serif;
  font-style:normal; cursor:help; vertical-align:middle; text-transform:none; letter-spacing:0; flex:none; }
.tx-tip:hover, .tx-tip:focus { color:#ffd60a; border-color:#ffd60a; outline:none; box-shadow:0 0 8px rgba(255,214,10,.45); }
.tx-tip-body { display:none; position:absolute; z-index:1000; top:calc(100% + 8px); left:50%;
  transform:translateX(-50%); width:max-content; max-width:290px; background:#16150f; border:1px solid #4a4318;
  border-radius:8px; border-top:2px solid #ffd60a; padding:9px 11px; font:400 12px/1.5 Inter, system-ui, sans-serif; color:#f6f3e6; text-align:left;
  white-space:normal; box-shadow:0 8px 24px rgba(0,0,0,.5); pointer-events:none; }
.tx-tip-body b { color:#ffd60a; font-weight:600; }
/* Hidden bubbles take no space (display:none), so ones near the right edge can't widen the page. */
.tx-tip:hover .tx-tip-body, .tx-tip:focus .tx-tip-body { display:block; }
/* Streamlit stacks each element in its own box, so later elements paint over an open bubble.
   Lift whichever boxes hold the open one above their neighbours. */
[data-testid="stElementContainer"]:has(.tx-tip:hover), [data-testid="stElementContainer"]:has(.tx-tip:focus),
[data-testid="stColumn"]:has(.tx-tip:hover), [data-testid="stColumn"]:has(.tx-tip:focus),
[data-testid="stVerticalBlockBorderWrapper"]:has(.tx-tip:hover),
[data-testid="stVerticalBlockBorderWrapper"]:has(.tx-tip:focus) { position:relative; z-index:1001; }
.tx-tip.l .tx-tip-body { left:-8px; transform:none; }
.tx-tip.r .tx-tip-body { left:auto; right:-8px; transform:none; }
"""

# Keeps every bubble on-screen whatever its align: when one opens, it's nudged sideways if it would cross the
# window edge (cards move around with window width, so a fixed align can't be right everywhere). Injected once by
# dashboard.py through st.iframe, which shares the app's origin and so can reach the page.
EDGE_JS = """<script>
(function () {
  var w = window.parent, d = w.document;
  if (w.__txTipEdge) return;
  w.__txTipEdge = true;
  function fit(e) {
    var t = e.target && e.target.closest && e.target.closest('.tx-tip');
    if (!t) return;
    var b = t.querySelector('.tx-tip-body');
    if (!b) return;
    b.style.translate = '';
    var r = b.getBoundingClientRect(), pad = 8, vw = w.innerWidth, shift = 0;
    if (r.right > vw - pad) shift = (vw - pad) - r.right;
    if (r.left + shift < pad) shift = pad - r.left;
    if (shift) b.style.translate = shift + 'px 0';
  }
  d.addEventListener('mouseover', fit, true);
  d.addEventListener('focusin', fit, true);
})();
</script>"""


def tip(text: str, align: str = "c") -> str:
    """An (i) icon whose bubble shows `text`. Newlines become line breaks; **x** becomes bold."""
    body = html.escape(text.strip())
    parts = body.split("**")
    body = "".join(f"<b>{p}</b>" if i % 2 else p for i, p in enumerate(parts))
    body = body.replace("\n", "<br>")
    cls = "tx-tip" + ("" if align == "c" else f" {align}")
    return f'<span class="{cls}" tabindex="0" aria-label="More info">i<span class="tx-tip-body" role="tooltip">{body}</span></span>'


def sortable(df, formats: dict | None = None, colors: dict | None = None, bold_rows=None, na: str = "—"):
    """A Styler for st.dataframe that keeps numbers numeric, so clicking a column header sorts by value.

    formats: {column: "{:+.2f}"}; numeric columns without one get a sensible default. Missing values show
    as `na`. colors: {column: fn(value) -> css color or ""}. bold_rows: fn(row) -> bool.
    """
    import pandas as pd

    formats = dict(formats or {})
    out = df.copy()
    for c in out.columns:
        if c in formats:
            if not pd.api.types.is_numeric_dtype(out[c]):
                num = pd.to_numeric(out[c], errors="coerce")
                if num.notna().sum() == out[c].notna().sum():  # only convert columns that are really numbers
                    out[c] = num
        elif pd.api.types.is_bool_dtype(out[c]):
            continue
        elif pd.api.types.is_numeric_dtype(out[c]):
            formats[c] = "{:,.0f}" if pd.api.types.is_integer_dtype(out[c]) else "{:,.2f}"
        else:
            out[c] = out[c].astype(object).where(out[c].notna(), na)
    sty = out.style.format(formats, na_rep=na)
    for col, fn in (colors or {}).items():
        if col in out.columns:
            sty = sty.map(lambda v, fn=fn: (f"color:{fn(v)}" if fn(v) else ""), subset=[col])
    if bold_rows is not None:
        sty = sty.apply(lambda r: ["font-weight:700" if bold_rows(r) else ""] * len(r), axis=1)
    return sty


def sign_color(gain: str, loss: str):
    """colors= helper: gain colour above zero, loss colour below, none at zero or missing."""
    return lambda v: "" if v is None or v != v or v == 0 or isinstance(v, str) else (gain if v > 0 else loss)


def as_text(df, formats: dict):
    """Older name for sortable(): missing values show as an em dash and numbers still sort by value."""
    return sortable(df, formats)


TICKER_STYLE = "color:#ffd60a;font-weight:700"  # tickers you can click read as links
SCROLL_FLAG = "_scroll_to_lookup"  # set on a ticker click; ticker_view scrolls the lookup into view
SCROLL_TARGET = "_scroll_target"   # optional element id to scroll to instead of the top (e.g. an opened list)


def ticker_link(key: str, symbols, col: str = "Ticker") -> dict:
    """st.dataframe kwargs that make each cell in `col` a link to the Ticker Lookup.

    A click on a ticker cell sets the lookup symbol; clicks on other cells do nothing. Row positions come back
    in the original frame order even after a header sort, so `symbols` must match the frame's row order.
    """
    import streamlit as st
    symbols = list(symbols)

    # Act like a link, not a sticky selection: after each click the grid gets a new key, so it redraws with no
    # highlighted cell. A leftover highlight would sit on the wrong row once rows reorder, and a second click on
    # it would deselect instead of open.
    gen = f"_{key}_gen"
    wkey = f"{key}_{st.session_state.get(gen, 0)}"

    def _open():
        try:
            cells = st.session_state[wkey]["selection"]["cells"]
        except Exception:
            cells = []
        for row, c in cells:
            if c == col and 0 <= row < len(symbols):
                st.session_state["lookup_symbol"] = symbols[row]
                st.session_state[SCROLL_FLAG] = time.time_ns()
                st.session_state.pop(SCROLL_TARGET, None)  # a ticker always scrolls up to the lookup
                st.session_state["_goto_tab"] = "Ticker Lookup"  # tables on other tabs jump there too
        st.session_state[gen] = st.session_state.get(gen, 0) + 1

    return {"key": wkey, "on_select": _open, "selection_mode": "single-cell"}
