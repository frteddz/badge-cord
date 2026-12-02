"""Minimal Discord local RPC client for Rich Presence."""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
from pathlib import Path


def _socket_paths() -> list[Path]:
    paths: list[Path] = []
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        paths += [Path(runtime) / f"discord-ipc-{index}" for index in range(10)]
    paths += [Path("/tmp") / f"discord-ipc-{index}" for index in range(10)]
    return paths


def _send(sock: socket.socket, op: int, payload: dict) -> None:
    data = json.dumps(payload).encode("utf-8")
    sock.sendall(struct.pack("<II", op, len(data)) + data)


def set_presence(client_id: str, name: str, details: str) -> str:
    """Set local Rich Presence. Requires the Discord desktop client to be running."""
    if sys.platform == "win32":
        return "Local RPC needs the Windows named pipe client, which is not available here."

    last_error = "Discord desktop client is not running"
    for path in _socket_paths():
        try:
            sock = socket.socket(socket.AF_UNIX)
            sock.settimeout(2)
            sock.connect(str(path))
            _send(sock, 0, {"v": 1, "client_id": str(client_id)})
            sock.recv(4096)
            activity = {"name": name, "type": 0, "details": details}
            _send(sock, 2, {"pid": os.getpid(), "activity": activity})
            sock.close()
            return "Rich Presence set in the Discord desktop client."
        except (OSError, ValueError) as exc:
            last_error = str(exc)

    return f"Could not set Rich Presence: {last_error}"
