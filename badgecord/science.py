"""Discord's undocumented /science telemetry client.

The desktop client reports game sessions as a launch event plus a heartbeat every
five minutes.  Each heartbeat carries only the time since the previous one.
Sending one giant heartbeat (as older spoofers did) makes Discord credit the game
as "played" but not the hours, so this module mirrors the native 5-minute slices.
"""

from __future__ import annotations

import base64
import json
import math
import random
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Iterable, Iterator, Sequence

from .config import Config
from .games import Game


ME_URL = "https://discord.com/api/v9/users/@me"
SCIENCE_URL = "https://discord.com/api/v9/science"
PROPERTIES_URL = "https://cordapi.dolfi.es/api/v2/properties/windows"

HEARTBEAT_INTERVAL_MS = 5 * 60 * 1000
GAME_TIME_EPOCH_MS = int(datetime(2025, 12, 8, tzinfo=timezone.utc).timestamp() * 1000)
MAX_VARIETY_GAMES = 10_000

CLIENT_VERSION = "1.0.9271"
CLIENT_BUILD_NUMBER = 684317
NATIVE_BUILD_NUMBER = 99848
OS_VERSION = "10.0.26200"
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) discord/1.0.9271 Chrome/152.0.7977.169 "
    "Electron/44.11.5 Safari/537.36"
)

Report = Callable[[str], None] | None


class ScienceError(RuntimeError):
    """A request to Discord failed."""


class AuthError(ScienceError):
    """The account token was rejected."""


class CookieError(ScienceError):
    """Cloudflare rejected the request; the cookie is missing or stale."""


@dataclass(frozen=True)
class ClientSession:
    heartbeat_session: str
    launch_signature: str
    super_props: str


def _b64_json(payload: dict) -> str:
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def _normalise_cookie(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    if "=" not in value:
        return f"cf_clearance={value}"
    return value


def _local_props(config: Config) -> dict:
    return {
        "os": "Windows",
        "browser": "Discord Client",
        "release_channel": "stable",
        "client_version": CLIENT_VERSION,
        "os_version": OS_VERSION,
        "os_arch": "x64",
        "app_arch": "x64",
        "system_locale": config.locale,
        "has_client_mods": False,
        "browser_user_agent": DEFAULT_UA,
        "browser_version": "44.11.5",
        "os_sdk_version": "26200",
        "client_build_number": CLIENT_BUILD_NUMBER,
        "native_build_number": NATIVE_BUILD_NUMBER,
        "client_event_source": None,
        "client_app_state": "focused",
    }


def _build_super_props(config: Config, launch_signature: str, heartbeat_session: str) -> str:
    props: dict | None = None
    if config.use_cordapi:
        try:
            request = urllib.request.Request(
                PROPERTIES_URL,
                method="POST",
                data=b"{}",
                headers={"content-type": "application/json", "user-agent": DEFAULT_UA},
            )
            opener = _opener(config)
            with opener.open(request, timeout=min(12, config.request_timeout)) as response:
                payload = json.loads(response.read().decode("utf-8"))
                candidate = payload.get("properties")
                if isinstance(candidate, dict) and candidate:
                    props = candidate
        except Exception:
            props = None

    props = dict(props or _local_props(config))
    props["system_locale"] = config.locale
    props["client_launch_id"] = str(uuid.uuid4())
    props["launch_signature"] = launch_signature
    props["client_heartbeat_session_id"] = heartbeat_session
    props["client_app_state"] = "focused"
    # An old cached property blob can outlive its build number; the client still
    # needs a plausible version for the science endpoint.
    props.setdefault("client_version", CLIENT_VERSION)
    props.setdefault("browser_user_agent", DEFAULT_UA)
    return _b64_json(props)


def _opener(config: Config) -> urllib.request.OpenerDirector:
    handlers: list[urllib.request.BaseHandler] = []
    if config.proxy:
        handlers.append(
            urllib.request.ProxyHandler({"http": config.proxy, "https": config.proxy})
        )
    return urllib.request.build_opener(*handlers)


def new_session(config: Config) -> ClientSession:
    heartbeat = str(uuid.uuid4())
    signature = str(uuid.uuid4())
    return ClientSession(
        heartbeat_session=heartbeat,
        launch_signature=signature,
        super_props=_build_super_props(config, signature, heartbeat),
    )


@dataclass
class HttpResult:
    status: int
    headers: dict[str, str]
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


def count_session_events(duration_ms: int, heartbeat_ms: int = HEARTBEAT_INTERVAL_MS) -> int:
    if duration_ms <= 0:
        return 3
    return 2 + math.ceil(duration_ms / heartbeat_ms)


class DiscordAPI:
    def __init__(
        self,
        config: Config,
        session: ClientSession | None = None,
        on_log: Report = None,
    ) -> None:
        self.config = config
        self.session = session or new_session(config)
        self.on_log = on_log
        self.analytics_token = ""
        self.analytics_fetched_at = 0.0
        self._sequence = 0
        self._opener = _opener(config)

    # ------------------------------------------------------------------ logging
    def log(self, message: str) -> None:
        if self.on_log:
            self.on_log(message)

    # ------------------------------------------------------------------ transport
    def _headers(self) -> dict[str, str]:
        locale = self.config.locale
        headers = {
            "accept": "*/*",
            "accept-language": f"{locale},en;q=0.9",
            "authorization": self.config.token,
            "origin": "https://discord.com",
            "referer": "https://discord.com/channels/@me",
            "user-agent": DEFAULT_UA,
            "x-debug-options": "bugReporterEnabled",
            "x-discord-locale": locale,
            "x-discord-timezone": self.config.timezone,
            "x-super-properties": self.session.super_props,
        }
        cookie = _normalise_cookie(self.config.cookie)
        if cookie:
            headers["cookie"] = cookie
        return headers

    def _http(
        self,
        method: str,
        url: str,
        body: bytes | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> HttpResult:
        headers = self._headers()
        if extra_headers:
            headers.update(extra_headers)
        request = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with self._opener.open(request, timeout=self.config.request_timeout) as response:
                return HttpResult(
                    status=response.status,
                    headers={key.lower(): value for key, value in response.headers.items()},
                    body=response.read(),
                )
        except urllib.error.HTTPError as exc:
            return HttpResult(
                status=exc.code,
                headers={key.lower(): value for key, value in exc.headers.items()},
                body=exc.read(),
            )
        except Exception as exc:  # noqa: BLE001 - network failure is still a result
            return HttpResult(status=0, headers={}, body=str(exc).encode("utf-8"))

    @staticmethod
    def _retry_after(result: HttpResult) -> float:
        header = result.headers.get("retry-after")
        if header:
            try:
                return max(0.25, float(header))
            except ValueError:
                pass
        try:
            payload = json.loads(result.text)
            value = float(payload.get("retry_after", 1.0))
            return max(0.25, min(30.0, value))
        except (ValueError, json.JSONDecodeError, AttributeError):
            return 1.0

    # ------------------------------------------------------------------ identity
    def fetch_me(self, with_analytics: bool = True) -> dict:
        if not self.config.token:
            raise AuthError("Paste your Discord account token first.")

        url = ME_URL + ("?with_analytics_token=true" if with_analytics else "")
        result = self._http("GET", url)
        if result.status == 401:
            raise AuthError("Discord rejected the token (401). Copy a fresh one.")
        if result.status == 403:
            raise CookieError(
                "Discord returned 403. Your cf_clearance cookie is missing or expired."
            )
        if result.status != 200:
            snippet = result.text[:180].replace("\n", " ")
            raise ScienceError(f"Profile request failed (HTTP {result.status}) {snippet}".strip())

        try:
            profile = json.loads(result.text)
        except json.JSONDecodeError as exc:
            raise ScienceError("Discord returned a malformed profile response.") from exc

        if with_analytics:
            token = profile.get("analytics_token")
            if isinstance(token, str) and token:
                self.analytics_token = token
                self.analytics_fetched_at = time.time()
            else:
                raise ScienceError("Discord did not return an analytics_token.")
        return profile

    def ensure_analytics_token(self, force: bool = False) -> str:
        age = time.time() - self.analytics_fetched_at
        if force or not self.analytics_token or age > 12 * 3600:
            self.log("Refreshing Discord analytics token…")
            self.fetch_me(with_analytics=True)
        return self.analytics_token

    # ------------------------------------------------------------------ events
    def _next_sequence(self) -> int:
        self._sequence += 1
        return self._sequence

    def build_launch(self, game: Game, at: int) -> dict:
        properties = {
            "client_track_timestamp": at,
            "client_heartbeat_session_id": self.session.heartbeat_session,
            "event_sequence_number": self._next_sequence(),
            "game": game.name,
            "game_id": game.id,
            "verified": True,
            "elevated": False,
            "is_launcher": False,
            "game_platform": "desktop",
            "detection_method": "verified_game",
            "is_overlay_enabled": False,
            "is_overlay_game_enabled": True,
            "is_overlay_game_source": "OOP_DEFAULT_DATABASE",
            "fullscreen_type": "UNKNOWN",
            "hardware_display_count": 1,
            "overlay_method": "Disabled",
            "activity_status_enabled": True,
            "activity_status_shared_guilds": [],
            "current_user_status": "online",
            "game_detection_enabled": True,
            "executable_path": game.exe,
            "voice_channel_id": None,
            "voice_channel_type": None,
            "voice_channel_bitrate": None,
            "voice_channel_guild_id": None,
            "hidden_by_distributor": False,
            "game_metadata": None,
            "client_performance_cpu": None,
            "client_performance_memory": None,
            "cpu_core_count": None,
            "accessibility_features": 0,
            "rendered_locale": self.config.locale,
            "launch_signature": self.session.launch_signature,
            "client_rtc_state": None,
            "client_app_state": "focused",
            "client_send_timestamp": at,
        }
        if self.config.fingerprint:
            properties["executable_fingerprint"] = self.config.fingerprint
        return {"type": "launch_game", "properties": properties}

    def build_heartbeat(
        self,
        game: Game,
        duration_ms: int,
        game_session: str,
        initial: bool,
        final: bool,
        at: int,
    ) -> dict:
        return {
            "type": "running_game_heartbeat",
            "properties": {
                "client_track_timestamp": at,
                "client_heartbeat_session_id": self.session.heartbeat_session,
                "event_sequence_number": self._next_sequence(),
                "game_id": game.id,
                "game_name": game.name,
                "game_metadata": None,
                "game_executable": game.exe,
                "game_detection_enabled": True,
                "initial_heartbeat": initial,
                "final_heartbeat": final,
                "game_session_id": game_session,
                "duration_tracked_ms": int(duration_ms),
                "rtc_connection_id": None,
                "media_session_id": None,
                "discord_window_state": "focused",
                "launch_signature": self.session.launch_signature,
                "client_app_state": "focused",
                "client_send_timestamp": at,
            },
        }

    def iter_session_events(
        self,
        game: Game,
        duration_ms: int,
        start_ms: int,
        heartbeat_ms: int = HEARTBEAT_INTERVAL_MS,
    ) -> Iterator[dict]:
        """Yield a native-looking game session: launch, open heartbeat, slices."""
        duration_ms = max(0, int(duration_ms))
        heartbeat_ms = max(1000, int(heartbeat_ms))
        game_session = str(uuid.uuid4())

        yield self.build_launch(game, start_ms)
        yield self.build_heartbeat(
            game, 0, game_session, initial=True, final=False, at=start_ms
        )

        remaining = duration_ms
        at = start_ms
        if remaining == 0:
            yield self.build_heartbeat(
                game, 0, game_session, initial=False, final=True, at=start_ms
            )
            return

        while remaining > 0:
            step = min(heartbeat_ms, remaining)
            at += step
            remaining -= step
            yield self.build_heartbeat(
                game,
                step,
                game_session,
                initial=False,
                final=remaining == 0,
                at=at,
            )

    # ------------------------------------------------------------------ posting
    def post_events(self, events: Sequence[dict]) -> HttpResult:
        payload = {"token": self.analytics_token, "events": list(events)}
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        return self._http(
            "POST",
            SCIENCE_URL,
            body=body,
            extra_headers={"content-type": "application/json"},
        )

    def send_with_retry(self, events: Sequence[dict]) -> None:
        if not events:
            return
        self.ensure_analytics_token()

        refreshed = False
        last_error = ""
        for attempt in range(6):
            result = self.post_events(events)
            if result.status in (200, 204):
                return

            last_error = result.text[:200].replace("\n", " ").strip()
            if result.status in (401, 403):
                if not refreshed:
                    refreshed = True
                    self.ensure_analytics_token(force=True)
                    continue
                if result.status == 401:
                    raise AuthError("Discord rejected the token (401).")
                raise CookieError(
                    "Discord rejected the request (403). Refresh your cf_clearance cookie."
                )

            if result.status == 429:
                wait = self._retry_after(result)
                self.log(f"Rate limited, waiting {wait:.1f}s")
                time.sleep(wait)
                continue

            if result.status == 0 or result.status >= 500:
                wait = min(8.0, 0.75 * (2**attempt)) + random.uniform(0, 0.35)
                self.log(
                    f"Discord returned HTTP {result.status or 'network error'}, retrying in {wait:.1f}s"
                )
                time.sleep(wait)
                continue

            raise ScienceError(
                f"Science request failed (HTTP {result.status}) {last_error}".strip()
            )

        raise ScienceError(
            f"Science request failed after retries {last_error}".strip()
        )

    def claim_variety(
        self,
        games: Sequence[Game],
        seconds_per_game: int = 60,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> int:
        """Mark each game as played. Returns the number of games sent."""
        total = len(games)
        if total == 0:
            return 0

        duration_ms = max(1, int(seconds_per_game)) * 1000
        now = int(time.time() * 1000)
        start = max(0, now - duration_ms)

        sender = BatchSender(self, on_post=None)
        sent = 0
        for index, game in enumerate(games, 1):
            sender.add(self.iter_session_events(game, duration_ms, start))
            sent += 1
            if on_progress:
                on_progress(sent, total)
        sender.flush()
        return sent

    def claim_time(
        self,
        total_hours: float,
        games: Sequence[Game],
        heartbeat_ms: int = HEARTBEAT_INTERVAL_MS,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> tuple[int, float]:
        """Credit a total amount of hours spread over the given games.

        Returns (events_sent, effective_hours).  Sessions are laid end-to-end so
        the resulting timeline looks like a real person playing, and never starts
        before Discord began tracking Game Time (December 8, 2025).
        """
        if not games:
            raise ValueError("Pick at least one game.")
        if total_hours <= 0:
            raise ValueError("Hours must be greater than zero.")

        now = int(time.time() * 1000)
        requested_ms = int(total_hours * 3600 * 1000)
        start = max(now - requested_ms, GAME_TIME_EPOCH_MS)
        effective_ms = max(0, now - start)
        if effective_ms <= 0:
            raise ValueError("There is no valid Game Time window left to credit.")

        count = len(games)
        share = effective_ms // count
        durations = [share] * (count - 1)
        durations.append(effective_ms - share * (count - 1))
        total_events = sum(count_session_events(duration, heartbeat_ms) for duration in durations)
        posted_events = 0

        def after_post(events_in_batch: int) -> None:
            nonlocal posted_events
            posted_events += events_in_batch
            if on_progress:
                on_progress(min(posted_events, total_events), total_events)

        sender = BatchSender(self, on_post=after_post)
        cursor = start
        for game, duration in zip(games, durations):
            sender.add(self.iter_session_events(game, duration, cursor, heartbeat_ms))
            cursor += duration
        sender.flush()

        return posted_events, effective_ms / 3_600_000

    def sync_session(self) -> None:
        """Rebuild per-run client identifiers for a fresh request batch."""
        self.session = new_session(self.config)
        self._opener = _opener(self.config)
        self._sequence = 0


class BatchSender:
    def __init__(
        self,
        api: DiscordAPI,
        batch_size: int | None = None,
        delay: float | None = None,
        on_post: Callable[[int], None] | None = None,
    ) -> None:
        self.api = api
        self.batch_size = batch_size or api.config.batch_size
        self.delay = api.config.batch_delay if delay is None else delay
        self.on_post = on_post
        self._buffer: list[dict] = []
        self.posted_batches = 0

    def add(self, events: Iterable[dict]) -> None:
        for event in events:
            self._buffer.append(event)
            if len(self._buffer) >= self.batch_size:
                self.flush()

    def flush(self) -> None:
        if not self._buffer:
            return
        batch, self._buffer = self._buffer, []
        self.api.send_with_retry(batch)
        self.posted_batches += 1
        if self.on_post:
            self.on_post(len(batch))
        if self.delay:
            time.sleep(self.delay)


def max_backdate_hours(now_ms: int | None = None) -> float:
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    return max(0.0, (now - GAME_TIME_EPOCH_MS) / 3_600_000)
