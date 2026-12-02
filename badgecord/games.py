"""Fetch and cache Discord's detectable game catalogue."""

from __future__ import annotations

import json
import random
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable, Iterable

from .paths import games_cache_path


DETECTABLE_URL = "https://discord.com/api/v10/applications/detectable"
CDN_URL = "https://cdn.discordapp.com/detectables/games.json"
CACHE_TTL_SECONDS = 7 * 24 * 3600
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) discord/1.0.9271 Chrome/152.0.7977.169 "
    "Electron/44.11.5 Safari/537.36"
)


@dataclass(frozen=True)
class Game:
    id: str
    name: str
    exe: str

    @property
    def has_executable(self) -> bool:
        return bool(self.exe)


def _clean_exe(name: str) -> str:
    name = name.replace(">", "").strip()
    # Discord reports Windows paths with forward slashes; the client sends the basename.
    return name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]


def _pick_executable(entry: dict) -> str:
    executables = entry.get("executables") or []
    win32 = [item for item in executables if item.get("os") == "win32" and item.get("name")]
    if not win32:
        return ""

    preferred = next((item for item in win32 if not item.get("is_launcher")), win32[0])
    return _clean_exe(str(preferred["name"]))


def parse_games(raw: str | bytes) -> list[Game]:
    payload = json.loads(raw)
    if not isinstance(payload, list):
        raise ValueError("Discord's game list was not an array")

    games: list[Game] = []
    seen: set[str] = set()
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        game_id = str(entry.get("id", ""))
        name = str(entry.get("name", "")).strip()
        if not game_id.isdigit() or not name or game_id in seen:
            continue
        exe = _pick_executable(entry)
        if not exe:
            continue
        seen.add(game_id)
        games.append(Game(game_id, name, exe))

    games.sort(key=lambda game: game.name.casefold())
    return games


def _download(url: str, timeout: int = 45) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def load_games(
    force: bool = False,
    on_status: Callable[[str], None] | None = None,
) -> list[Game]:
    """Load the game catalogue from cache, downloading it when stale or missing."""
    cache = games_cache_path()
    status = on_status or (lambda _message: None)

    if not force and cache.exists():
        try:
            age = time.time() - cache.stat().st_mtime
            if age < CACHE_TTL_SECONDS:
                games = parse_games(cache.read_bytes())
                if games:
                    status(f"Loaded {len(games):,} games from cache")
                    return games
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    status("Downloading Discord's detectable game list…")
    errors: list[str] = []
    for url in (DETECTABLE_URL, CDN_URL):
        try:
            raw = _download(url)
            games = parse_games(raw)
            if not games:
                raise ValueError("empty game list")
            try:
                cache.write_bytes(raw)
            except OSError:
                pass
            status(f"Loaded {len(games):,} games")
            return games
        except Exception as exc:  # noqa: BLE001 - report the last useful error
            errors.append(f"{url}: {exc}")

    # Last resort: stale cache.
    if cache.exists():
        try:
            games = parse_games(cache.read_bytes())
            if games:
                status(f"Using stale cache ({len(games):,} games)")
                return games
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    raise RuntimeError("Could not load Discord's game list. " + " | ".join(errors))


def pick_games(games: Iterable[Game], count: int) -> list[Game]:
    pool = list(games)
    count = max(0, min(count, len(pool)))
    return random.sample(pool, count) if count else []


def find_games(games: Iterable[Game], query: str, limit: int = 8) -> list[Game]:
    """Return exact name matches first, then substring matches."""
    needle = query.strip().casefold()
    if not needle:
        return []
    pool = list(games)
    exact = [game for game in pool if game.name.casefold() == needle]
    partial = [game for game in pool if needle in game.name.casefold() and game not in exact]
    return (exact + partial)[:limit]


def preview_games(games: Iterable[Game], count: int = 6) -> list[str]:
    return [game.name for game in pick_games(games, min(count, 6))]
