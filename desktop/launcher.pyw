"""TradotX desktop launcher (run with pythonw: no console window).

1. Makes sure the trading bot is running in the background (it keeps running after
   the window closes; its own single-instance lock prevents a second copy).
2. Starts the dashboard server if it isn't already up.
3. Opens the dashboard in its own app window (Microsoft Edge app mode, separate profile).
4. When the window closes, stops the dashboard server it started, to save resources.
   The bot is left running.
"""
import os
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
PYTHONW = ROOT / ".venv" / "Scripts" / "pythonw.exe"
sys.path.insert(0, str(ROOT))
import paths  # noqa: E402  (runtime data lives outside OneDrive)

LOGS = paths.LOGS
LOG_MAX_BYTES = 5_000_000
DASH_PORT = 8501
BOT_LOCK_PORT = int(os.getenv("TRADOTX_BOT_LOCK_PORT", "47650"))
EDGE_PATHS = [
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
]
BACKGROUND = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def bot_running() -> bool:
    """The bot holds BOT_LOCK_PORT bound (not listening); if we can't bind it, the bot is up."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", BOT_LOCK_PORT))
        except OSError:
            return True
    return False


def log_file(name: str):
    LOGS.mkdir(parents=True, exist_ok=True)
    path = LOGS / name
    if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
        os.replace(path, str(path) + ".1")  # keep one previous file
    return open(path, "a", encoding="utf-8")


def ensure_bot():
    if bot_running():
        return
    subprocess.Popen([str(PYTHONW), "main.py"], cwd=ROOT, creationflags=BACKGROUND, close_fds=True)


def start_dashboard():
    if port_in_use(DASH_PORT):
        return None
    out = log_file("dashboard.log")
    return subprocess.Popen(
        [str(PYTHONW), "-m", "streamlit", "run", "dashboard.py", "--server.port", str(DASH_PORT),
         "--server.headless", "true"],
        cwd=ROOT, stdout=out, stderr=out, creationflags=subprocess.CREATE_NO_WINDOW)


def open_window():
    edge = next((p for p in EDGE_PATHS if p.exists()), None)
    url = f"http://localhost:{DASH_PORT}"
    splash = (Path(__file__).with_name("splash.html").as_uri()) + "?u=" + quote(url, safe="")
    if edge is None:
        import webbrowser
        webbrowser.open(url)
        return None
    profile = Path(os.environ.get("LOCALAPPDATA", ROOT)) / "TradotX" / "edge-profile"
    return subprocess.Popen([
        str(edge), f"--app={splash}", f"--user-data-dir={profile}", "--window-size=1440,960",
        "--no-first-run", "--no-default-browser-check", "--allow-file-access-from-files",
    ])


def main():
    os.chdir(ROOT)
    ensure_bot()
    dashboard = start_dashboard()
    window = open_window()
    if window is not None:
        window.wait()  # returns when the app window is closed
    if dashboard is not None:
        dashboard.terminate()


if __name__ == "__main__":
    sys.exit(main())
