"""Best-effort local Discord token discovery."""

from __future__ import annotations

import base64
import ctypes
import glob
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    HAS_AESGCM = True
except Exception:  # noqa: BLE001 - optional dependency
    HAS_AESGCM = False


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36"
)
PLAIN_TOKEN_RE = re.compile(r"[\w-]{20,}\.[\w-]{5,}\.[\w-]{20,}")
MFA_TOKEN_RE = re.compile(r"mfa\.[\w-]{60,}")
ENCRYPTED_RE = re.compile(r"dQw4w9WgXcQ:([^\"]+)")


@dataclass(frozen=True)
class FoundToken:
    source: str
    token: str
    username: str
    user_id: str


def user_id_from_token(token: str) -> str:
    try:
        first = token.split(".", 1)[0]
        padded = first + "=" * (-len(first) % 4)
        return base64.b64decode(padded).decode("utf-8")
    except Exception:
        return ""


def _validate(token: str, timeout: int = 8) -> dict | None:
    request = urllib.request.Request(
        "https://discord.com/api/v9/users/@me",
        headers={"authorization": token, "user-agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status == 200:
                return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError):
        return None
    return None


# --------------------------------------------------------------------- Windows crypto
class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_ulong),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _dpapi_decrypt(data: bytes) -> bytes | None:
    if os.name != "nt":
        return None
    try:
        blob_in = _DataBlob(len(data), (ctypes.c_byte * len(data))(*data))
        blob_out = _DataBlob()
        if ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
        ):
            raw = bytes(
                (ctypes.c_byte * blob_out.cbData).from_address(
                    ctypes.addressof(blob_out.pbData.contents)
                )
            )
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)
            return raw
    except Exception:
        return None
    return None


def _master_key(local_state: Path) -> bytes | None:
    if not local_state.is_file() or os.name != "nt":
        return None
    try:
        data = json.loads(local_state.read_text(encoding="utf-8", errors="ignore"))
        encrypted = base64.b64decode(data["os_crypt"]["encrypted_key"])
        return _dpapi_decrypt(encrypted[5:])  # strip "DPAPI"
    except Exception:
        return None


def _decrypt_payload(payload_b64: str, key: bytes | None) -> str | None:
    if not HAS_AESGCM or key is None:
        return None
    try:
        raw = base64.b64decode(payload_b64)
        iv = raw[3:15]
        ciphertext = raw[15:]
        return AESGCM(key).decrypt(iv, ciphertext, None).decode("utf-8", errors="ignore")
    except Exception:
        return None


# --------------------------------------------------------------------- paths
def _candidate_roots() -> dict[str, Path]:
    home = Path.home()
    roots: dict[str, Path] = {}

    if sys.platform == "win32":
        appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        roots.update(
            {
                "Discord": appdata / "discord",
                "Discord Canary": appdata / "discordcanary",
                "Discord PTB": appdata / "discordptb",
                "Discord Dev": appdata / "discorddevelopment",
                "Chrome": local / "Google" / "Chrome" / "User Data" / "Default",
                "Edge": local / "Microsoft" / "Edge" / "User Data" / "Default",
                "Brave": local / "BraveSoftware" / "Brave-Browser" / "User Data" / "Default",
                "Vivaldi": local / "Vivaldi" / "User Data" / "Default",
                "Opera": appdata / "Opera Software" / "Opera Stable",
                "Opera GX": appdata / "Opera Software" / "Opera GX Stable",
            }
        )
    elif sys.platform == "darwin":
        support = home / "Library" / "Application Support"
        roots.update(
            {
                "Discord": support / "discord",
                "Discord Canary": support / "discordcanary",
                "Discord PTB": support / "discordptb",
                "Chrome": support / "Google" / "Chrome" / "Default",
                "Edge": support / "Microsoft Edge" / "Default",
                "Brave": support / "BraveSoftware" / "Brave-Browser" / "Default",
                "Vivaldi": support / "Vivaldi" / "Default",
            }
        )
    else:
        config = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
        roots.update(
            {
                "Discord": config / "discord",
                "Discord Canary": config / "discordcanary",
                "Discord PTB": config / "discordptb",
                "Chrome": config / "google-chrome" / "Default",
                "Chromium": config / "chromium" / "Default",
                "Edge": config / "microsoft-edge" / "Default",
                "Brave": config / "BraveSoftware" / "Brave-Browser" / "Default",
                "Vivaldi": config / "vivaldi" / "Default",
                "Opera": config / "opera",
            }
        )

    return {name: path for name, path in roots.items() if path.exists()}


def _leveldb_dirs(root: Path) -> list[Path]:
    candidates = [
        root / "Local Storage" / "leveldb",
        root / "leveldb",
        root / "IndexedDB",
        root.parent / "Local Storage" / "leveldb",
    ]
    return [path for path in candidates if path.is_dir()]


def _local_state(root: Path) -> Path | None:
    candidates = [root / "Local State", root.parent / "Local State", root.parent.parent / "Local State"]
    for path in candidates:
        if path.is_file():
            return path
    return None


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def find_tokens(on_status=None) -> list[FoundToken]:
    """Scan local Discord/browser storage and return validated tokens."""
    status = on_status or (lambda _message: None)
    found: dict[str, FoundToken] = {}

    for source, root in _candidate_roots().items():
        status(f"Scanning {source}…")
        key = _master_key(_local_state(root)) if _local_state(root) else None

        for leveldb in _leveldb_dirs(root):
            files = glob.glob(str(leveldb / "*.ldb")) + glob.glob(str(leveldb / "*.log"))
            for filename in files:
                content = _read_text(Path(filename))
                if not content:
                    continue

                candidates: list[str] = []
                for match in ENCRYPTED_RE.findall(content):
                    decrypted = _decrypt_payload(match, key)
                    if decrypted:
                        candidates.append(decrypted)
                candidates.extend(PLAIN_TOKEN_RE.findall(content))
                candidates.extend(MFA_TOKEN_RE.findall(content))

                for token in candidates:
                    token = token.strip().strip('"')
                    if token in found or not token:
                        continue
                    profile = _validate(token)
                    if not profile:
                        continue
                    found[token] = FoundToken(
                        source=source,
                        token=token,
                        username=str(profile.get("username") or profile.get("global_name") or "Discord user"),
                        user_id=str(profile.get("id") or user_id_from_token(token)),
                    )

    return list(found.values())
