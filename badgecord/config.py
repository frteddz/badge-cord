"""Persistent configuration for badgecord."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from typing import Any

from .paths import config_path


@dataclass
class Config:
    token: str = ""
    cookie: str = ""
    fingerprint: str = ""
    locale: str = "en-US"
    timezone: str = "UTC"

    # networking / pacing
    use_cordapi: bool = True
    batch_size: int = 100
    batch_delay: float = 0.4
    request_timeout: int = 25
    proxy: str = ""

    # last used UI values
    last_tab: str = "overview"
    last_hours: str = "1000"
    last_time_games: str = "1"
    last_time_game: str = ""
    last_variety_count: str = "100"
    last_variety_games: str = ""
    last_variety_seconds: str = "60"

    @classmethod
    def load(cls) -> "Config":
        path = config_path()
        if not path.exists():
            return cls()

        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()

        known = {field.name for field in fields(cls)}
        values: dict[str, Any] = {key: value for key, value in raw.items() if key in known}
        config = cls(**values)
        config.normalise()
        return config

    def normalise(self) -> None:
        self.token = self.token.strip().removeprefix("Bearer ").strip()
        self.cookie = self.cookie.strip()
        self.fingerprint = self.fingerprint.strip()
        self.locale = self.locale.strip() or "en-US"
        self.timezone = self.timezone.strip() or "UTC"
        self.batch_size = max(10, min(200, int(self.batch_size or 100)))
        self.batch_delay = max(0.0, min(10.0, float(self.batch_delay or 0.0)))
        self.request_timeout = max(5, min(120, int(self.request_timeout or 25)))

    def save(self) -> None:
        self.normalise()
        path = config_path()
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    def clone(self) -> "Config":
        return Config(**asdict(self))
