"""CustomTkinter interface for badgecord."""

from __future__ import annotations

import io
import math
import queue
import threading
import time
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

import cairosvg
import customtkinter as ctk
import requests
from lucide.utils import get_icon
from PIL import Image, ImageDraw, ImageOps

from .autodetect import find_tokens
from .config import Config
from .fingerprint import generate_fingerprint
from .games import Game, find_games, load_games, pick_games
from .paths import data_dir, log_path
from .rpc import set_presence
from .science import (
    DiscordAPI,
    GAME_TIME_EPOCH_MS,
    HEARTBEAT_INTERVAL_MS,
    max_backdate_hours,
)


# --------------------------------------------------------------------- palette
BG = "#313338"
SIDEBAR = "#1E1F22"
CARD = "#2B2D31"
CARD_ALT = "#232428"
FIELD = "#1E1F22"
BORDER = "#3F4147"
TEXT = "#F2F3F5"
MUTED = "#B5BAC1"
FAINT = "#949BA4"
ACCENT = "#5865F2"
ACCENT_HOVER = "#4752C4"
ACCENT_SOFT = "#3C427A"
SECONDARY = "#4E5058"
SECONDARY_HOVER = "#5A5D66"
SELECTED = "#35373C"
GREEN = "#23A55A"
YELLOW = "#F0B232"
RED = "#F23F43"
VARIETY = "#949CF7"
VARIETY_HOVER = "#7A82F5"

FONT_FAMILY = "Segoe UI"
if __import__("sys").platform == "darwin":
    FONT_FAMILY = "SF Pro Display"
elif __import__("sys").platform.startswith("linux"):
    FONT_FAMILY = "Inter"


def font(size: int, weight: str = "normal") -> ctk.CTkFont:
    return ctk.CTkFont(family=FONT_FAMILY, size=size, weight=weight)


_icon_cache: dict[tuple[str, str, int], ctk.CTkImage] = {}


def icon_image(name: str, color: str, size: int = 18) -> ctk.CTkImage:
    """Render a lucide icon to a tinted CTkImage, cached per name/color/size."""
    key = (name, color, size)
    if key not in _icon_cache:
        svg = get_icon(name).replace("currentColor", color)
        raw = cairosvg.svg2png(bytestring=svg.encode("utf-8"), output_width=size, output_height=size)
        pil = Image.open(io.BytesIO(raw))
        _icon_cache[key] = ctk.CTkImage(light_image=pil, dark_image=pil, size=(size, size))
    return _icon_cache[key]


def avatar_image(url: str, size: int) -> ctk.CTkImage | None:
    """Download an avatar and crop it to a real circle with an alpha mask."""
    try:
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        image = Image.open(io.BytesIO(response.content)).convert("RGBA")
        image = ImageOps.fit(image, (size, size), method=Image.LANCZOS)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size, size), fill=255)
        image.putalpha(mask)
        return ctk.CTkImage(image, size=(size, size))
    except Exception:
        return None


def fmt_int(value: float) -> str:
    return f"{value:,.0f}"


# --------------------------------------------------------------------- panels
class Page(ctk.CTkScrollableFrame):
    def __init__(self, master, app: "BadgeCordApp", key: str) -> None:
        super().__init__(
            master,
            fg_color=BG,
            corner_radius=0,
            scrollbar_button_color=BORDER,
            scrollbar_button_hover_color=FAINT,
        )
        self.app = app
        self.key = key
        self.progress_bar: ctk.CTkProgressBar | None = None
        self.status_label: ctk.CTkLabel | None = None
        self.start_button: ctk.CTkButton | None = None
        self.extra_buttons: list[ctk.CTkButton] = []

    def header(self, title: str, subtitle: str) -> None:
        ctk.CTkLabel(
            self, text=title, font=font(26, "bold"), text_color=TEXT, anchor="w"
        ).pack(fill="x", padx=24, pady=(24, 0))
        ctk.CTkLabel(
            self, text=subtitle, font=font(12), text_color=MUTED, anchor="w", justify="left"
        ).pack(fill="x", padx=24, pady=(4, 18))

    def card(self, **kwargs) -> ctk.CTkFrame:
        options = {
            "fg_color": CARD,
            "corner_radius": 6,
        }
        options.update(kwargs)
        return ctk.CTkFrame(self, **options)

    def make_progress(self, parent) -> None:
        self.progress_bar = ctk.CTkProgressBar(
            parent,
            height=6,
            corner_radius=3,
            progress_color=ACCENT,
            fg_color=FIELD,
        )
        self.progress_bar.set(0)

    def set_progress(self, value: float, text: str) -> None:
        if self.progress_bar is not None:
            self.progress_bar.set(max(0.0, min(1.0, value / 100.0)))
        if self.status_label is not None:
            self.status_label.configure(text=text)

    def set_running(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        if self.start_button is not None:
            self.start_button.configure(state=state)
        for button in self.extra_buttons:
            button.configure(state=state)

    def on_show(self) -> None:
        pass


class OverviewPage(Page):
    def __init__(self, master, app):
        super().__init__(master, app, "overview")
        self.header(
            "Overview",
            "Game Time and Game Variety telemetry, sent the way Discord expects it.",
        )

        badges = ctk.CTkFrame(self, fg_color="transparent")
        badges.pack(fill="x", padx=24, pady=(0, 12))
        badges.grid_columnconfigure((0, 1), weight=1)

        self._badge_card(
            badges,
            column=0,
            icon="clock",
            title="Game Time",
            description="Total hours across every detectable desktop game.",
            action="Add hours",
            command=lambda: app.show_tab("time"),
            accent=ACCENT,
        )
        self._badge_card(
            badges,
            column=1,
            icon="layout-grid",
            title="Game Variety",
            description="Unique games Discord recognises as played.",
            action="Add games",
            command=lambda: app.show_tab("variety"),
            accent=VARIETY,
        )

        status = self.card()
        status.pack(fill="x", padx=24, pady=(0, 12))
        status.grid_columnconfigure(1, weight=1)
        self.overview_avatar = ctk.CTkLabel(
            status,
            text="",
            image=icon_image("user", MUTED, 20),
            width=40,
            height=40,
            fg_color=SECONDARY,
            corner_radius=20,
        )
        self.overview_avatar.grid(row=0, column=0, rowspan=2, padx=(16, 12), pady=12, sticky="w")
        self.connection_label = ctk.CTkLabel(
            status,
            text="Not connected",
            font=font(14, "bold"),
            text_color=TEXT,
            anchor="w",
        )
        self.connection_label.grid(row=0, column=1, sticky="w", pady=(14, 0))
        self.connection_meta = ctk.CTkLabel(
            status,
            text="Add your account token in Settings to get started.",
            font=font(11),
            text_color=MUTED,
            anchor="w",
        )
        self.connection_meta.grid(row=1, column=1, sticky="w", pady=(2, 14))
        ctk.CTkButton(
            status,
            text="Settings",
            font=font(11, "bold"),
            width=86,
            height=32,
            corner_radius=6,
            fg_color=SECONDARY,
            hover_color=SECONDARY_HOVER,
            text_color=TEXT,
            command=lambda: app.show_tab("settings"),
        ).grid(row=0, column=2, rowspan=2, padx=16, pady=14)

        note = self.card(fg_color=CARD_ALT)
        note.pack(fill="x", padx=24, pady=(0, 24))
        note.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            note, text="", image=icon_image("info", YELLOW, 16)
        ).grid(row=0, column=0, padx=(16, 8), pady=(14, 0), sticky="nw")
        ctk.CTkLabel(
            note,
            text="Before you start",
            font=font(12, "bold"),
            text_color=YELLOW,
            anchor="w",
        ).grid(row=0, column=1, sticky="w", pady=(14, 0))
        ctk.CTkLabel(
            note,
            text=(
                "Turn on  User Settings → Data & Privacy → Use data to personalize my Discord experience. "
                "Badge progress syncs on Discord's daily analytics cycle, usually within 24–48 hours. "
                "Game Time only counts play from December 8, 2025 onward."
            ),
            font=font(11),
            text_color=MUTED,
            anchor="w",
            justify="left",
            wraplength=420,
        ).grid(row=1, column=1, sticky="w", pady=(4, 14))

    def _badge_card(self, parent, column, icon, title, description, action, command, accent):
        card = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=6)
        card.grid(row=0, column=column, sticky="nsew", padx=(0, 6) if column == 0 else (6, 0))
        icon_box = ctk.CTkLabel(
            card, text="", image=icon_image(icon, accent, 20), width=36, height=36,
            fg_color=CARD_ALT, corner_radius=6,
        )
        icon_box.grid(row=0, column=0, padx=(16, 10), pady=(16, 0), sticky="w")
        ctk.CTkLabel(
            card, text=title, font=font(14, "bold"), text_color=TEXT, anchor="w"
        ).grid(row=0, column=1, sticky="w", pady=(16, 0))
        ctk.CTkLabel(
            card,
            text=description,
            font=font(11),
            text_color=MUTED,
            anchor="w",
            justify="left",
            wraplength=230,
        ).grid(row=1, column=0, columnspan=2, sticky="w", padx=16, pady=(10, 12))
        hover = ACCENT_HOVER if accent == ACCENT else VARIETY_HOVER
        ctk.CTkButton(
            card,
            text=action,
            font=font(11, "bold"),
            height=32,
            width=110,
            corner_radius=6,
            fg_color=accent,
            hover_color=hover,
            command=command,
        ).grid(row=2, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 16))

    def set_account(self, profile: dict | None) -> None:
        if not profile:
            self.connection_label.configure(text="Not connected", text_color=TEXT)
            self.connection_meta.configure(
                text="Add your account token in Settings to get started."
            )
            return
        name = profile.get("global_name") or profile.get("username") or "Discord user"
        user_id = profile.get("id") or "unknown"
        avatar_id = profile.get("avatar")
        discriminator = profile.get("discriminator", "0")
        
        # Build avatar URL
        if avatar_id:
            ext = "gif" if avatar_id.startswith("a_") else "png"
            avatar_url = f"https://cdn.discordapp.com/avatars/{user_id}/{avatar_id}.{ext}"
        else:
            # Default avatar based on discriminator
            default_avatar = int(discriminator) % 5 if discriminator != "0" else 0
            avatar_url = f"https://cdn.discordapp.com/embed/avatars/{default_avatar}.png"
        
        self.connection_label.configure(text=f"Connected as {name}", text_color=GREEN)
        self.connection_meta.configure(text=f"Account ID {user_id} · ready to send telemetry")
        
        # Update sidebar account display
        self.app.sidebar_name.configure(text=name)
        self.app.sidebar_meta.configure(text=f"ID: {user_id}")
        
        # Update overview page avatar
        def update_overview_avatar():
            photo = avatar_image(avatar_url, 40)
            if photo:
                self.app.after(0, lambda: self.overview_avatar.configure(image=photo, text="", fg_color="transparent"))
        
        threading.Thread(target=update_overview_avatar, daemon=True).start()
        
        # Update sidebar avatar
        self.app.update_avatar(avatar_url)


class TimePage(Page):
    def __init__(self, master, app):
        super().__init__(master, app, "time")
        self.header(
            "Game Time",
            "Credit total hours across one or more games. Sessions are sent as native 5-minute slices.",
        )

        self.limit_label = ctk.CTkLabel(
            self, text="", font=font(11), text_color=FAINT, anchor="w"
        )
        self.limit_label.pack(fill="x", padx=24, pady=(0, 10))
        self.refresh_limit()

        form = self.card()
        form.pack(fill="x", padx=24, pady=(0, 12))

        top = ctk.CTkFrame(form, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(18, 0))
        top.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(top, text="Hours to add", font=font(12, "bold"), text_color=TEXT).grid(
            row=0, column=0, sticky="w"
        )
        self.hours_var = ctk.StringVar(value=app.cfg.last_hours or "1000")
        self.hours_entry = ctk.CTkEntry(
            top,
            textvariable=self.hours_var,
            width=130,
            height=36,
            corner_radius=6,
            fg_color=FIELD,
            border_color=BORDER,
            font=font(14, "bold"),
        )
        self.hours_entry.grid(row=0, column=2, sticky="e")
        self.hours_slider = ctk.CTkSlider(
            top,
            from_=1,
            to=10_000,
            number_of_steps=1000,
            progress_color=ACCENT,
            button_color=ACCENT,
            button_hover_color=ACCENT_HOVER,
            fg_color=FIELD,
            command=self._slider_changed,
        )
        self.hours_slider.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        self.hours_slider.set(min(10_000, _to_float(self.hours_var.get(), 1000)))
        self.hours_var.trace_add("write", lambda *_: self._update_summary())

        presets = ctk.CTkFrame(form, fg_color="transparent")
        presets.pack(fill="x", padx=20, pady=(12, 0))
        for hours in (100, 500, 1000, 2500, 5000, 9999):
            ctk.CTkButton(
                presets,
                text=f"{hours:,}h",
                font=font(11),
                width=64,
                height=26,
                corner_radius=6,
                fg_color=SECONDARY,
                hover_color=SECONDARY_HOVER,
                text_color=TEXT,
                command=lambda value=hours: self._set_hours(value),
            ).pack(side="left", padx=(0, 6))

        divider = ctk.CTkFrame(form, height=1, fg_color=BORDER)
        divider.pack(fill="x", padx=20, pady=(16, 0))

        bottom = ctk.CTkFrame(form, fg_color="transparent")
        bottom.pack(fill="x", padx=20, pady=(14, 16))
        bottom.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            bottom, text="Spread across games", font=font(12, "bold"), text_color=TEXT
        ).grid(row=0, column=0, sticky="w")
        self.games_var = ctk.StringVar(value=app.cfg.last_time_games or "1")
        self.games_entry = ctk.CTkEntry(
            bottom,
            textvariable=self.games_var,
            width=84,
            height=34,
            corner_radius=6,
            fg_color=FIELD,
            border_color=BORDER,
            font=font(12, "bold"),
        )
        self.games_entry.grid(row=0, column=1, sticky="e")
        self.games_var.trace_add("write", lambda *_: self._update_summary())

        specific = ctk.CTkFrame(form, fg_color="transparent")
        specific.pack(fill="x", padx=20, pady=(10, 0))
        specific.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            specific, text="Specific game", font=font(11, "bold"), text_color=MUTED, anchor="w"
        ).grid(row=0, column=0, sticky="w")
        self.game_var = ctk.StringVar(value=app.cfg.last_time_game)
        ctk.CTkEntry(
            specific,
            textvariable=self.game_var,
            height=32,
            corner_radius=6,
            fg_color=FIELD,
            border_color=BORDER,
            font=font(11),
            placeholder_text="e.g. Fallout 4, leave blank for random",
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        self.game_match_label = ctk.CTkLabel(
            specific, text="", font=font(10), text_color=FAINT, anchor="w"
        )
        self.game_match_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(3, 0))
        self.game_var.trace_add("write", lambda *_: self._update_game_match())
        self._update_game_match()

        self.summary_label = ctk.CTkLabel(
            form,
            text="",
            font=font(11),
            text_color=FAINT,
            anchor="w",
            justify="left",
        )
        self.summary_label.pack(fill="x", padx=20, pady=(0, 14))

        self.start_button = ctk.CTkButton(
            self,
            text="Start Game Time claim",
            font=font(12, "bold"),
            height=40,
            corner_radius=6,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            command=app.start_time_claim,
        )
        self.start_button.pack(fill="x", padx=24, pady=(0, 12))

        progress = self.card()
        progress.pack(fill="x", padx=24, pady=(0, 24))
        self.make_progress(progress)
        self.progress_bar.pack(fill="x", padx=20, pady=(16, 6))
        self.status_label = ctk.CTkLabel(
            progress,
            text="Idle. Nothing has been sent yet.",
            font=font(11),
            text_color=MUTED,
            anchor="w",
        )
        self.status_label.pack(fill="x", padx=20, pady=(0, 14))

        self._update_summary()

    def refresh_limit(self) -> None:
        self.limit_label.configure(
            text=(
                f"Valid backdate window: {max_backdate_hours():,.0f} hours "
                "(Discord only counts Game Time from Dec 8, 2025)."
            )
        )

    def on_show(self) -> None:
        self.refresh_limit()

    def _slider_changed(self, value: float) -> None:
        self.hours_var.set(fmt_int(value))

    def _set_hours(self, value: int) -> None:
        self.hours_var.set(str(value))
        self.hours_slider.set(min(10_000, value))

    def _update_summary(self) -> None:
        hours = _to_float(self.hours_var.get(), 0)
        games = max(1, _to_int(self.games_var.get(), 1))
        events = int(hours * 12) + games * 2
        requests = max(1, math.ceil(events / max(1, self.app.cfg.batch_size)))
        seconds = requests * (self.app.cfg.batch_delay + 0.35)
        effective = min(hours, max_backdate_hours())
        warning = ""
        if hours > max_backdate_hours():
            warning = (
                f"  ·  only {effective:,.0f}h fits in the valid window; "
                "Discord ignores anything before Dec 8, 2025."
            )
        self.summary_label.configure(
            text=(
                f"≈ {fmt_int(events)} events in {fmt_int(requests)} requests "
                f"(~{seconds:.0f}s on the wire).{warning}"
            )
        )

    def _update_game_match(self) -> None:
        query = self.game_var.get().strip()
        if not query:
            self.game_match_label.configure(text="Random games from the catalogue.")
            return
        matches = find_games(self.app.games, query, limit=3)
        if not matches:
            self.game_match_label.configure(text="No match yet, random games will be used.", text_color=YELLOW)
            return
        names = ", ".join(game.name for game in matches)
        self.game_match_label.configure(text=f"Match: {names}", text_color=GREEN)

    def values(self) -> tuple[float, int, Game | None]:
        hours = _to_float(self.hours_var.get(), 0)
        game_count = _to_int(self.games_var.get(), 1)
        if hours <= 0:
            raise ValueError("Enter a number of hours greater than zero.")
        if game_count < 1:
            raise ValueError("Spread across at least one game.")
        query = self.game_var.get().strip()
        picks = find_games(self.app.games, query, limit=1) if query else []
        if query and not picks:
            raise ValueError(f"No detectable game matches '{query}'. Check the name or clear the field.")
        return hours, game_count, picks[0] if picks else None


class VarietyPage(Page):
    def __init__(self, master, app):
        super().__init__(master, app, "variety")
        self.header(
            "Game Variety",
            "Mark unique, Discord-verified games as played. Each game gets a short native session.",
        )

        form = self.card()
        form.pack(fill="x", padx=24, pady=(0, 12))

        top = ctk.CTkFrame(form, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(18, 0))
        top.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(top, text="Games to add", font=font(12, "bold"), text_color=TEXT).grid(
            row=0, column=0, sticky="w"
        )
        self.count_var = ctk.StringVar(value=app.cfg.last_variety_count or "100")
        self.count_entry = ctk.CTkEntry(
            top,
            textvariable=self.count_var,
            width=130,
            height=36,
            corner_radius=6,
            fg_color=FIELD,
            border_color=BORDER,
            font=font(14, "bold"),
        )
        self.count_entry.grid(row=0, column=2, sticky="e")
        self.count_slider = ctk.CTkSlider(
            top,
            from_=1,
            to=10_000,
            number_of_steps=1000,
            progress_color=VARIETY,
            button_color=VARIETY,
            button_hover_color=VARIETY_HOVER,
            fg_color=FIELD,
            command=self._slider_changed,
        )
        self.count_slider.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        self.count_slider.set(min(10_000, _to_int(self.count_var.get(), 100)))
        self.count_var.trace_add("write", lambda *_: self._update_summary())

        presets = ctk.CTkFrame(form, fg_color="transparent")
        presets.pack(fill="x", padx=20, pady=(12, 0))
        for count in (50, 100, 250, 500, 1000, 2500):
            ctk.CTkButton(
                presets,
                text=f"{count:,}",
                font=font(11),
                width=58,
                height=26,
                corner_radius=6,
                fg_color=SECONDARY,
                hover_color=SECONDARY_HOVER,
                text_color=TEXT,
                command=lambda value=count: self._set_count(value),
            ).pack(side="left", padx=(0, 6))

        divider = ctk.CTkFrame(form, height=1, fg_color=BORDER)
        divider.pack(fill="x", padx=20, pady=(16, 0))

        bottom = ctk.CTkFrame(form, fg_color="transparent")
        bottom.pack(fill="x", padx=20, pady=(14, 16))
        bottom.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            bottom, text="Session per game (seconds)", font=font(12, "bold"), text_color=TEXT
        ).grid(row=0, column=0, sticky="w")
        self.seconds_var = ctk.StringVar(value=app.cfg.last_variety_seconds or "60")
        self.seconds_entry = ctk.CTkEntry(
            bottom,
            textvariable=self.seconds_var,
            width=84,
            height=34,
            corner_radius=6,
            fg_color=FIELD,
            border_color=BORDER,
            font=font(12, "bold"),
        )
        self.seconds_entry.grid(row=0, column=1, sticky="e")
        self.seconds_var.trace_add("write", lambda *_: self._update_summary())

        specific = ctk.CTkFrame(form, fg_color="transparent")
        specific.pack(fill="x", padx=20, pady=(10, 0))
        specific.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            specific, text="Specific games", font=font(11, "bold"), text_color=MUTED, anchor="w"
        ).grid(row=0, column=0, sticky="w")
        self.games_var = ctk.StringVar(value=app.cfg.last_variety_games)
        ctk.CTkEntry(
            specific,
            textvariable=self.games_var,
            height=32,
            corner_radius=6,
            fg_color=FIELD,
            border_color=BORDER,
            font=font(11),
            placeholder_text="e.g. Fallout 4, Skyrim, leave blank for random",
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        self.game_match_label = ctk.CTkLabel(
            specific, text="", font=font(10), text_color=FAINT, anchor="w"
        )
        self.game_match_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(3, 0))
        self.games_var.trace_add("write", lambda *_: self._update_game_match())
        self._update_game_match()

        self.summary_label = ctk.CTkLabel(
            form,
            text="",
            font=font(11),
            text_color=FAINT,
            anchor="w",
            justify="left",
        )
        self.summary_label.pack(fill="x", padx=20, pady=(0, 14))

        fingerprint = self.card(fg_color=CARD_ALT)
        fingerprint.pack(fill="x", padx=24, pady=(0, 12))
        fingerprint.grid_columnconfigure(0, weight=1)
        self.fp_label = ctk.CTkLabel(
            fingerprint,
            text="",
            font=font(11),
            text_color=MUTED,
            anchor="w",
            justify="left",
        )
        self.fp_label.grid(row=0, column=0, sticky="w", padx=16, pady=(12, 12))
        ctk.CTkButton(
            fingerprint,
            text="Generate",
            font=font(11, "bold"),
            width=84,
            height=30,
            corner_radius=6,
            fg_color=SECONDARY,
            hover_color=SECONDARY_HOVER,
            text_color=TEXT,
            command=app.generate_fingerprint_dialog,
        ).grid(row=0, column=1, padx=16, pady=12)
        self.refresh_fingerprint()

        self.start_button = ctk.CTkButton(
            self,
            text="Start Game Variety claim",
            font=font(12, "bold"),
            height=40,
            corner_radius=6,
            fg_color=VARIETY,
            hover_color=VARIETY_HOVER,
            text_color=BG,
            command=app.start_variety_claim,
        )
        self.start_button.pack(fill="x", padx=24, pady=(0, 12))

        progress = self.card()
        progress.pack(fill="x", padx=24, pady=(0, 24))
        self.make_progress(progress)
        self.progress_bar.configure(progress_color=VARIETY)
        self.progress_bar.pack(fill="x", padx=20, pady=(16, 6))
        self.status_label = ctk.CTkLabel(
            progress,
            text="Idle. Nothing has been sent yet.",
            font=font(11),
            text_color=MUTED,
            anchor="w",
        )
        self.status_label.pack(fill="x", padx=20, pady=(0, 14))

        self._update_summary()

    def refresh_fingerprint(self) -> None:
        if self.app.cfg.fingerprint:
            self.fp_label.configure(
                text="✓ Executable fingerprint set, extra proof for the variety badge.",
                text_color=GREEN,
            )
        else:
            self.fp_label.configure(
                text=(
                    "Fingerprint optional. Hours always count; a real executable fingerprint "
                    "can help Discord accept new games as detected."
                ),
                text_color=MUTED,
            )

    def _slider_changed(self, value: float) -> None:
        self.count_var.set(fmt_int(value))

    def _set_count(self, value: int) -> None:
        self.count_var.set(str(value))
        self.count_slider.set(min(10_000, value))

    def _update_summary(self) -> None:
        count = _to_int(self.count_var.get(), 0)
        seconds = max(1, _to_int(self.seconds_var.get(), 60))
        events = count * 3
        requests = max(1, math.ceil(events / max(1, self.app.cfg.batch_size)))
        self.summary_label.configure(
            text=(
                f"≈ {fmt_int(events)} events in {fmt_int(requests)} requests. "
                f"Picked randomly from {len(self.app.games):,} detectable games."
            )
        )

    def _matched_games(self) -> list[Game]:
        resolved: list[Game] = []
        seen: set[str] = set()
        for name in self.games_var.get().split(","):
            name = name.strip()
            if not name:
                continue
            matches = find_games(self.app.games, name, limit=1)
            if matches and matches[0].id not in seen:
                resolved.append(matches[0])
                seen.add(matches[0].id)
        return resolved

    def _update_game_match(self) -> None:
        query = self.games_var.get().strip()
        matches = self._matched_games()
        if matches:
            names = ", ".join(game.name for game in matches[:3])
            suffix = "..." if len(matches) > 3 else ""
            self.game_match_label.configure(text=f"{len(matches)} specific: {names}{suffix}", text_color=GREEN)
        elif query:
            self.game_match_label.configure(
                text="No matches yet, random games will be used.", text_color=YELLOW
            )
        else:
            self.game_match_label.configure(text="Random games from the catalogue.", text_color=FAINT)

    def values(self) -> tuple[int, int, list[Game]]:
        count = _to_int(self.count_var.get(), 0)
        seconds = _to_int(self.seconds_var.get(), 60)
        if count < 1:
            raise ValueError("Pick at least one game.")
        if seconds < 1:
            raise ValueError("Session length must be at least one second.")
        query = self.games_var.get().strip()
        named = self._matched_games()
        if query and not named:
            raise ValueError(f"No detectable games match '{query}'. Check the names or clear the field.")
        return count, seconds, named


class GameSearch(ctk.CTkFrame):
    """A searchable game dropdown backed by Discord's detectable catalogue."""

    def __init__(self, master, app, on_select: Callable[[Game], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.on_select = on_select
        self.var = ctk.StringVar()
        self.entry = ctk.CTkEntry(
            self,
            textvariable=self.var,
            height=34,
            corner_radius=6,
            fg_color=FIELD,
            border_color=BORDER,
            font=font(11),
            placeholder_text="Type a game name, for example Outlast",
        )
        self.entry.pack(fill="x")
        self.var.trace_add("write", lambda *_: self._refresh())
        self.results = ctk.CTkScrollableFrame(
            self, height=132, fg_color=FIELD, corner_radius=6,
            scrollbar_button_color=BORDER,
        )
        self.results.pack(fill="x", pady=(4, 0))
        self._refresh()

    def _refresh(self) -> None:
        for widget in self.results.winfo_children():
            widget.destroy()
        query = self.var.get().strip()
        matches = find_games(self.app.games, query, limit=12) if query else []
        if not matches:
            text = "Type a name to search" if not query else "No matching games"
            ctk.CTkLabel(
                self.results, text=text, font=font(11), text_color=FAINT, anchor="w"
            ).pack(fill="x", padx=10, pady=10)
            return
        for game in matches:
            ctk.CTkButton(
                self.results,
                text=f"{game.name}   ·   {game.exe}",
                font=font(11),
                anchor="w",
                height=28,
                corner_radius=4,
                fg_color="transparent",
                hover_color=CARD,
                text_color=TEXT,
                command=lambda picked=game: self._pick(picked),
            ).pack(fill="x", padx=4, pady=1)

    def _pick(self, game: Game) -> None:
        self.var.set(game.name)
        self.on_select(game)


class SpecificPage(Page):
    def __init__(self, master, app):
        super().__init__(master, app, "specific")
        self.header(
            "Specific Game",
            "Target one game for playtime, variety, and local Rich Presence.",
        )
        self.selected: Game | None = None

        search_card = self.card()
        search_card.pack(fill="x", padx=24, pady=(0, 12))
        ctk.CTkLabel(
            search_card, text="Find a game", font=font(12, "bold"), text_color=TEXT, anchor="w"
        ).pack(fill="x", padx=16, pady=(14, 8))
        self.search = GameSearch(search_card, app, self._on_select)
        self.search.pack(fill="x", padx=16, pady=(0, 16))

        detail = self.card()
        detail.pack(fill="x", padx=24, pady=(0, 12))
        detail.grid_columnconfigure(1, weight=1)
        self.detail_icon = ctk.CTkLabel(
            detail, text="", image=icon_image("gamepad", ACCENT, 20),
            width=36, height=36, fg_color=CARD_ALT, corner_radius=6,
        )
        self.detail_icon.grid(row=0, column=0, padx=(16, 10), pady=(16, 0), sticky="w")
        self.detail_title = ctk.CTkLabel(
            detail, text="No game selected", font=font(14, "bold"), text_color=TEXT, anchor="w"
        )
        self.detail_title.grid(row=0, column=1, sticky="w", pady=(16, 0))
        self.detail_meta = ctk.CTkLabel(
            detail, text="Search above to pick one.", font=font(11), text_color=MUTED, anchor="w"
        )
        self.detail_meta.grid(row=1, column=0, columnspan=2, sticky="w", padx=16, pady=(8, 14))

        actions = self.card()
        actions.pack(fill="x", padx=24, pady=(0, 12))
        hours_row = ctk.CTkFrame(actions, fg_color="transparent")
        hours_row.pack(fill="x", padx=16, pady=(14, 0))
        hours_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            hours_row, text="Hours to credit", font=font(11, "bold"), text_color=MUTED
        ).grid(row=0, column=0, sticky="w")
        self.hours_var = ctk.StringVar(value="1000")
        ctk.CTkEntry(
            hours_row, textvariable=self.hours_var, width=100, height=32,
            corner_radius=6, fg_color=FIELD, border_color=BORDER, font=font(12, "bold"),
        ).grid(row=0, column=1, sticky="e")
        self.claim_button = ctk.CTkButton(
            actions, text="Claim hours for this game", font=font(11, "bold"),
            height=36, corner_radius=6, fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=self._claim_hours,
        )
        self.claim_button.pack(fill="x", padx=16, pady=(10, 6))
        self.play_button = ctk.CTkButton(
            actions, text="Mark as played (variety)", font=font(11, "bold"),
            height=36, corner_radius=6, fg_color=VARIETY, hover_color=VARIETY_HOVER,
            text_color=BG, command=self._mark_played,
        )
        self.play_button.pack(fill="x", padx=16, pady=(0, 6))
        self.presence_button = ctk.CTkButton(
            actions, text="Show as playing (local RPC)", font=font(11, "bold"),
            height=36, corner_radius=6, fg_color=SECONDARY, hover_color=SECONDARY_HOVER,
            command=self._show_presence,
        )
        self.presence_button.pack(fill="x", padx=16, pady=(0, 8))
        ctk.CTkLabel(
            actions,
            text="Local RPC changes your status in the Discord desktop client. "
                 "It does not credit badges; use the claim buttons for that.",
            font=font(10), text_color=FAINT, anchor="w", justify="left", wraplength=520,
        ).pack(fill="x", padx=16, pady=(0, 14))
        self.set_running(False)

    def on_show(self) -> None:
        self.search._refresh()

    def _on_select(self, game: Game) -> None:
        self.selected = game
        self.detail_title.configure(text=game.name)
        self.detail_meta.configure(text=f"ID {game.id}   ·   executable {game.exe}")
        self.set_running(False)

    def _require_game(self) -> Game | None:
        if self.selected:
            return self.selected
        messagebox.showerror("badgecord", "Pick a game from the search results first.")
        return None

    def _claim_hours(self) -> None:
        game = self._require_game()
        if not game:
            return
        hours = _to_float(self.hours_var.get(), 0)
        if hours <= 0:
            messagebox.showerror("badgecord", "Enter a number of hours greater than zero.")
            return
        self.app.claim_named_time(game, hours)

    def _mark_played(self) -> None:
        game = self._require_game()
        if game:
            self.app.claim_named_variety(game)

    def _show_presence(self) -> None:
        game = self._require_game()
        if not game:
            return

        def work() -> None:
            result = set_presence(game.id, game.name, f"Playing {game.name}")
            self.app.emit("log", (result, "ok" if "set" in result else "warn"))

        threading.Thread(target=work, daemon=True).start()


class SettingsPage(Page):
    def __init__(self, master, app):
        super().__init__(master, app, "settings")
        self.header("Settings", "Your credentials stay on this machine and only go to Discord.")

        account = self.card()
        account.pack(fill="x", padx=24, pady=(0, 12))
        ctk.CTkLabel(
            account, text="Account", font=font(14, "bold"), text_color=TEXT, anchor="w"
        ).pack(fill="x", padx=20, pady=(16, 10))

        ctk.CTkLabel(
            account, text="Discord token", font=font(11, "bold"), text_color=MUTED, anchor="w"
        ).pack(fill="x", padx=20)
        token_row = ctk.CTkFrame(account, fg_color="transparent")
        token_row.pack(fill="x", padx=20, pady=(5, 8))
        token_row.grid_columnconfigure(0, weight=1)
        self.token_entry = ctk.CTkEntry(
            token_row,
            height=34,
            corner_radius=6,
            fg_color=FIELD,
            border_color=BORDER,
            font=font(11),
            show="•",
        )
        self.token_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        if app.cfg.token:
            self.token_entry.insert(0, app.cfg.token)
        self.show_button = ctk.CTkButton(
            token_row,
            text="Show",
            width=64,
            height=34,
            corner_radius=6,
            fg_color=SECONDARY,
            hover_color=SECONDARY_HOVER,
            text_color=TEXT,
            font=font(11),
            command=self._toggle_token,
        )
        self.show_button.grid(row=0, column=1)

        ctk.CTkLabel(
            account, text="cf_clearance cookie", font=font(11, "bold"), text_color=MUTED, anchor="w"
        ).pack(fill="x", padx=20, pady=(6, 0))
        self.cookie_entry = ctk.CTkEntry(
            account,
            height=34,
            corner_radius=6,
            fg_color=FIELD,
            border_color=BORDER,
            font=font(11),
            placeholder_text="cf_clearance=...",
        )
        self.cookie_entry.pack(fill="x", padx=20, pady=(5, 10))
        if app.cfg.cookie:
            self.cookie_entry.insert(0, app.cfg.cookie)

        button_row = ctk.CTkFrame(account, fg_color="transparent")
        button_row.pack(fill="x", padx=20, pady=(0, 8))
        self.auto_button = ctk.CTkButton(
            button_row,
            text="Auto-detect token",
            font=font(11),
            height=32,
            corner_radius=6,
            fg_color=SECONDARY,
            hover_color=SECONDARY_HOVER,
            text_color=TEXT,
            command=app.auto_detect_token,
        )
        self.auto_button.pack(side="left", padx=(0, 6))
        self.save_button = ctk.CTkButton(
            button_row,
            text="Save & test",
            font=font(11, "bold"),
            height=32,
            corner_radius=6,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            command=app.save_and_test,
        )
        self.save_button.pack(side="left")

        self.account_status = ctk.CTkLabel(
            account,
            text="Not verified yet.",
            font=font(11),
            text_color=MUTED,
            anchor="w",
        )
        self.account_status.pack(fill="x", padx=20, pady=(0, 14))

        fingerprint = self.card()
        fingerprint.pack(fill="x", padx=24, pady=(0, 12))
        ctk.CTkLabel(
            fingerprint,
            text="Executable fingerprint",
            font=font(14, "bold"),
            text_color=TEXT,
            anchor="w",
        ).pack(fill="x", padx=20, pady=(16, 2))
        ctk.CTkLabel(
            fingerprint,
            text="Optional. Generate from a game .exe to help the Game Variety badge.",
            font=font(11),
            text_color=MUTED,
            anchor="w",
        ).pack(fill="x", padx=20, pady=(0, 8))
        fp_row = ctk.CTkFrame(fingerprint, fg_color="transparent")
        fp_row.pack(fill="x", padx=20, pady=(0, 14))
        fp_row.grid_columnconfigure(0, weight=1)
        self.fp_entry = ctk.CTkEntry(
            fp_row,
            height=34,
            corner_radius=6,
            fg_color=FIELD,
            border_color=BORDER,
            font=font(11),
            placeholder_text="optional base64 fingerprint",
        )
        self.fp_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        if app.cfg.fingerprint:
            self.fp_entry.insert(0, app.cfg.fingerprint)
        ctk.CTkButton(
            fp_row,
            text="From .exe",
            font=font(11),
            width=84,
            height=34,
            corner_radius=6,
            fg_color=SECONDARY,
            hover_color=SECONDARY_HOVER,
            text_color=TEXT,
            command=app.generate_fingerprint_dialog,
        ).grid(row=0, column=1)

        client = self.card()
        client.pack(fill="x", padx=24, pady=(0, 12))
        ctk.CTkLabel(
            client, text="Client details", font=font(14, "bold"), text_color=TEXT, anchor="w"
        ).pack(fill="x", padx=20, pady=(16, 10))
        grid = ctk.CTkFrame(client, fg_color="transparent")
        grid.pack(fill="x", padx=20, pady=(0, 14))
        grid.grid_columnconfigure((1, 3), weight=1)

        ctk.CTkLabel(grid, text="Locale", font=font(12), text_color=MUTED).grid(
            row=0, column=0, sticky="w", padx=(0, 8)
        )
        self.locale_entry = ctk.CTkEntry(
            grid, height=32, corner_radius=6, fg_color=FIELD, border_color=BORDER, font=font(11)
        )
        self.locale_entry.grid(row=0, column=1, sticky="ew", padx=(0, 16))
        self.locale_entry.insert(0, app.cfg.locale)

        ctk.CTkLabel(grid, text="Timezone", font=font(12), text_color=MUTED).grid(
            row=0, column=2, sticky="w", padx=(0, 8)
        )
        self.timezone_entry = ctk.CTkEntry(
            grid, height=32, corner_radius=6, fg_color=FIELD, border_color=BORDER, font=font(11)
        )
        self.timezone_entry.grid(row=0, column=3, sticky="ew")
        self.timezone_entry.insert(0, app.cfg.timezone)

        ctk.CTkLabel(grid, text="Batch delay (s)", font=font(12), text_color=MUTED).grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(10, 0)
        )
        self.delay_entry = ctk.CTkEntry(
            grid, height=32, corner_radius=6, fg_color=FIELD, border_color=BORDER, font=font(11)
        )
        self.delay_entry.grid(row=1, column=1, sticky="ew", padx=(0, 16), pady=(10, 0))
        self.delay_entry.insert(0, str(app.cfg.batch_delay))

        self.cordapi_switch = ctk.CTkSwitch(
            grid,
            text="Use live client properties (cordapi)",
            font=font(12),
            text_color=MUTED,
            progress_color=ACCENT,
            button_color=ACCENT,
            button_hover_color=ACCENT_HOVER,
        )
        self.cordapi_switch.grid(row=1, column=2, columnspan=2, sticky="w", pady=(10, 0))
        if app.cfg.use_cordapi:
            self.cordapi_switch.select()

        data = self.card()
        data.pack(fill="x", padx=24, pady=(0, 12))
        data.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            data, text="Game library", font=font(14, "bold"), text_color=TEXT, anchor="w"
        ).grid(row=0, column=0, sticky="w", padx=20, pady=(16, 2))
        self.library_label = ctk.CTkLabel(
            data,
            text=f"{len(app.games):,} detectable games loaded",
            font=font(11),
            text_color=MUTED,
            anchor="w",
        )
        self.library_label.grid(row=1, column=0, sticky="w", padx=20, pady=(0, 14))
        ctk.CTkButton(
            data,
            text="Refresh library",
            font=font(11),
            width=112,
            height=32,
            corner_radius=6,
            fg_color=SECONDARY,
            hover_color=SECONDARY_HOVER,
            text_color=TEXT,
            command=app.refresh_library,
        ).grid(row=0, column=1, rowspan=2, padx=20, pady=14)

        warning = self.card(fg_color="#2B2529")
        warning.pack(fill="x", padx=24, pady=(0, 24))
        ctk.CTkLabel(
            warning,
            text="⚠  This uses Discord's internal API and breaks Discord's Terms of Service. "
            "Use an account you can afford to lose. Progress can take 24–48 hours to appear.",
            font=font(11),
            text_color="#D9A7B0",
            anchor="w",
            justify="left",
            wraplength=420,
        ).pack(fill="x", padx=20, pady=14)

    def refresh_fingerprint_value(self) -> None:
        if self.app.cfg.fingerprint:
            self.fp_entry.delete(0, "end")
            self.fp_entry.insert(0, self.app.cfg.fingerprint)

    def _toggle_token(self) -> None:
        showing = self.token_entry.cget("show") == ""
        self.token_entry.configure(show="•" if showing else "")
        self.show_button.configure(text="Show" if showing else "Hide")

    def values(self) -> Config:
        config = self.app.cfg.clone()
        config.token = self.token_entry.get()
        config.cookie = self.cookie_entry.get()
        config.fingerprint = self.fp_entry.get()
        config.locale = self.locale_entry.get()
        config.timezone = self.timezone_entry.get()
        config.batch_delay = _to_float(self.delay_entry.get(), config.batch_delay)
        config.use_cordapi = bool(self.cordapi_switch.get())
        config.normalise()
        return config

    def set_account_status(self, text: str, colour: str) -> None:
        self.account_status.configure(text=text, text_color=colour)

    def set_library_count(self, count: int) -> None:
        self.library_label.configure(text=f"{count:,} detectable games loaded")


# --------------------------------------------------------------------- helpers
def _to_int(value: str, default: int) -> int:
    try:
        return int(float(value.strip().replace(",", "")))
    except (ValueError, AttributeError):
        return default


def _to_float(value: str, default: float) -> float:
    try:
        return float(value.strip().replace(",", ""))
    except (ValueError, AttributeError):
        return default


# --------------------------------------------------------------------- application
class BadgeCordApp(ctk.CTk):
    def __init__(self) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=BG)

        self.title("badgecord")
        self.geometry("1140x740")
        self.minsize(960, 640)
        self.configure(fg_color=BG)

        self.cfg_data = Config.load()
        self.cfg = self.cfg_data
        self.games: list[Game] = []
        self.api: DiscordAPI | None = None
        self.profile: dict | None = None
        self.busy = False

        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.done_handlers: dict[str, Callable[[Any], None] | None] = {}
        self.error_handlers: dict[str, Callable[[str], None] | None] = {}

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()
        self._build_main()
        self._build_pages()
        self.show_tab(self.cfg_data.last_tab if self.cfg_data.last_tab in self.pages else "overview")

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(60, self._pump)
        threading.Thread(target=self._boot_worker, daemon=True).start()

    # ------------------------------------------------------------- layout
    def _build_sidebar(self) -> None:
        sidebar = ctk.CTkFrame(self, width=220, corner_radius=0, fg_color=SIDEBAR)
        sidebar.grid(row=0, column=0, sticky="nsw")
        sidebar.grid_propagate(False)
        sidebar.grid_rowconfigure(7, weight=1)

        logo = ctk.CTkFrame(sidebar, fg_color="transparent")
        logo.grid(row=0, column=0, sticky="ew", padx=16, pady=(20, 4))
        ctk.CTkLabel(
            logo,
            text="",
            image=icon_image("shield", ACCENT, 18),
            width=32,
            height=32,
            fg_color=ACCENT_SOFT,
            corner_radius=6,
        ).pack(side="left", padx=(0, 10))
        logo_text = ctk.CTkFrame(logo, fg_color="transparent")
        logo_text.pack(side="left")
        ctk.CTkLabel(
            logo_text, text="badgecord", font=font(16, "bold"), text_color=TEXT, anchor="w"
        ).pack(anchor="w")
        ctk.CTkLabel(
            logo_text, text="discord badge toolkit", font=font(10), text_color=FAINT, anchor="w"
        ).pack(anchor="w")

        ctk.CTkLabel(
            sidebar, text="WORKSPACE", font=font(10, "bold"), text_color=FAINT, anchor="w"
        ).grid(row=1, column=0, sticky="w", padx=20, pady=(24, 6))

        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        self.nav_icon_names: dict[str, str] = {}
        nav_items = [
            ("overview", "house", "Overview"),
            ("time", "clock", "Game Time"),
            ("variety", "layout-grid", "Game Variety"),
            ("specific", "gamepad", "Specific Game"),
            ("settings", "settings", "Settings"),
        ]
        for index, (key, icon_name, label) in enumerate(nav_items, start=2):
            button = ctk.CTkButton(
                sidebar,
                text=f"  {label}",
                image=icon_image(icon_name, MUTED, 16),
                compound="left",
                font=font(12),
                height=38,
                corner_radius=6,
                anchor="w",
                fg_color="transparent",
                hover_color=CARD,
                text_color=MUTED,
                command=lambda tab=key: self.show_tab(tab),
            )
            button.grid(row=index, column=0, sticky="ew", padx=10, pady=1)
            self.nav_buttons[key] = button
            self.nav_icon_names[key] = icon_name

        account = ctk.CTkFrame(sidebar, fg_color=CARD_ALT, corner_radius=6)
        account.grid(row=8, column=0, sticky="ew", padx=10, pady=(0, 8))
        account.grid_columnconfigure(1, weight=1)
        self.avatar_label = ctk.CTkLabel(
            account,
            text="",
            image=icon_image("user", TEXT, 17),
            width=34,
            height=34,
            fg_color=SECONDARY,
            corner_radius=17,
        )
        self.avatar_label.grid(row=0, column=0, rowspan=2, padx=(10, 8), pady=10)
        self.sidebar_name = ctk.CTkLabel(
            account, text="Not connected", font=font(11, "bold"), text_color=TEXT, anchor="w"
        )
        self.sidebar_name.grid(row=0, column=1, sticky="w", pady=(10, 0))
        self.sidebar_meta = ctk.CTkLabel(
            account, text="Add a token", font=font(10), text_color=MUTED, anchor="w"
        )
        self.sidebar_meta.grid(row=1, column=1, sticky="w", pady=(0, 10))
        self.avatar_url: str | None = None

        footer = ctk.CTkLabel(
            sidebar,
            text="v1.0 · local only",
            font=font(9),
            text_color=FAINT,
            anchor="w",
        )
        footer.grid(row=9, column=0, sticky="w", padx=20, pady=(0, 14))

    def _build_main(self) -> None:
        main = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(0, weight=1)

        self.page_host = ctk.CTkFrame(main, fg_color=BG, corner_radius=0)
        self.page_host.grid(row=0, column=0, sticky="nsew")
        self.page_host.grid_columnconfigure(0, weight=1)
        self.page_host.grid_rowconfigure(0, weight=1)

        log_card = ctk.CTkFrame(main, fg_color=FIELD, corner_radius=6, height=118)
        log_card.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 16))
        log_card.grid_columnconfigure(0, weight=1)
        log_card.grid_propagate(False)

        header = ctk.CTkFrame(log_card, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=14, pady=(8, 0))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            header, text="ACTIVITY", font=font(9, "bold"), text_color=FAINT, anchor="w"
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(
            header,
            text="Clear",
            font=font(10),
            width=50,
            height=22,
            corner_radius=6,
            fg_color="transparent",
            hover_color=CARD,
            text_color=MUTED,
            command=self.clear_log,
        ).grid(row=0, column=1)

        self.logbox = ctk.CTkTextbox(
            log_card,
            fg_color="transparent",
            border_width=0,
            font=font(11),
            text_color=MUTED,
            height=100,
            wrap="word",
        )
        self.logbox.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 8))
        self.logbox.configure(state="disabled")

    def _build_pages(self) -> None:
        self.pages: dict[str, Page] = {
            "overview": OverviewPage(self.page_host, self),
            "time": TimePage(self.page_host, self),
            "variety": VarietyPage(self.page_host, self),
            "specific": SpecificPage(self.page_host, self),
            "settings": SettingsPage(self.page_host, self),
        }
        for page in self.pages.values():
            page.grid(row=0, column=0, sticky="nsew")
            page.grid_remove()

    def show_tab(self, key: str) -> None:
        if key not in self.pages:
            key = "overview"
        for name, page in self.pages.items():
            if name == key:
                page.grid()
            else:
                page.grid_remove()
        for name, button in self.nav_buttons.items():
            if name == key:
                button.configure(
                    fg_color=SELECTED,
                    text_color=TEXT,
                    image=icon_image(self.nav_icon_names[name], TEXT, 16),
                )
            else:
                button.configure(
                    fg_color="transparent",
                    text_color=MUTED,
                    image=icon_image(self.nav_icon_names[name], MUTED, 16),
                )
        self.pages[key].on_show()
        if self.cfg_data.last_tab != key:
            self.cfg_data.last_tab = key
            try:
                self.cfg_data.save()
            except OSError:
                pass

    def update_avatar(self, avatar_url: str | None) -> None:
        """Load and display the user's avatar image."""
        if not avatar_url:
            return
        
        def load_avatar():
            photo = avatar_image(avatar_url, 34)
            if photo:
                self.after(0, lambda: self.avatar_label.configure(image=photo, text="", fg_color="transparent"))
        
        threading.Thread(target=load_avatar, daemon=True).start()

    # ------------------------------------------------------------- events
    def emit(self, kind: str, payload: Any) -> None:
        self.events.put((kind, payload))

    def _pump(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                self._handle_event(kind, payload)
        except queue.Empty:
            pass
        self.after(60, self._pump)

    def _handle_event(self, kind: str, payload: Any) -> None:
        if kind == "log":
            message, level = payload
            self.append_log(message, level)
        elif kind == "progress":
            key, value, text = payload
            page = self.pages.get(key)
            if page:
                page.set_progress(value, text)
        elif kind == "running":
            key, running = payload
            page = self.pages.get(key)
            if page:
                page.set_running(running)
        elif kind == "finished":
            key, result = payload
            self.busy = False
            page = self.pages.get(key)
            if page:
                page.set_running(False)
            handler = self.done_handlers.pop(key, None)
            if handler:
                handler(result)
            else:
                self.emit("log", (str(result), "ok"))
        elif kind == "failed":
            key, message = payload
            self.busy = False
            page = self.pages.get(key)
            if page:
                page.set_running(False)
                page.set_progress(0, message)
            handler = self.error_handlers.pop(key, None)
            if handler:
                handler(message)
            self.emit("log", (message, "error"))
            messagebox.showerror("badgecord", message)
        elif kind == "account":
            self.set_account(payload)
        elif kind == "games":
            games, message = payload
            self.games = games
            self.emit("log", (message, "ok"))
            self._update_library_labels()
        elif kind == "token_found":
            token, profile, source = payload
            settings = self.pages.get("settings")
            if isinstance(settings, SettingsPage):
                settings.token_entry.delete(0, "end")
                settings.token_entry.insert(0, token)
                settings.set_account_status(f"✓ Found token from {source}", GREEN)
            self.set_account(profile)
            self.emit("log", (f"Auto-detected a token from {source}.", "ok"))
        elif kind == "fingerprint":
            fingerprint = payload
            self.cfg.fingerprint = fingerprint
            self.cfg.save()
            settings = self.pages.get("settings")
            if isinstance(settings, SettingsPage):
                settings.fp_entry.delete(0, "end")
                settings.fp_entry.insert(0, fingerprint)
            variety = self.pages.get("variety")
            if isinstance(variety, VarietyPage):
                variety.refresh_fingerprint()
            self.emit("log", ("Executable fingerprint generated and saved.", "ok"))
        elif kind == "library":
            settings = self.pages.get("settings")
            if isinstance(settings, SettingsPage):
                settings.set_library_count(len(self.games))
        elif kind == "settings_saved":
            self.emit("log", ("Settings saved.", "ok"))

    # ------------------------------------------------------------- logging
    def append_log(self, message: str, level: str = "info") -> None:
        stamp = time.strftime("%H:%M:%S")
        prefix = {"ok": "✓", "error": "✗", "warn": "!", "info": "·"}.get(level, "·")
        line = f"  {stamp}  {prefix}  {message}\n"
        self.logbox.configure(state="normal")
        self.logbox.insert("end", line)
        # keep the widget light
        if int(self.logbox.index("end-1c").split(".")[0]) > 260:
            self.logbox.delete("1.0", "40.0")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")
        try:
            with log_path().open("a", encoding="utf-8") as handle:
                handle.write(line)
        except OSError:
            pass

    def clear_log(self) -> None:
        self.logbox.configure(state="normal")
        self.logbox.delete("1.0", "end")
        self.logbox.configure(state="disabled")

    # ------------------------------------------------------------- account
    def set_account(self, profile: dict | None) -> None:
        self.profile = profile
        overview = self.pages.get("overview")
        if isinstance(overview, OverviewPage):
            overview.set_account(profile)

        if profile:
            name = profile.get("global_name") or profile.get("username") or "Discord user"
            user_id = str(profile.get("id") or "")
            self.sidebar_name.configure(text=name)
            short_id = f"{user_id[:6]}...{user_id[-4:]}" if len(user_id) > 12 else user_id
            self.sidebar_meta.configure(text=f"ID {short_id}" if user_id else "Connected", text_color=GREEN)
        else:
            self.avatar_label.configure(image=icon_image("user", TEXT, 17), text="", fg_color=SECONDARY)
            self.sidebar_name.configure(text="Not connected")
            self.sidebar_meta.configure(text="Add a token", text_color=MUTED)

    def _update_library_labels(self) -> None:
        settings = self.pages.get("settings")
        if isinstance(settings, SettingsPage):
            settings.set_library_count(len(self.games))
        specific = self.pages.get("specific")
        if isinstance(specific, SpecificPage):
            specific.search._refresh()
        time_page = self.pages.get("time")
        if isinstance(time_page, TimePage):
            time_page._update_game_match()
        variety = self.pages.get("variety")
        if isinstance(variety, VarietyPage):
            variety._update_game_match()
            variety._update_summary()

    # ------------------------------------------------------------- tasks
    def run_task(
        self,
        key: str,
        fn: Callable[[], Any],
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        if self.busy:
            self.emit("log", ("Another task is already running. Wait for it to finish.", "warn"))
            return
        self.busy = True
        self.done_handlers[key] = on_done
        self.error_handlers[key] = on_error
        self.emit("running", (key, True))

        def worker() -> None:
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001 - surface everything to the UI
                self.emit("failed", (key, str(exc) or exc.__class__.__name__))
            else:
                self.emit("finished", (key, result))

        threading.Thread(target=worker, daemon=True).start()

    def make_api(self) -> DiscordAPI:
        self.api = DiscordAPI(self.cfg, on_log=lambda message: self.emit("log", (message, "info")))
        return self.api

    # ------------------------------------------------------------- boot
    def _boot_worker(self) -> None:
        try:
            games = load_games(on_status=lambda message: self.emit("log", (message, "info")))
            self.emit("games", (games, f"Game library ready, {len(games):,} detectable games."))
        except Exception as exc:  # noqa: BLE001
            self.emit("log", (f"Could not load games: {exc}", "error"))

        if self.cfg_data.token:
            try:
                api = DiscordAPI(self.cfg_data)
                profile = api.fetch_me(with_analytics=True)
                self.api = api
                self.emit("account", profile)
                self.emit("log", ("Account connected.", "ok"))
            except Exception as exc:  # noqa: BLE001
                self.emit("log", (f"Account check failed: {exc}", "warn"))

    # ------------------------------------------------------------- actions
    def _ensure_ready(self) -> None:
        if not self.cfg.token:
            raise ValueError("Add your Discord token in Settings first.")
        if not self.cfg.cookie:
            self.emit("log", ("No cf_clearance cookie set. If Discord returns 403, add one in Settings.", "warn"))
        if not self.games:
            raise ValueError("The game library is still loading. Try again in a moment.")

    def claim_named_time(self, game: Game, hours: float) -> None:
        page = self.pages["time"]
        page.hours_var.set(str(hours))
        page.game_var.set(game.name)
        self.show_tab("time")
        self.start_time_claim()

    def claim_named_variety(self, game: Game) -> None:
        page = self.pages["variety"]
        page.games_var.set(game.name)
        page.count_var.set("1")
        self.show_tab("variety")
        self.start_variety_claim()

    def start_time_claim(self) -> None:
        try:
            self._ensure_ready()
            hours, game_count, named_game = self.pages["time"].values()
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("badgecord", str(exc))
            return

        if hours > max_backdate_hours():
            proceed = messagebox.askyesno(
                "Only part of this will count",
                (
                    f"You requested {hours:,.0f} hours, but Discord only counts Game Time from "
                    f"December 8, 2025. About {max_backdate_hours():,.0f} hours can be backdated "
                    "right now.\n\nSend it anyway?"
                ),
            )
            if not proceed:
                return

        confirm = messagebox.askyesno(
            "Start Game Time claim?",
            (
                f"Credit {hours:,.0f} hours across {game_count} game(s) using "
                "native 5-minute heartbeats.\n\n"
                "This sends your token to Discord's internal /science endpoint and "
                "breaks Discord's Terms of Service."
            ),
            icon="warning",
        )
        if not confirm:
            return

        page = self.pages["time"]
        page.set_progress(0, "Preparing session…")

        def work():
            api = self.make_api()
            api.sync_session()
            profile = api.fetch_me(with_analytics=True)
            self.emit("account", profile)
            games = [named_game] if named_game else pick_games(self.games, game_count)
            self.emit(
                "log",
                (f"Crediting {hours:,.0f}h across {len(games)} games…", "info"),
            )
            sent, effective = api.claim_time(
                hours,
                games,
                on_progress=lambda done, total: self.emit(
                    "progress",
                    (
                        "time",
                        (done / total * 100) if total else 0,
                        f"{done:,} / {total:,} events sent",
                    ),
                ),
            )
            return f"Done. {sent:,} events sent, {effective:,.1f} hours credited."

        def done(result):
            page.set_progress(100, result)
            self.emit("log", (result, "ok"))
            self.cfg.last_hours = str(hours)
            self.cfg.last_time_games = str(game_count)
            self.cfg.last_time_game = self.pages["time"].game_var.get()
            self.cfg.save()

        self.run_task("time", work, on_done=done)

    def start_variety_claim(self) -> None:
        try:
            self._ensure_ready()
            count, seconds, named_games = self.pages["variety"].values()
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("badgecord", str(exc))
            return

        confirm = messagebox.askyesno(
            "Start Game Variety claim?",
            (
                f"Mark {count:,} random games as played ({seconds}s each).\n\n"
                "This sends your token to Discord's internal /science endpoint and "
                "breaks Discord's Terms of Service."
            ),
            icon="warning",
        )
        if not confirm:
            return

        page = self.pages["variety"]
        page.set_progress(0, "Preparing session…")

        def work():
            api = self.make_api()
            api.sync_session()
            profile = api.fetch_me(with_analytics=True)
            self.emit("account", profile)
            games = list(named_games[:count])
            if len(games) < count:
                used = {game.id for game in games}
                rest = [game for game in self.games if game.id not in used]
                games.extend(pick_games(rest, count - len(games)))
            self.emit("log", (f"Marking {len(games):,} games as played…", "info"))
            sent = api.claim_variety(
                games,
                seconds,
                on_progress=lambda done, total: self.emit(
                    "progress",
                    (
                        "variety",
                        (done / total * 100) if total else 0,
                        f"{done:,} / {total:,} games queued",
                    ),
                ),
            )
            return f"Done. {sent:,} games sent."

        def done(result):
            page.set_progress(100, result)
            self.emit("log", (result, "ok"))
            self.cfg.last_variety_count = str(count)
            self.cfg.last_variety_seconds = str(seconds)
            self.cfg.last_variety_games = self.pages["variety"].games_var.get()
            self.cfg.save()

        self.run_task("variety", work, on_done=done)

    def save_and_test(self) -> None:
        settings = self.pages.get("settings")
        if not isinstance(settings, SettingsPage):
            return
        try:
            config = settings.values()
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("badgecord", str(exc))
            return
        self.cfg = config
        config.save()
        settings.set_account_status("Testing credentials…", MUTED)

        def work():
            api = DiscordAPI(config)
            profile = api.fetch_me(with_analytics=True)
            return api, profile

        def done(result):
            api, profile = result
            self.api = api
            self.set_account(profile)
            settings.set_account_status("✓ Token and cookie accepted.", GREEN)
            self.emit("log", ("Credentials accepted by Discord.", "ok"))

        def failed(message):
            settings.set_account_status(message, RED)

        self.run_task("settings", work, on_done=done, on_error=failed)

    def auto_detect_token(self) -> None:
        def work():
            self.emit("log", ("Scanning local Discord and browser storage…", "info"))
            tokens = find_tokens(on_status=lambda message: None)
            if not tokens:
                raise ValueError(
                    "No token found. Open Discord (or the browser version) while logged in, "
                    "then try again, or paste the token manually."
                )
            # Validate the first returned token once more for a friendly profile.
            first = tokens[0]
            api = DiscordAPI(self.cfg.clone())
            api.config.token = first.token
            profile = api.fetch_me(with_analytics=False)
            return first, profile

        def done(result):
            found, profile = result
            self.cfg.token = found.token
            self.cfg.save()
            self.emit("token_found", (found.token, profile, found.source))

        self.run_task("settings", work, on_done=done)

    def generate_fingerprint_dialog(self) -> None:
        if not self.cfg.token:
            messagebox.showerror("badgecord", "Save your Discord token first.")
            return
        filename = filedialog.askopenfilename(
            title="Pick a game executable",
            filetypes=[("Windows executable", "*.exe"), ("All files", "*")],
        )
        if not filename:
            return

        def work():
            self.emit("log", ("Generating executable fingerprint with PowerShell…", "info"))
            return generate_fingerprint(self.cfg.token, Path(filename))

        self.run_task("settings", work, on_done=lambda fp: self.emit("fingerprint", fp))

    def refresh_library(self) -> None:
        def work():
            return load_games(force=True, on_status=lambda message: self.emit("log", (message, "info")))

        def done(games):
            self.emit("games", (games, f"Game library refreshed, {len(games):,} games."))

        self.run_task("settings", work, on_done=done)

    # ------------------------------------------------------------- misc
    def _on_close(self) -> None:
        try:
            self.cfg.last_hours = self.pages["time"].hours_var.get()
            self.cfg.last_time_games = self.pages["time"].games_var.get()
            self.cfg.last_time_game = self.pages["time"].game_var.get()
            self.cfg.last_variety_count = self.pages["variety"].count_var.get()
            self.cfg.last_variety_seconds = self.pages["variety"].seconds_var.get()
            self.cfg.last_variety_games = self.pages["variety"].games_var.get()
            self.cfg.save()
        except Exception:  # noqa: BLE001
            pass
        self.destroy()


def run() -> None:
    BadgeCordApp().mainloop()
