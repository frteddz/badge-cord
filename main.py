#!/usr/bin/env python3
"""badgecord launcher."""

from __future__ import annotations

import sys


def main() -> None:
    try:
        from badgecord.app import run
    except ModuleNotFoundError as exc:
        if exc.name == "customtkinter":
            print("badgecord needs its UI dependencies first:\n")
            print("    python -m pip install -r requirements.txt\n")
            raise SystemExit(1) from exc
        raise

    run()


if __name__ == "__main__":
    main()
