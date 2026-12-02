#!/usr/bin/env python3
"""Native messaging host for the Virtual Location Chrome extension.

Chrome speaks a simple framing on stdin/stdout: a 4-byte little-endian length
followed by that many bytes of UTF-8 JSON. This host answers one question —
"what is the location currently applied?" — and refuses anything else.

It reads the applied point from the unprivileged client side of the daemon API
(``GetStatus`` needs no authorisation) rather than touching ``/etc``, so the host
itself does not need any privilege. It also **applies nothing**: the extension can
read the mock, never change it. The only way to change the system location stays
the GUI and its polkit prompt.

The calling extension is verified by Chrome against
``~/.config/google-chrome/NativeMessagingHosts/<name>.json`` -> ``allowed_origins``
before this process is even spawned, so there is no origin argument to trust here.
"""

from __future__ import annotations

import json
import os
import struct
import sys

MAX_MESSAGE_BYTES = 1024 * 1024

#: Keep the import path independent of the launcher used by the manifest.
_HERE = os.path.dirname(os.path.abspath(__file__))
_LIB = os.environ.get("VLOCATION_LIBDIR", "/usr/share/vlocation")
for candidate in (_LIB, os.path.join(_HERE, "..", "..", "src")):
    resolved = os.path.abspath(candidate)
    if os.path.isdir(os.path.join(resolved, "vlocation")) and resolved not in sys.path:
        sys.path.insert(0, resolved)


def read_message() -> dict | None:
    raw = sys.stdin.buffer.read(4)
    if len(raw) < 4:
        return None
    (length,) = struct.unpack("<I", raw)
    if length == 0 or length > MAX_MESSAGE_BYTES:
        return None
    payload = sys.stdin.buffer.read(length)
    if len(payload) < length:
        return None
    try:
        return json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def send_message(message: dict) -> None:
    body = json.dumps(message, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(struct.pack("<I", len(body)))
    sys.stdout.buffer.write(body)
    sys.stdout.buffer.flush()


def get_status() -> dict:
    """Read the applied location without any privilege."""

    try:
        from vlocation.backend.client import DaemonClient, DaemonError
    except Exception as exc:  # noqa: BLE001 - report, never crash the host
        return {"ok": False, "error": f"import failed: {exc}"}

    try:
        status = DaemonClient().status()
    except DaemonError as exc:
        return {"ok": False, "error": str(exc), "unavailable": exc.unavailable}

    return {
        "ok": True,
        "applied": bool(status.applied),
        "latitude": status.latitude,
        "longitude": status.longitude,
        "accuracy": status.accuracy,
        "altitude": status.altitude,
    }


def handle(message: dict) -> dict:
    command = str(message.get("command", "")).strip()
    if command == "status":
        return get_status()
    if command == "ping":
        return {"ok": True, "version": 1}
    return {"ok": False, "error": f"unknown command: {command!r}"}


def main() -> int:
    while True:
        message = read_message()
        if message is None:
            return 0
        try:
            send_message(handle(message))
        except Exception as exc:  # noqa: BLE001 - a broken reply must not hang Chrome
            send_message({"ok": False, "error": f"handler crashed: {exc}"})


if __name__ == "__main__":
    sys.exit(main())
