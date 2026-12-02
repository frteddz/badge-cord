"""Platform-aware application data paths."""

from __future__ import annotations

import os
import sys
from pathlib import Path


APP_NAME = "BadgeCord"


def data_dir() -> Path:
    """Return the per-user data directory, creating it if needed."""
    if sys.platform == "win32":
        root = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))

    directory = root / APP_NAME
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def config_path() -> Path:
    return data_dir() / "config.json"


def games_cache_path() -> Path:
    return data_dir() / "games.json"


def log_path() -> Path:
    return data_dir() / "badgecord.log"
