"""Hover info icons: a small (i) next to a label that opens a plain-language explanation.

    st.markdown(f"Win rate {tips.tip('Share of trades that made money.')}", unsafe_allow_html=True)

Works on hover and on keyboard focus/tap (the icon is focusable). CSS is injected once by dashboard.py
(tips.CSS). align: "c" centres the bubble under the icon, "l" opens it to the right of the icon
(use near a left edge), "r" opens it to the left (use near a right edge).
"""
import html

CSS = """
.tx-tip { position:relative; display:inline-flex; align-items:center; justify-content:center; width:15px; height:15px;
  margin-left:5px; border-radius:99px; border:1px solid #5a5a55; color:#9a998f; font:700 10px/1 Inter, system-ui, sans-serif;
  font-style:normal; cursor:help; vertical-align:middle; text-transform:none; letter-spacing:0; flex:none; }
.tx-tip:hover, .tx-tip:focus { color:#f0efec; border-color:#c3c2b7; outline:none; }
.tx-tip-body { visibility:hidden; opacity:0; position:absolute; z-index:1000; top:calc(100% + 8px); left:50%;
  transform:translateX(-50%); width:max-content; max-width:290px; background:#262624; border:1px solid #3d3d39;
  border-radius:8px; padding:9px 11px; font:400 12px/1.5 Inter, system-ui, sans-serif; color:#e8e7e3; text-align:left;
  white-space:normal; box-shadow:0 8px 24px rgba(0,0,0,.5); transition:opacity .12s; pointer-events:none; }
.tx-tip-body b { color:#f0efec; font-weight:600; }
.tx-tip:hover .tx-tip-body, .tx-tip:focus .tx-tip-body { visibility:visible; opacity:1; }
/* Streamlit stacks each element in its own box, so later elements paint over an open bubble.
   Lift whichever boxes hold the open one above their neighbours. */
[data-testid="stElementContainer"]:has(.tx-tip:hover), [data-testid="stElementContainer"]:has(.tx-tip:focus),
[data-testid="stColumn"]:has(.tx-tip:hover), [data-testid="stColumn"]:has(.tx-tip:focus),
[data-testid="stVerticalBlockBorderWrapper"]:has(.tx-tip:hover),
[data-testid="stVerticalBlockBorderWrapper"]:has(.tx-tip:focus) { position:relative; z-index:1001; }
.tx-tip.l .tx-tip-body { left:-8px; transform:none; }
.tx-tip.r .tx-tip-body { left:auto; right:-8px; transform:none; }
"""


def tip(text: str, align: str = "c") -> str:
    """An (i) icon whose bubble shows `text`. Newlines become line breaks; **x** becomes bold."""
    body = html.escape(text.strip())
    parts = body.split("**")
    body = "".join(f"<b>{p}</b>" if i % 2 else p for i, p in enumerate(parts))
    body = body.replace("\n", "<br>")
    cls = "tx-tip" + ("" if align == "c" else f" {align}")
    return f'<span class="{cls}" tabindex="0" aria-label="More info">i<span class="tx-tip-body" role="tooltip">{body}</span></span>'


def as_text(df, formats: dict):
    """Format columns as text so missing values show as an em dash (st.dataframe prints NaN as "None")."""
    out = df.copy()
    for col, fmt in formats.items():
        out[col] = [("—" if v is None or v != v else fmt.format(v)) for v in out[col]]
    return out
