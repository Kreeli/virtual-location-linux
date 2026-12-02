"""Client side of the daemon D-Bus contract.

The GUI is unprivileged. It never writes to ``/etc``; it asks the daemon, and
the daemon asks polkit. Everything in this module is therefore allowed to fail
gracefully: if the daemon is missing the UI still opens and explains why.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Optional

import dbus
import dbus.mainloop.glib

from ..constants import (
    DAEMON_BUS_NAME,
    DAEMON_INTERFACE,
    DAEMON_OBJECT_PATH,
)

log = logging.getLogger(__name__)


class DaemonError(Exception):
    """A helper call failed. ``cancelled`` distinguishes a user cancel."""

    def __init__(self, message: str, *, cancelled: bool = False, unavailable: bool = False) -> None:
        super().__init__(message)
        self.cancelled = cancelled
        self.unavailable = unavailable


@dataclass
class Status:
    """Mirror of the daemon's status payload with safe defaults."""

    version: str = "unknown"
    applied: bool = False
    geolocation_present: bool = False
    dropin_present: bool = False
    geoclue_active: bool = False
    geoclue_enabled: bool = False
    service_state: str = "unknown"
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    altitude: Optional[float] = None
    accuracy: Optional[float] = None
    applied_at: Optional[float] = None
    gnome_location_enabled: Optional[bool] = None
    helper_root: bool = False

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "Status":
        known = {name for name in cls.__dataclass_fields__}
        return cls(**{key: value for key, value in payload.items() if key in known})

    @property
    def has_point(self) -> bool:
        return self.latitude is not None and self.longitude is not None


class DaemonClient:
    """Thin, synchronous wrapper. Call from a worker thread, not the UI thread."""

    def __init__(self) -> None:
        dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
        self._bus: Optional[dbus.bus.BusConnection] = None
        self._iface: Optional[dbus.Interface] = None

    # -- connection -------------------------------------------------------

    def _connect(self) -> dbus.Interface:
        if self._iface is not None:
            return self._iface
        try:
            self._bus = dbus.SystemBus()
            proxy = self._bus.get_object(
                DAEMON_BUS_NAME, DAEMON_OBJECT_PATH, introspect=False
            )
            self._iface = dbus.Interface(proxy, DAEMON_INTERFACE)
            return self._iface
        except dbus.DBusException as exc:
            self._iface = None
            raise DaemonError(
                f"helper daemon is not reachable: {exc.get_dbus_message() or exc}",
                unavailable=True,
            ) from exc

    def _call(self, method: str, *args: Any) -> dict[str, Any]:
        iface = self._connect()
        try:
            raw = getattr(iface, method)(*args, timeout=300)
        except dbus.DBusException as exc:
            name = exc.get_dbus_name() or ""
            message = exc.get_dbus_message() or str(exc)

            if "Cancelled" in name or "Dismissed" in name or "NotAuthorized" in name:
                raise DaemonError("authentication was cancelled", cancelled=True) from exc
            if "ServiceUnknown" in name or "NameHasNoOwner" in name:
                self._iface = None
                raise DaemonError(
                    "helper daemon is not running", unavailable=True
                ) from exc
            # Bus activation failures surface as generic errors; treat them as
            # "daemon missing" so the UI offers the repair page instead of a
            # cryptic string.
            if "not provided by any .service files" in message:
                self._iface = None
                raise DaemonError(
                    "helper daemon is not installed", unavailable=True
                ) from exc
            raise DaemonError(message) from exc

        if isinstance(raw, str) and raw:
            return json.loads(raw)
        return {}

    # -- exported calls ---------------------------------------------------

    def status(self) -> Status:
        return Status.from_payload(self._call("GetStatus"))

    def apply(self, latitude: float, longitude: float, altitude: float, accuracy: float) -> Status:
        return Status.from_payload(
            self._call(
                "Apply",
                dbus.Double(latitude),
                dbus.Double(longitude),
                dbus.Double(altitude),
                dbus.Double(accuracy),
            )
        )

    def clear(self) -> Status:
        return Status.from_payload(self._call("Clear"))

    def repair(self) -> Status:
        return Status.from_payload(self._call("Repair"))

    def version(self) -> str:
        # Version returns a bare version string, not the JSON payload every
        # other method returns, so it uses the raw call path.
        iface = self._connect()
        try:
            return str(iface.Version(timeout=30))
        except dbus.DBusException:
            return "unknown"
