"""Shared constants for the Virtual Location for Linux stack.

Two processes use this module:

* the unprivileged GUI            (``vlocation-for-linux``)
* the privileged helper daemon    (``vlocationd``)

Keeping the identifiers in one place stops the two halves from drifting.
"""

from __future__ import annotations

import os

# --------------------------------------------------------------------------
# Identity
# --------------------------------------------------------------------------

APP_ID = "io.github.kreeli.VirtualLocation"
APP_NAME = "Virtual Location"
APP_SLUG = "vlocation-for-linux"
APP_VERSION = "1.0.0"
APP_URL = "https://github.com/Kreeli/virtual-location-linux"

#: Attribution for the design this port follows.
UPSTREAM_NAME = "Sarab"
UPSTREAM_URL = "https://github.com/TheMRVX/sarab"
UPSTREAM_GUI_URL = "https://github.com/Kreeli/sarab-desktop"

# --------------------------------------------------------------------------
# D-Bus surface between GUI and daemon
# --------------------------------------------------------------------------

DAEMON_BUS_NAME = "io.github.kreeli.VirtualLocation.Daemon"
DAEMON_OBJECT_PATH = "/io/github/kreeli/VirtualLocation/Daemon"
DAEMON_INTERFACE = "io.github.kreeli.VirtualLocation.Daemon"
DAEMON_SERVICE_FILE = "/usr/share/dbus-1/system-services/io.github.kreeli.VirtualLocation.Daemon.service"

#: polkit action ids and the implicit authorisations they carry.
POLKIT_ACTION_APPLY = "io.github.kreeli.VirtualLocation.apply"
POLKIT_ACTION_CLEAR = "io.github.kreeli.VirtualLocation.clear"
POLKIT_ACTION_BACKEND = "io.github.kreeli.VirtualLocation.backend"

# --------------------------------------------------------------------------
# Files the daemon owns
# --------------------------------------------------------------------------

#: Optional filesystem root override. Set ``VLOCATION_ROOT`` to run the whole
#: privileged stack against a sandbox tree — that is how the daemon's write,
#: backup and restore logic is tested without root, and it changes nothing on
#: a normal installation where the variable is unset.
ROOT_PREFIX = os.environ.get("VLOCATION_ROOT", "").rstrip("/")


def under_root(path: str) -> str:
    """Prefix an absolute system path with :data:`ROOT_PREFIX` when set."""

    return f"{ROOT_PREFIX}{path}" if ROOT_PREFIX else path


#: GeoClue reads its static location from exactly this path.
GEOLOCATION_PATH = under_root("/etc/geolocation")

#: Drop-in that turns the static source on and every live source off.
GEOCLUE_CONF_DIR = under_root("/etc/geoclue/conf.d")
GEOCLUE_DROPIN_PATH = f"{GEOCLUE_CONF_DIR}/90-vlocation.conf"

#: Where the daemon records what it changed so uninstall can restore it.
STATE_DIR = under_root("/var/lib/vlocation")
BACKUP_DIR = f"{STATE_DIR}/backup"
MANIFEST_PATH = f"{STATE_DIR}/manifest.json"

GEOCLUE_UNIT = "geoclue.service"
GNOME_LOCATION_SCHEMA = "org.gnome.system.location"
GNOME_LOCATION_KEY = "enabled"

# --------------------------------------------------------------------------
# GeoClue accuracy levels (mirrors GClueAccuracyLevel)
# --------------------------------------------------------------------------

ACCURACY_NONE = 0
ACCURACY_COUNTRY = 1
ACCURACY_CITY = 4
ACCURACY_NEIGHBORHOOD = 5
ACCURACY_STREET = 6
ACCURACY_EXACT = 8

#: The static source only stops scrambling coordinates at EXACT.
REQUIRED_ACCURACY_LEVEL = ACCURACY_EXACT

# --------------------------------------------------------------------------
# Sanity limits
# --------------------------------------------------------------------------

MAX_FAVOURITES = 200
MAX_NAME_LENGTH = 120
MAX_LOG_ENTRIES = 500
DEFAULT_DRIFT_RADIUS = 0.0

#: Range checks applied by both the GUI and the daemon.
LATITUDE_RANGE = (-90.0, 90.0)
LONGITUDE_RANGE = (-180.0, 180.0)
ALTITUDE_RANGE = (-500.0, 12000.0)
ACCURACY_RANGE = (1.0, 100000.0)
