"""Readback verification through the exact path applications use.

A mock is only real when a normal client sees it. This module opens a GeoClue
client, asks for a location, and compares what comes back against what we asked
for. Two failure modes matter and are reported distinctly:

* the GNOME location master switch is off -> GeoClue's agent reports a max
  accuracy of zero and ``Start()`` is refused with ``AccessDenied``
* the mock was written but something out-ranks it -> the returned point is far
  from the requested one

Never infer success from a config file. Sarab Desktop makes the same point in
its own UX contract, and it is right.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Optional

import dbus
import dbus.mainloop.glib
from gi.repository import GLib

log = logging.getLogger(__name__)

GEOCLUE_BUS = "org.freedesktop.GeoClue2"
MANAGER_PATH = "/org/freedesktop/GeoClue2/Manager"
MANAGER_IFACE = "org.freedesktop.GeoClue2.Manager"
CLIENT_IFACE = "org.freedesktop.GeoClue2.Client"
LOCATION_IFACE = "org.freedesktop.GeoClue2.Location"
PROPS_IFACE = "org.freedesktop.DBus.Properties"


@dataclass
class Reading:
    """One measurement of what the system actually reports."""

    latitude: float
    longitude: float
    accuracy: float
    altitude: Optional[float] = None
    description: Optional[str] = None

    def distance_to(self, other_lat: float, other_lon: float) -> float:
        return _haversine(self.latitude, self.longitude, other_lat, other_lon)


@dataclass
class Verification:
    ok: bool
    reading: Optional[Reading] = None
    distance_metres: Optional[float] = None
    reason: str = ""
    location_switch_off: bool = False
    unavailable: bool = False


def read_system_location(timeout: float = 12.0) -> tuple[Optional[Reading], str, bool, bool]:
    """Fetch what GeoClue hands to ordinary applications.

    Returns ``(reading, reason, location_switch_off, unavailable)``.
    """

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)

    try:
        bus = dbus.SystemBus()
    except dbus.DBusException as exc:
        return None, f"system bus unavailable: {exc}", False, True

    client_path: Optional[str] = None
    manager = None
    try:
        proxy = bus.get_object(GEOCLUE_BUS, MANAGER_PATH)
        manager = dbus.Interface(proxy, MANAGER_IFACE)
        client_path = str(manager.CreateClient())

        client = bus.get_object(GEOCLUE_BUS, client_path)
        client_iface = dbus.Interface(client, CLIENT_IFACE)
        client_props = dbus.Interface(client, PROPS_IFACE)

        # EXACT (8) is required: the static source only stops scrambling the
        # coordinates at that level, and a scrambled answer would look like a
        # wrong mock rather than a coarser one.
        try:
            client_props.Set(CLIENT_IFACE, "RequestedAccuracyLevel", dbus.UInt32(8))
        except dbus.DBusException:
            pass
        try:
            client_props.Set(CLIENT_IFACE, "DesktopId", "io.github.kreeli.VirtualLocation")
        except dbus.DBusException:
            pass

        try:
            client_iface.Start()
        except dbus.DBusException as exc:
            message = exc.get_dbus_message() or str(exc)
            switch_off = "disabled for" in message.lower() or "AccessDenied" in (
                exc.get_dbus_name() or ""
            )
            return None, message, switch_off, False

        return _await_reading(bus, client_iface, timeout)
    except dbus.DBusException as exc:
        return None, exc.get_dbus_message() or str(exc), False, False
    finally:
        if manager is not None and client_path:
            try:
                manager.DeleteClient(dbus.ObjectPath(client_path))
            except dbus.DBusException:
                pass


def _await_reading(
    bus: dbus.Bus, client_iface: dbus.Interface, timeout: float
) -> tuple[Optional[Reading], str, bool, bool]:
    """Run a nested main loop until ``LocationUpdated`` or the timeout."""

    loop = GLib.MainLoop()
    outcome: dict[str, object] = {}

    def on_location_updated(_old, new_path) -> None:
        try:
            location = bus.get_object(GEOCLUE_BUS, new_path)
            props = dbus.Interface(location, PROPS_IFACE)
            outcome["reading"] = Reading(
                latitude=float(props.Get(LOCATION_IFACE, "Latitude")),
                longitude=float(props.Get(LOCATION_IFACE, "Longitude")),
                accuracy=float(props.Get(LOCATION_IFACE, "Accuracy")),
                altitude=_optional_float(props, LOCATION_IFACE, "Altitude"),
                description=_optional_string(props, LOCATION_IFACE, "Description"),
            )
        except dbus.DBusException as exc:
            outcome["error"] = exc.get_dbus_message() or str(exc)
        finally:
            loop.quit()

    client_iface.connect_to_signal("LocationUpdated", on_location_updated)

    deadline_hit: dict[str, bool] = {}

    def on_timeout() -> bool:
        deadline_hit["yes"] = True
        loop.quit()
        return GLib.SOURCE_REMOVE

    source_id = GLib.timeout_add(int(timeout * 1000), on_timeout)
    try:
        loop.run()
    finally:
        if not deadline_hit:
            GLib.source_remove(source_id)
        try:
            client_iface.Stop()
        except dbus.DBusException:
            pass

    reading = outcome.get("reading")
    if isinstance(reading, Reading):
        return reading, "", False, False
    if "error" in outcome:
        return None, str(outcome["error"]), False, False
    return None, "GeoClue did not return a location in time", False, False


def _optional_float(props: dbus.Interface, iface: str, name: str) -> Optional[float]:
    try:
        value = float(props.Get(iface, name))
    except (dbus.DBusException, ValueError, TypeError):
        return None
    # GeoClue encodes "unknown" as DBL_MAX / -DBL_MAX.
    if math.isinf(value) or abs(value) > 1e300:
        return None
    return value


def _optional_string(props: dbus.Interface, iface: str, name: str) -> Optional[str]:
    try:
        return str(props.Get(iface, name))
    except dbus.DBusException:
        return None


def verify(
    expected_latitude: float,
    expected_longitude: float,
    expected_accuracy: float,
    timeout: float = 12.0,
    slack_metres: float = 50.0,
) -> Verification:
    """Compare the system reading against the requested point.

    ``slack_metres`` absorbs the difference between our reported accuracy and
    where GeoClue snapped the point; 50 m is generous but still catches a real
    fix winning over the mock (which is usually kilometres away).
    """

    reading, reason, switch_off, unavailable = read_system_location(timeout=timeout)
    if reading is None:
        return Verification(
            ok=False,
            reason=reason,
            location_switch_off=switch_off,
            unavailable=unavailable,
        )

    distance = _haversine(
        expected_latitude, expected_longitude, reading.latitude, reading.longitude
    )
    # Distance plus the reading's own uncertainty is the honest bound.
    tolerance = max(slack_metres, reading.accuracy + expected_accuracy)
    ok = distance <= tolerance

    return Verification(
        ok=ok,
        reading=reading,
        distance_metres=distance,
        reason="" if ok else f"system reports a point {distance:.0f} m away",
    )


def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6_371_008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(h)))
