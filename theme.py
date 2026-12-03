"""TradotX visual theme: black and neon yellow, sci-fi command-deck look.

Every view imports its colours from here, so the palette lives in one place.
Semantics: ACCENT (yellow) = brand / primary series / focus. GAIN (green) and LOSS (red) = money up / down.
WARN (orange) = caution, kept distinct from the yellow accent. INFO (cyan) = benchmark / neutral highlight.
"""

# ---- surfaces and ink ----
BG = "#060606"          # page
SURFACE = "#0e0e0c"     # cards
SURFACE_2 = "#16150f"   # raised: tooltips, table headers, hover
BORDER = "#2b2814"      # yellow-tinted hairline
BORDER_HI = "#4a4318"   # hover / focus border
TEXT = "#f6f3e6"
MUTED = "#a6a18c"       # secondary text
DIM = "#6f6b5c"         # tertiary text, axis labels

# ---- signal colours ----
ACCENT = "#ffd60a"      # neon yellow
ACCENT_SOFT = "rgba(255,214,10,.14)"
ACCENT_GLOW = "rgba(255,214,10,.35)"
GAIN = "#2ee59d"        # neon green
LOSS = "#ff4d6d"        # neon red
WARN = "#ff9f1c"        # orange (not yellow, so it never reads as the accent)
INFO = "#4cc9f0"        # cyan
NEUTRAL = "#3a382c"     # diverging midpoint / recessive fills
CASH = "#2f2d22"

# ---- chart series ----
PORTFOLIO = ACCENT
BENCH = INFO
EMA20 = WARN
EMA50 = DIM
CATEGORICAL = [ACCENT, INFO, GAIN, "#f72585", WARN, "#9d7bff", "#e9e4cc", LOSS]

TONE = {"good": GAIN, "warn": WARN, "bad": LOSS, "neutral": MUTED}

FONT_BODY = "Inter"
FONT_DISPLAY = "Orbitron"
FONT_MONO = "JetBrains Mono"

CSS = f"""
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Orbitron:wght@500;600;700;800&family=JetBrains+Mono:wght@400;500;600;700&display=swap');
:root {{ --tx-accent:{ACCENT}; --tx-bg:{BG}; --tx-surface:{SURFACE}; --tx-border:{BORDER}; --tx-text:{TEXT}; --tx-muted:{MUTED}; }}
html, body, [class*="css"] {{ font-family:'{FONT_BODY}', system-ui, sans-serif; }}

/* page: faint blueprint grid + top glow */
.stApp {{
  background:
    radial-gradient(1200px 420px at 50% -120px, rgba(255,214,10,.09), transparent 70%),
    linear-gradient(rgba(255,214,10,.028) 1px, transparent 1px) 0 0 / 100% 32px,
    linear-gradient(90deg, rgba(255,214,10,.028) 1px, transparent 1px) 0 0 / 32px 100%,
    {BG};
}}
.block-container {{ padding-top:1.2rem; padding-bottom:2.5rem; max-width:1480px; }}
header[data-testid="stHeader"] {{ background:transparent; }}
::selection {{ background:{ACCENT}; color:#000; }}
::-webkit-scrollbar {{ width:10px; height:10px; }}
::-webkit-scrollbar-thumb {{ background:{BORDER_HI}; border-radius:99px; border:2px solid {BG}; }}
::-webkit-scrollbar-track {{ background:{BG}; }}

/* sidebar */
section[data-testid="stSidebar"] {{ background:linear-gradient(180deg, #0b0b09, {BG}); border-right:1px solid {BORDER}; }}
section[data-testid="stSidebar"] h1, section[data-testid="stSidebar"] h2, section[data-testid="stSidebar"] h3 {{
  font-family:'{FONT_DISPLAY}', sans-serif; letter-spacing:.08em; }}

/* headings */
h1, h2, h3 {{ font-family:'{FONT_DISPLAY}', sans-serif !important; letter-spacing:.06em; color:{TEXT}; }}
h1 {{ text-shadow:0 0 18px {ACCENT_GLOW}; }}

/* cards: bordered containers get HUD corner brackets */
div[data-testid="stVerticalBlockBorderWrapper"] {{
  position:relative; background:linear-gradient(180deg, rgba(255,214,10,.025), transparent 60%), {SURFACE};
  border:1px solid {BORDER} !important; border-radius:12px; transition:border-color .2s, box-shadow .2s;
}}
div[data-testid="stVerticalBlockBorderWrapper"]:hover {{ border-color:{BORDER_HI} !important;
  box-shadow:0 0 0 1px rgba(255,214,10,.05), 0 8px 30px rgba(0,0,0,.45); }}
div[data-testid="stVerticalBlockBorderWrapper"]::before, div[data-testid="stVerticalBlockBorderWrapper"]::after {{
  content:""; position:absolute; width:12px; height:12px; pointer-events:none; opacity:.85; }}
div[data-testid="stVerticalBlockBorderWrapper"]::before {{ top:-1px; left:-1px;
  border-top:2px solid {ACCENT}; border-left:2px solid {ACCENT}; border-top-left-radius:12px; }}
div[data-testid="stVerticalBlockBorderWrapper"]::after {{ bottom:-1px; right:-1px;
  border-bottom:2px solid {ACCENT}; border-right:2px solid {ACCENT}; border-bottom-right-radius:12px; }}

/* metrics */
div[data-testid="stMetric"] {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:12px; padding:14px 16px; }}
div[data-testid="stMetricLabel"] p {{ font-size:.68rem !important; letter-spacing:.12em; text-transform:uppercase;
  color:{MUTED} !important; font-weight:600; }}
div[data-testid="stMetricValue"] {{ font-family:'{FONT_MONO}', monospace; font-size:1.3rem !important;
  font-weight:600 !important; font-variant-numeric:tabular-nums; color:{TEXT} !important; }}

/* text helpers used across views */
.tx-card-title {{ font-family:'{FONT_DISPLAY}', sans-serif; font-size:.82rem; font-weight:700; color:{TEXT};
  letter-spacing:.09em; text-transform:uppercase; }}
.tx-card-title::before {{ content:""; display:inline-block; width:6px; height:6px; margin-right:9px; background:{ACCENT};
  box-shadow:0 0 8px {ACCENT}; transform:rotate(45deg); flex:none; }}
.tx-card-note {{ font-size:.78rem; color:{MUTED}; margin-top:3px; margin-bottom:6px; }}
.tx-status {{ font-size:.8rem; color:{MUTED}; margin:2px 0 10px; }}
.tx-muted {{ color:{MUTED}; font-size:.78rem; }}
.tx-empty {{ padding:26px 12px; text-align:center; color:{MUTED}; font-size:.88rem;
  border:1px dashed {BORDER_HI}; border-radius:10px; margin:6px 0 4px; background:rgba(255,214,10,.02); }}
.tx-banner {{ display:flex; align-items:center; gap:8px; padding:8px 12px; border-radius:10px; border:1px solid {BORDER};
  background:{SURFACE_2}; color:{TEXT}; font-size:.84rem; margin:6px 0 10px; }}
.tx-dot {{ display:inline-block; width:8px; height:8px; border-radius:99px; margin-right:6px; flex:none;
  box-shadow:0 0 8px currentColor; }}

/* meters */
.tx-meter {{ margin:12px 0 4px; }}
.tx-meter-head {{ display:flex; justify-content:space-between; font-size:.8rem; color:{MUTED}; }}
.tx-meter-fig {{ font-family:'{FONT_MONO}', monospace; font-variant-numeric:tabular-nums; color:{TEXT}; font-weight:600; }}
.tx-meter-track {{ height:8px; background:{NEUTRAL}; border-radius:99px; margin-top:6px; overflow:hidden; }}
.tx-meter-fill {{ height:100%; border-radius:99px; box-shadow:0 0 10px currentColor; }}

/* allocation bar */
.tx-seg {{ display:flex; gap:2px; height:22px; border-radius:6px; overflow:hidden; margin:10px 0 12px; }}
.tx-chips {{ display:flex; flex-wrap:wrap; gap:6px 14px; font-size:.78rem; color:{MUTED}; }}
.tx-chip {{ display:inline-flex; align-items:center; gap:6px; }}
.tx-chip i {{ width:10px; height:10px; border-radius:3px; display:inline-block; }}
.tx-chip b {{ color:{TEXT}; font-weight:600; }}
.tx-chip em {{ font-style:normal; color:{MUTED}; }}

/* tabs: HUD strip with glowing active tab */
div[data-baseweb="tab-list"] {{ gap:4px; border-bottom:1px solid {BORDER}; }}
div[data-baseweb="tab-list"] {{ gap:0 !important; max-width:100%; overflow-x:auto; scrollbar-width:none; }}
/* Narrow windows: the tab strip scrolls in place (Streamlit adds arrows), and hidden tooltip bubbles near the
   right edge must not widen the page into a sideways scroll. */
[data-testid="stMain"] {{ overflow-x:hidden; }}
/* Script-only frames (tab jumps, scroll, tooltip edge fix) are 1px tall; collapse them so they leave no line. */
[data-testid="stElementContainer"]:has(> iframe[srcdoc^="<script"]) {{
  height:0 !important; min-height:0 !important; overflow:hidden; margin:0 !important; }}
/* Quick guide pop-up: never taller than the window; scrolls inside instead of running off-screen. */
[data-testid="stPopoverBody"] {{ max-height:min(65vh, calc(100vh - 280px)); overflow-y:auto;
  max-width:min(440px, 92vw); }}
button[data-baseweb="tab"] {{ font-family:'{FONT_DISPLAY}', sans-serif; font-weight:600; font-size:.64rem;
  letter-spacing:.05em; text-transform:uppercase; color:{MUTED}; padding:8px 9px; border-radius:8px 8px 0 0;
  white-space:nowrap; }}
button[data-baseweb="tab"] p {{ font-size:.64rem !important; }}
button[data-baseweb="tab"]:hover {{ color:{TEXT}; background:{ACCENT_SOFT}; }}
button[data-baseweb="tab"][aria-selected="true"] {{ color:{ACCENT}; text-shadow:0 0 12px {ACCENT_GLOW}; }}
div[data-baseweb="tab-highlight"] {{ background:{ACCENT} !important; box-shadow:0 0 10px {ACCENT}; height:2px; }}

/* buttons */
button[kind="primary"], button[data-testid="stBaseButton-primary"] {{ background:{ACCENT} !important; color:#000 !important;
  border:1px solid {ACCENT} !important; font-weight:700; letter-spacing:.04em; box-shadow:0 0 18px rgba(255,214,10,.28); }}
button[kind="primary"]:hover, button[data-testid="stBaseButton-primary"]:hover {{ box-shadow:0 0 26px rgba(255,214,10,.5); }}
button[data-testid="stBaseButton-secondary"] {{ border-color:{BORDER_HI} !important; }}
button[data-testid="stBaseButton-secondary"]:hover {{ border-color:{ACCENT} !important; color:{ACCENT} !important; }}

/* inputs */
div[data-baseweb="input"], div[data-baseweb="select"] > div {{ background:{SURFACE_2} !important; border-color:{BORDER_HI} !important; }}
div[data-baseweb="input"]:focus-within {{ border-color:{ACCENT} !important; box-shadow:0 0 0 1px {ACCENT}, 0 0 14px {ACCENT_GLOW}; }}

/* pills / segmented controls */
button[data-testid="stBaseButton-pills"], button[data-testid="stBaseButton-segmented_control"] {{ border-color:{BORDER_HI}; }}
button[data-testid="stBaseButton-pillsActive"], button[data-testid="stBaseButton-segmented_controlActive"] {{
  background:{ACCENT_SOFT} !important; border-color:{ACCENT} !important; color:{ACCENT} !important; }}

/* data grids and expanders */
div[data-testid="stDataFrame"] {{ border:1px solid {BORDER}; border-radius:10px; overflow:hidden; }}
details[data-testid="stExpander"] {{ border-color:{BORDER} !important; background:{SURFACE}; }}
details[data-testid="stExpander"] summary:hover {{ color:{ACCENT}; }}

/* alerts keep their meaning but lose the pastel fill */
div[data-testid="stAlert"] {{ background:{SURFACE_2}; border:1px solid {BORDER_HI}; }}

/* Action Desk signal cards */
.entry-card, .exit-card {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:12px; padding:16px; margin-bottom:12px; }}
.entry-card {{ border-left:3px solid {GAIN}; box-shadow:-6px 0 18px -10px {GAIN}; }}
.exit-card {{ border-left:3px solid {LOSS}; box-shadow:-6px 0 18px -10px {LOSS}; }}
.neutral-badge, .bull-badge, .bear-badge {{ padding:2px 8px; border-radius:99px; font-size:.7rem; font-weight:700;
  letter-spacing:.06em; background:{SURFACE_2}; border:1px solid {BORDER_HI}; color:{MUTED}; }}
.bull-badge {{ color:{GAIN}; border-color:rgba(46,229,157,.4); }}
.bear-badge {{ color:{LOSS}; border-color:rgba(255,77,109,.4); }}

/* brand mark in the sidebar */
.tx-brand {{ font-family:'{FONT_DISPLAY}', sans-serif; font-weight:800; font-size:1.45rem; letter-spacing:.14em; color:{TEXT}; }}
.tx-brand b {{ color:{ACCENT}; text-shadow:0 0 14px {ACCENT_GLOW}; font-weight:800; }}
.tx-brand-sub {{ font-size:.66rem; letter-spacing:.24em; text-transform:uppercase; color:{MUTED}; margin-top:2px; }}
.tx-kv {{ display:flex; justify-content:space-between; align-items:center; padding:6px 0; border-bottom:1px solid {BORDER};
  font-size:.8rem; color:{MUTED}; }}
.tx-kv b {{ font-family:'{FONT_MONO}', monospace; font-weight:600; font-size:.74rem; color:{ACCENT}; letter-spacing:.04em; }}
.tx-kv b.off {{ color:{LOSS}; }}
/* Overview signals strip */
.tx-kicker {{ display:flex; align-items:center; font-size:.68rem; letter-spacing:.08em; text-transform:uppercase;
  color:{MUTED}; font-weight:600; }}
.tx-sig {{ font-family:'{FONT_MONO}', monospace; font-size:1.5rem; font-weight:700; line-height:1.2;
  display:flex; align-items:baseline; gap:8px; min-width:0; }}
.tx-sig span {{ font-family:'{FONT_BODY}', sans-serif; font-size:.78rem; font-weight:500; color:{TEXT};
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; min-width:0; }}
@keyframes tx-pulse {{ 0%,100% {{ opacity:1; }} 50% {{ opacity:.35; }} }}
.tx-live {{ display:inline-block; width:7px; height:7px; border-radius:99px; background:{GAIN}; box-shadow:0 0 8px {GAIN};
  animation:tx-pulse 1.6s ease-in-out infinite; margin-right:6px; vertical-align:middle; }}
"""
