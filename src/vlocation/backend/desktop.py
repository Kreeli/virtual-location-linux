"""Desktop-session facts the root daemon cannot observe.

The GNOME location master switch lives in the logged-in user's dconf database.
A root daemon asking ``gsettings`` reads *root's* dconf and gets the schema
default, which is why the daemon reports this field as unknown and this module —
running inside the user's session, with the user's bus and dconf — answers it.

Keeping this separate also means the UI never has to know how the value is
obtained, and the check can be unit-tested by faking a command runner.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from typing import Optional

log = logging.getLogger(__name__)

SCHEMA = "org.gnome.system.location"
KEY = "enabled"


def gnome_location_enabled() -> Optional[bool]:
    """Return the user's location master switch, or ``None`` if unknowable.

    ``None`` is a real answer here: on a non-GNOME desktop there is no such
    schema and the question does not apply.
    """

    executable = shutil.which("gsettings")
    if executable is None:
        return None

    try:
        completed = subprocess.run(
            [executable, "get", SCHEMA, KEY],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.debug("gsettings failed: %s", exc)
        return None

    if completed.returncode != 0:
        # Schema absent (non-GNOME session) or no dconf: nothing to report.
        log.debug("gsettings rc=%s: %s", completed.returncode, completed.stderr.strip())
        return None

    value = completed.stdout.strip().lower()
    if value in ("true", "1", "yes"):
        return True
    if value in ("false", "0", "no"):
        return False
    return None


def has_location_schema() -> bool:
    """Whether this session has the GNOME location schema at all."""

    executable = shutil.which("gsettings")
    if executable is None:
        return False
    try:
        completed = subprocess.run(
            [executable, "list-schemas"],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return SCHEMA in completed.stdout.split()


def open_location_settings() -> bool:
    """Open the GNOME privacy panel. Returns whether a launcher was started."""

    candidates = (
        ["gnome-control-center", "privacy"],
        ["gnome-control-center", "location"],
        ["gnome-control-center"],
    )
    for command in candidates:
        if shutil.which(command[0]) is None:
            continue
        try:
            subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        except OSError:
            continue
    return False
