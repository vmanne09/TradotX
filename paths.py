"""Where TradotX keeps runtime data (database, logs, market-data cache).

The repo lives on the OneDrive-synced Desktop. A SQLite file written every few seconds and a
several-hundred-MB parquet cache don't belong in a synced folder: OneDrive re-uploads them constantly
and can lock the database mid-write. On Windows they live in %USERPROFILE%\\.tradotx instead;
elsewhere (Docker, Linux) next to the code. Override with TRADOTX_DATA_DIR.
"""
import os
from pathlib import Path

REPO = Path(__file__).resolve().parent


def _home() -> Path | None:
    """The user's profile folder, asked from Windows directly so it works even when a process (e.g. the
    Task Scheduler auto-start) starts without the usual environment variables."""
    try:
        import ctypes
        from ctypes import wintypes
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0028, None, 0, buf) == 0:  # CSIDL_PROFILE
            return Path(buf.value)
    except Exception:
        pass
    home = Path(os.path.expanduser("~"))
    return home if home.exists() else None


def _data_dir() -> Path:
    # Not AppData: processes launched from packaged Windows apps (e.g. a terminal inside an MSIX app)
    # get AppData writes silently redirected to a private copy, so two launchers would see two different
    # databases. The profile root is neither redirected nor synced by OneDrive.
    if os.getenv("TRADOTX_DATA_DIR"):
        return Path(os.environ["TRADOTX_DATA_DIR"]).expanduser()
    if os.name == "nt":
        home = _home()
        if home is not None:
            return home / ".tradotx"
    return REPO


DATA_DIR = _data_dir()
LOGS = DATA_DIR / "logs"
CACHE = DATA_DIR / "data_cache"


def db_path() -> str:
    """TRADOTX_DB_NAME if absolute; a relative name (e.g. 'tradotx.db') is placed in DATA_DIR."""
    name = Path(os.getenv("TRADOTX_DB_NAME", "tradotx.db")).expanduser()
    return str(name if name.is_absolute() else DATA_DIR / name)


def ensure() -> None:
    for d in (DATA_DIR, LOGS, CACHE):
        d.mkdir(parents=True, exist_ok=True)


ensure()
