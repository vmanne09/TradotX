"""Bot Logs: live agent grid. One card per trading agent with its state and its single best setup right now.

Reads the agent_status table the bot writes each cycle (agents.py). The card refreshes every few seconds on its
own (a fragment), so the rest of the page doesn't rerun.
"""
import html
from datetime import datetime

import streamlit as st

import agents
import theme
import tips
from portfolio_view import _bot_status

REFRESH_SEC = 5
TONES = {"good": theme.GAIN, "info": theme.INFO, "warn": theme.WARN, "bad": theme.LOSS, "neutral": theme.MUTED}

CSS = f"""<style>
.tx-agents {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(260px, 1fr)); gap:12px; margin-top:8px; }}
.tx-agent {{ position:relative; display:flex; flex-direction:column; gap:6px; padding:14px 16px 12px;
  background:{theme.SURFACE}; border:1px solid {theme.BORDER}; border-left:3px solid var(--tone); border-radius:12px;
  min-height:188px; }}
.tx-agent.stale {{ opacity:.55; }}
.tx-agent-head {{ display:flex; align-items:center; justify-content:space-between; gap:8px; }}
.tx-agent-name {{ display:flex; align-items:center; font-family:'{theme.FONT_DISPLAY}', sans-serif; font-size:.78rem;
  font-weight:700; letter-spacing:.09em; text-transform:uppercase; color:{theme.TEXT}; }}
.tx-agent-pill {{ display:inline-flex; align-items:center; gap:6px; padding:2px 9px; border-radius:99px; font-size:.72rem;
  color:var(--tone); border:1px solid var(--tone); white-space:nowrap; }}
.tx-agent-pill i {{ width:7px; height:7px; border-radius:99px; background:var(--tone); }}
.tx-agent.live .tx-agent-pill i {{ animation:tx-pulse 1.6s ease-in-out infinite; }}
@keyframes tx-pulse {{ 0%,100% {{ box-shadow:0 0 0 0 var(--tone); opacity:1; }}
  50% {{ box-shadow:0 0 0 5px transparent; opacity:.6; }} }}
.tx-agent-kicker {{ font-size:.66rem; letter-spacing:.12em; text-transform:uppercase; color:{theme.MUTED}; }}
.tx-agent-tkr {{ font-family:'{theme.FONT_MONO}', monospace; font-size:1.55rem; font-weight:700; color:{theme.ACCENT};
  letter-spacing:.04em; line-height:1.1; }}
.tx-agent-none {{ font-size:.9rem; color:{theme.MUTED}; padding:6px 0; }}
.tx-agent-setup {{ font-size:.82rem; color:{theme.TEXT}; }}
.tx-agent-metric {{ font-family:'{theme.FONT_MONO}', monospace; font-size:.76rem; color:{theme.MUTED}; }}
.tx-agent-detail {{ font-size:.76rem; color:{theme.MUTED}; margin-top:auto; padding-top:8px;
  border-top:1px solid {theme.BORDER}; }}
.tx-agent-foot {{ display:flex; justify-content:space-between; font-size:.68rem; color:{theme.MUTED}; }}
.tx-mgr {{ display:flex; flex-wrap:wrap; align-items:center; gap:6px 18px; font-size:.82rem; color:{theme.MUTED}; }}
.tx-mgr b {{ color:{theme.TEXT}; font-weight:600; }}
</style>"""

GRID_TIP = (
    "Every trading agent the bot runs, live. Each card shows what the agent is doing and the **one** stock it "
    "likes most right now, with how it found it.\n"
    "**Setup found:** its #1 pick passes all its rules. **Scanning:** looking, nothing yet. **Holding:** it owns "
    "its picks and is managing them. **Waiting:** outside its trading hours. **Paused:** a safety rule stopped new "
    "buys (the reason is underneath). **Off:** turned off in settings.\n"
    "A pick isn't an order: the agent still has to pass the account limits, and buys only in its own time window. "
    "Cards fade if the bot stops reporting.")
MGR_TIP = (
    "**Entries:** whether the account-wide weekly safety limits allow new buys. **Risk mode:** how strict the buy "
    "rules are right now (stricter after losses). **Market stress:** pauses Swing buys when the whole market is "
    "shaky.")


def _ago(sec) -> str:
    if sec is None:
        return "never"
    sec = int(sec)
    return f"{sec}s ago" if sec < 90 else f"{sec // 60} min ago" if sec < 5400 else f"{sec // 3600} h ago"


def _card(a: dict) -> str:
    label, tone = agents.STATES.get(a["state"], (a["state"].title(), "neutral"))
    if a["stale"]:
        label, tone = "No report", "neutral"
    e = html.escape
    pick = (f'<div class="tx-agent-kicker">Top pick</div><div class="tx-agent-tkr">{e(a["symbol"])}</div>'
            f'<div class="tx-agent-setup">{e(a["setup"] or "")}</div>'
            f'<div class="tx-agent-metric">{e(a["metric"] or "")}</div>'
            if a.get("symbol") else '<div class="tx-agent-kicker">Top pick</div>'
                                    '<div class="tx-agent-none">No setup right now</div>')
    live = a["state"] in ("ready", "hunting") and not a["stale"]
    holding = f"{a['holding']} held" if a.get("holding") else ""
    return (f'<div class="tx-agent{" live" if live else ""}{" stale" if a["stale"] else ""}" '
            f'style="--tone:{TONES[tone]}"><div class="tx-agent-head"><span class="tx-agent-name">{e(a["name"])}'
            f'{tips.tip("**How it finds setups:** " + a["how"], "l")}</span>'
            f'<span class="tx-agent-pill"><i></i>{e(label)}</span></div>{pick}'
            f'<div class="tx-agent-detail">{e(a["detail"] or "")}</div>'
            f'<div class="tx-agent-foot"><span>updated {_ago(a["age"])}</span><span>{holding}</span></div></div>')


def _manager(rows: list[dict]) -> str:
    ex = agents.manager()
    active = sum(1 for a in rows if not a["stale"] and a["state"] in ("ready", "hunting", "holding"))
    setups = sum(1 for a in rows if not a["stale"] and a.get("symbol"))
    parts = [_bot_status(), f"<span><b>{active}</b> of {len(rows)} agents active</span>",
             f"<span><b>{setups}</b> with a top pick</span>"]
    if ex is not None:
        parts += [f"<span>Entries <b style='color:{theme.GAIN if ex.get('entries_open') else theme.WARN}'>"
                  f"{'open' if ex.get('entries_open') else 'paused'}</b></span>",
                  f"<span>Risk mode <b>{html.escape(str(ex.get('risk_mode', '—')))}</b></span>"]
        if ex.get("stressed"):
            parts.append(f"<span style='color:{theme.WARN}'>Market stress</span>")
    return f'<div class="tx-mgr">{"".join(parts)}{tips.tip(MGR_TIP, "l")}</div>'


def render():
    st.markdown(CSS, unsafe_allow_html=True)

    @st.fragment(run_every=REFRESH_SEC)
    def live():
        with st.container(border=True):
            rows = agents.snapshot()
            st.markdown(f'<div class="tx-card-title" style="display:flex;align-items:center">Agent grid · live'
                        f'{tips.tip(GRID_TIP, "l")}</div><div class="tx-card-note">Each agent\'s state and its #1 '
                        f'setup right now · refreshes every {REFRESH_SEC}s · '
                        f'{datetime.now():%H:%M:%S}</div>' + _manager(rows)
                        + '<div class="tx-agents">' + "".join(_card(a) for a in rows) + "</div>",
                        unsafe_allow_html=True)

    live()
