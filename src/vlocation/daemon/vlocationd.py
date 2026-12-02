#!/usr/bin/env python3
"""vlocationd — privileged helper for Virtual Location for Linux.

Why this process exists
-----------------------
The GUI runs as the logged-in user and never touches ``/etc``. Everything that
needs root happens here, behind a polkit prompt:

* atomically rewrite ``/etc/geolocation`` (the four-line file GeoClue's static
  source reads)
* install a ``conf.d`` drop-in that enables that static source and disables
  every live source, so a real Wi-Fi or GeoIP fix cannot out-rank the mock
* restart ``geoclue.service`` so the change is picked up immediately
* keep a manifest plus backups so "uninstall" restores the original state

``/etc/geolocation`` format, as parsed by ``gclue-static-source.c``:
line 1 latitude, line 2 longitude, line 3 altitude (metres), line 4 accuracy
(metres). Blank lines and ``#`` comments are skipped. A malformed line clears
the location entirely, so this daemon validates before it writes and writes via
an atomic rename to prevent a partial file ever being observed.

Run it under systemd as root; there is no other supported mode.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

from vlocation.constants import (
    ACCURACY_RANGE,
    ALTITUDE_RANGE,
    APP_VERSION,
    BACKUP_DIR,
    DAEMON_BUS_NAME,
    DAEMON_INTERFACE,
    DAEMON_OBJECT_PATH,
    GEOCLUE_CONF_DIR,
    GEOCLUE_DROPIN_PATH,
    GEOCLUE_UNIT,
    GEOLOCATION_PATH,
    GNOME_LOCATION_KEY,
    GNOME_LOCATION_SCHEMA,
    MANIFEST_PATH,
    POLKIT_ACTION_APPLY,
    POLKIT_ACTION_BACKEND,
    POLKIT_ACTION_CLEAR,
    STATE_DIR,
)
from vlocation.coords import Coordinates, is_valid

LOOP: Optional[GLib.MainLoop] = None


# --------------------------------------------------------------------------
# Logging — journald picks up stderr, so keep it simple and structured
# --------------------------------------------------------------------------


def log(level: str, message: str) -> None:
    print(f"vlocationd[{level}] {message}", file=sys.stderr, flush=True)


# --------------------------------------------------------------------------
# Errors that map onto D-Bus error names
# --------------------------------------------------------------------------


class HelperError(dbus.exceptions.DBusException):
    """A failure the client should see as a named D-Bus error.

    Inheriting from :class:`dbus.exceptions.DBusException` matters: raising a
    plain Python exception inside an exported method makes dbus-python wrap it
    as ``org.freedesktop.DBus.Python.<traceback>`` and the client receives a
    stack trace instead of the message we wrote.
    """

    dbus_name = "io.github.kreeli.VirtualLocation.Error.Failed"

    def __init__(self, message: str) -> None:
        super().__init__(message, name=self.dbus_name)


class InvalidLocation(HelperError):
    dbus_name = "io.github.kreeli.VirtualLocation.Error.InvalidLocation"


class NotAuthorized(HelperError):
    dbus_name = "io.github.kreeli.VirtualLocation.Error.NotAuthorized"


class BackendUnavailable(HelperError):
    dbus_name = "io.github.kreeli.VirtualLocation.Error.BackendUnavailable"


# --------------------------------------------------------------------------
# polkit
# --------------------------------------------------------------------------

_POLKIT_NAME = "org.freedesktop.PolicyKit1"
_POLKIT_PATH = "/org/freedesktop/PolicyKit1/Authority"
_POLKIT_IFACE = "org.freedesktop.PolicyKit1.Authority"


def check_authorization(action_id: str, sender: str) -> None:
    """Ask polkit whether ``sender`` may perform ``action_id``.

    ``AllowUserInteraction`` is TRUE so the user gets the normal desktop
    authentication dialog rather than a silent denial. When polkit itself is
    unreachable we fail closed — a helper that silently skips its own
    authorisation check is worse than one that stops.
    """

    from vlocation.constants import ROOT_PREFIX

    if ROOT_PREFIX:
        # Sandbox root (VLOCATION_ROOT) is a test fixture with no polkit and no
        # real /etc. Skipping the check here cannot widen anything on a live
        # system, because that variable is never set there.
        log("info", f"sandbox root active, skipping polkit for {action_id}")
        return

    try:
        bus = dbus.SystemBus()
        proxy = bus.get_object(_POLKIT_NAME, _POLKIT_PATH, introspect=False)
        authority = dbus.Interface(proxy, _POLKIT_IFACE)

        # polkit wants the caller's PID; the bus daemon knows it authoritatively.
        dbus_proxy = bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus")
        pid = int(
            dbus_proxy.GetConnectionUnixProcessID(
                dbus.String(sender), dbus_interface="org.freedesktop.DBus"
            )
        )
        # polkit's signature is (sa{sv}), so the variant map must be built as
        # a{sv} with each value wrapped. A plain dict of ints infers as a{su}
        # and the call is rejected with InvalidArgs before any check happens.
        subject = (
            "unix-process",
            dbus.Dictionary(
                {
                    "pid": dbus.UInt32(pid),
                    "start-time": dbus.UInt64(0),
                },
                signature="sv",
            ),
        )
        # An empty Python dict carries no type information, and dbus-python
        # refuses to guess a signature for it, so the call dies before polkit
        # ever sees it. The parameter is a{ss}; say so explicitly.
        details = dbus.Dictionary({}, signature="ss")
        flags = dbus.UInt32(1)  # AllowUserInteraction
        cancellation_id = ""

        result = authority.CheckAuthorization(
            subject, action_id, details, flags, cancellation_id,
            timeout=300,
        )
        authorized = bool(result[0])
        if not authorized:
            raise NotAuthorized(
                f"polkit denied {action_id}: {result[1] if len(result) > 1 else 'not authorized'}"
            )
    except dbus.DBusException as exc:
        name = exc.get_dbus_name() or ""
        if "Cancelled" in name or "NotAuthorized" in name or "Dismissed" in name:
            raise NotAuthorized("authentication was cancelled") from exc
        # polkit absent or broken: refuse rather than silently allow.
        raise NotAuthorized(f"could not verify authorization: {exc}") from exc


# --------------------------------------------------------------------------
# Atomic file helpers
# --------------------------------------------------------------------------


def atomic_write_text(path: str, content: str, mode: int = 0o644) -> None:
    """Write ``content`` then rename into place, never exposing a partial file."""

    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".vlocation-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def run(command: list[str], timeout: int = 60) -> tuple[int, str, str]:
    """Run a command, capturing output. Never raises on a non-zero exit."""

    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return completed.returncode, completed.stdout, completed.stderr
    except FileNotFoundError as exc:
        return 127, "", str(exc)
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout}s: {' '.join(command)}"


# --------------------------------------------------------------------------
# Manifest — what this daemon changed, so it can be undone
# --------------------------------------------------------------------------


@dataclass
class Manifest:
    version: str = APP_VERSION
    installed_at: float = field(default_factory=time.time)
    had_geolocation: bool = False
    had_dropin: bool = False
    backup_geolocation: Optional[str] = None
    backup_dropin: Optional[str] = None
    applied: bool = False
    applied_at: Optional[float] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    altitude: Optional[float] = None
    accuracy: Optional[float] = None

    @classmethod
    def load(cls) -> "Manifest":
        try:
            raw = json.loads(Path(MANIFEST_PATH).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return cls()
        known = {name for name in cls.__dataclass_fields__}
        return cls(**{key: value for key, value in raw.items() if key in known})

    def save(self) -> None:
        atomic_write_text(
            MANIFEST_PATH,
            json.dumps(asdict(self), indent=2, sort_keys=True) + "\n",
            mode=0o600,
        )


def ensure_state_dirs() -> None:
    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
    os.makedirs(BACKUP_DIR, mode=0o700, exist_ok=True)


# --------------------------------------------------------------------------
# GeoClue backend
# --------------------------------------------------------------------------

DROPIN_TEMPLATE = """\
# Managed by Virtual Location for Linux ({version}).
# Removed automatically when the package is uninstalled.
#
# The static source reads {geolocation} and reports it as a real fix.
# Every other source is disabled so a live Wi-Fi/GeoIP fix cannot win.
# Deleting this file and restarting geoclue restores default behaviour.

[static-source]
enable=true

[wifi]
enable=false

[3g]
enable=false

[cdma]
enable=false

[modem-gps]
enable=false

[network-nmea]
enable=false

[compass]
enable=false
"""


class Backend:
    """Everything that touches GeoClue lives here."""

    def __init__(self) -> None:
        self.manifest = Manifest.load()

    # -- inspection -------------------------------------------------------

    def status(self) -> dict[str, Any]:
        active, _, _ = run(["systemctl", "is-active", GEOCLUE_UNIT], timeout=10)
        enabled, _, _ = run(["systemctl", "is-enabled", GEOCLUE_UNIT], timeout=10)
        geolocation_exists = os.path.exists(GEOLOCATION_PATH)
        dropin_exists = os.path.exists(GEOCLUE_DROPIN_PATH)

        return {
            "version": APP_VERSION,
            "applied": bool(self.manifest.applied),
            "geolocation_present": geolocation_exists,
            "dropin_present": dropin_exists,
            "geoclue_active": active == 0,
            "geoclue_enabled": enabled == 0,
            "service_state": _read_unit_state(GEOCLUE_UNIT),
            "latitude": self.manifest.latitude,
            "longitude": self.manifest.longitude,
            "altitude": self.manifest.altitude,
            "accuracy": self.manifest.accuracy,
            "applied_at": self.manifest.applied_at,
            "gnome_location_enabled": self._gnome_location_enabled(),
            "helper_root": os.geteuid() == 0,
        }

    def _gnome_location_enabled(self) -> Optional[bool]:
        """Always ``None``: this daemon cannot answer the question honestly.

        The switch lives in the *logged-in user's* dconf database. This process
        runs as root under systemd, so ``gsettings`` here reads root's dconf and
        returns the schema default (``false``) no matter what the user chose —
        reporting that would be worse than reporting nothing. The GUI runs as
        the user and fills this field in; see ``ui.pages`` and
        ``backend.desktop``.
        """

        return None

    # -- mutation ---------------------------------------------------------

    def apply(
        self,
        latitude: float,
        longitude: float,
        altitude: float,
        accuracy: float,
    ) -> dict[str, Any]:
        self._validate(latitude, longitude, altitude, accuracy)
        ensure_state_dirs()
        self._take_backups()

        atomic_write_text(
            GEOLOCATION_PATH,
            f"{latitude:.8f}\n{longitude:.8f}\n{altitude:.2f}\n{accuracy:.2f}\n",
            mode=0o644,
        )
        atomic_write_text(
            GEOCLUE_DROPIN_PATH,
            DROPIN_TEMPLATE.format(version=APP_VERSION, geolocation=GEOLOCATION_PATH),
            mode=0o644,
        )

        self._restart_geoclue()

        self.manifest.applied = True
        self.manifest.applied_at = time.time()
        self.manifest.latitude = latitude
        self.manifest.longitude = longitude
        self.manifest.altitude = altitude
        self.manifest.accuracy = accuracy
        self.manifest.save()

        log("info", f"applied {latitude:.6f},{longitude:.6f} ±{accuracy:.0f}m")
        return self.status()

    def clear(self) -> dict[str, Any]:
        """Stop mocking and put the machine back the way it was found."""

        for path, existed in (
            (GEOLOCATION_PATH, self.manifest.had_geolocation),
            (GEOCLUE_DROPIN_PATH, self.manifest.had_dropin),
        ):
            if existed:
                backup = self._backup_path(path)
                if os.path.exists(backup):
                    shutil.copy2(backup, path)
                    continue
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass

        self._restart_geoclue()

        self.manifest.applied = False
        self.manifest.applied_at = None
        self.manifest.latitude = None
        self.manifest.longitude = None
        self.manifest.altitude = None
        self.manifest.accuracy = None
        self.manifest.save()

        log("info", "cleared virtual location")
        return self.status()

    def reinstall(self) -> dict[str, Any]:
        """Rewrite the drop-in without touching the current coordinates."""

        ensure_state_dirs()
        atomic_write_text(
            GEOCLUE_DROPIN_PATH,
            DROPIN_TEMPLATE.format(version=APP_VERSION, geolocation=GEOLOCATION_PATH),
            mode=0o644,
        )
        self._restart_geoclue()
        return self.status()

    # -- internals --------------------------------------------------------

    @staticmethod
    def _validate(
        latitude: float, longitude: float, altitude: float, accuracy: float
    ) -> None:
        if not is_valid(float(latitude), float(longitude)):
            raise InvalidLocation(f"latitude/longitude out of range: {latitude}, {longitude}")
        if not ALTITUDE_RANGE[0] <= altitude <= ALTITUDE_RANGE[1]:
            raise InvalidLocation(f"altitude out of range: {altitude}")
        if not ACCURACY_RANGE[0] <= accuracy <= ACCURACY_RANGE[1]:
            raise InvalidLocation(f"accuracy out of range: {accuracy}")

    @staticmethod
    def _backup_path(path: str) -> str:
        return os.path.join(BACKUP_DIR, os.path.basename(path) + ".orig")

    def _take_backups(self) -> None:
        """Record the pristine file contents exactly once."""

        for path, existed_key, backup_key in (
            (GEOLOCATION_PATH, "had_geolocation", "backup_geolocation"),
            (GEOCLUE_DROPIN_PATH, "had_dropin", "backup_dropin"),
        ):
            backup = self._backup_path(path)
            if os.path.exists(path):
                if not getattr(self.manifest, existed_key):
                    shutil.copy2(path, backup)
                setattr(self.manifest, existed_key, True)
                setattr(self.manifest, backup_key, backup)
            else:
                setattr(self.manifest, existed_key, False)
                setattr(self.manifest, backup_key, None)
        self.manifest.save()

    @staticmethod
    def _restart_geoclue() -> None:
        from vlocation.constants import ROOT_PREFIX

        if ROOT_PREFIX:
            # Sandboxed test root: there is no service manager to talk to, and
            # pretending there is would hide a real failure on a live system.
            log("info", "sandbox root active, skipping systemctl")
            return

        # reload first so a changed unit/conf is picked up, then restart because
        # GeoClue caches its config for the lifetime of the process.
        run(["systemctl", "daemon-reload"], timeout=30)
        code, _, err = run(["systemctl", "restart", GEOCLUE_UNIT], timeout=60)
        if code != 0:
            # Some images mask geoclue until first use; try a plain start.
            code2, _, err2 = run(["systemctl", "start", GEOCLUE_UNIT], timeout=60)
            if code2 != 0:
                raise BackendUnavailable(
                    f"could not restart {GEOCLUE_UNIT}: {err.strip() or err2.strip()}"
                )


def _read_unit_state(unit: str) -> str:
    code, out, _ = run(["systemctl", "show", "-p", "ActiveState", "-p", "UnitFileState",
                        "--value", unit], timeout=10)
    if code != 0:
        return "unknown"
    return " ".join(out.split())


# --------------------------------------------------------------------------
# D-Bus service
# --------------------------------------------------------------------------


class Daemon(dbus.service.Object):  # pragma: no cover - exercised on a live bus
    def __init__(self, bus: dbus.Bus) -> None:
        super().__init__(bus, DAEMON_OBJECT_PATH)
        self.backend = Backend()
        self.bus = bus

    # -- helpers ----------------------------------------------------------

    @staticmethod
    def _require_sender(sender: Optional[str]) -> str:
        if not sender:
            raise NotAuthorized("no sender on the bus call")
        return str(sender)

    @staticmethod
    def _as_float(value: Any, name: str) -> float:
        try:
            result = float(value)
        except (TypeError, ValueError) as exc:
            raise InvalidLocation(f"{name} is not a number: {value!r}") from exc
        if result != result or result in (float("inf"), float("-inf")):
            raise InvalidLocation(f"{name} is not finite: {value!r}")
        return result

    def _wrap(self, function: Callable[[], dict[str, Any]], **kwargs: Any) -> str:
        """Run ``function`` and serialise the result as JSON.

        Returning JSON keeps the D-Bus signature trivial (``s``) while letting
        the daemon grow new status fields without breaking older GUI builds.
        """

        try:
            return json.dumps(function(), sort_keys=True)
        except HelperError:
            raise
        except Exception as exc:  # noqa: BLE001 - translate anything into a bus error
            log("error", f"unhandled: {exc!r}")
            raise HelperError(str(exc)) from exc

    # -- exported methods -------------------------------------------------

    @dbus.service.method(DAEMON_INTERFACE, in_signature="", out_signature="s")
    def GetStatus(self, **kwargs: Any) -> str:
        """Read-only status; no authorisation needed so the GUI can draw itself."""

        return self._wrap(self.backend.status, **kwargs)

    @dbus.service.method(
        DAEMON_INTERFACE, in_signature="dddd", out_signature="s",
        sender_keyword="sender",
    )
    def Apply(self, latitude, longitude, altitude, accuracy,
              sender: Optional[str] = None) -> str:
        check_authorization(POLKIT_ACTION_APPLY, self._require_sender(sender))
        values = (
            self._as_float(latitude, "latitude"),
            self._as_float(longitude, "longitude"),
            self._as_float(altitude, "altitude"),
            self._as_float(accuracy, "accuracy"),
        )
        return self._wrap(lambda: self.backend.apply(*values))

    @dbus.service.method(
        DAEMON_INTERFACE, in_signature="", out_signature="s",
        sender_keyword="sender",
    )
    def Clear(self, sender: Optional[str] = None) -> str:
        check_authorization(POLKIT_ACTION_CLEAR, self._require_sender(sender))
        return self._wrap(self.backend.clear)

    @dbus.service.method(
        DAEMON_INTERFACE, in_signature="", out_signature="s",
        sender_keyword="sender",
    )
    def Repair(self, sender: Optional[str] = None) -> str:
        check_authorization(POLKIT_ACTION_BACKEND, self._require_sender(sender))
        return self._wrap(self.backend.reinstall)

    @dbus.service.method(DAEMON_INTERFACE, in_signature="", out_signature="s")
    def Version(self) -> str:
        return APP_VERSION

    @dbus.service.method(DAEMON_INTERFACE, in_signature="", out_signature="")
    def Quit(self) -> None:
        log("info", "quit requested")
        if LOOP is not None:
            GLib.idle_add(LOOP.quit)


# --------------------------------------------------------------------------
# Entry points
# --------------------------------------------------------------------------


def _install_signal_handlers() -> None:
    for signum in (2, 15):  # SIGINT, SIGTERM
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signum, _on_signal, signum)


def _on_signal(signum: int) -> bool:
    log("info", f"signal {signum}, exiting")
    if LOOP is not None:
        LOOP.quit()
    return GLib.SOURCE_REMOVE


def serve() -> int:
    global LOOP

    if os.geteuid() != 0:
        log("error", "must run as root (start via systemd)")
        return 1

    ensure_state_dirs()
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)

    bus = dbus.SystemBus()
    try:
        name = dbus.service.BusName(DAEMON_BUS_NAME, bus, do_not_queue=True)
    except dbus.exceptions.NameExistsException:
        log("error", f"{DAEMON_BUS_NAME} is already owned by another process")
        return 1

    daemon = Daemon(bus)
    log("info", f"serving {DAEMON_BUS_NAME} v{APP_VERSION} as pid {os.getpid()}")

    LOOP = GLib.MainLoop()
    _install_signal_handlers()
    try:
        LOOP.run()
    finally:
        daemon.remove_from_connection()
        del name

    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Virtual Location for Linux helper daemon")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    parser.add_argument(
        "--print-status",
        action="store_true",
        help="print status JSON and exit (diagnostics; needs root to be useful)",
    )
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="run offline checks and exit (no D-Bus, no writes)",
    )
    args = parser.parse_args(argv)

    if args.version:
        print(APP_VERSION)
        return 0

    if args.selftest:
        return _selftest()

    if args.print_status:
        print(json.dumps(Backend().status(), indent=2, sort_keys=True))
        return 0

    return serve()


def _selftest() -> int:
    """Cheap checks that do not touch the system."""

    failures: list[str] = []

    from vlocation.coords import parse_any

    if parse_any("51.5074,-0.1278") is None:
        failures.append("decimal pair parse failed")

    rendered = DROPIN_TEMPLATE.format(version=APP_VERSION, geolocation=GEOLOCATION_PATH)
    for required in ("[static-source]", "enable=true", "[wifi]", "enable=false"):
        if required not in rendered:
            failures.append(f"drop-in template missing {required!r}")

    try:
        Coordinates(91.0, 0.0)
        failures.append("latitude range check did not reject 91")
    except ValueError:
        pass

    try:
        Backup = Backend()  # noqa: N806 - instantiation check only
        Backup._validate(0.0, 0.0, 0.0, 1000.0)
    except InvalidLocation as exc:
        failures.append(f"validation rejected a valid point: {exc}")

    for failure in failures:
        print(f"FAIL: {failure}", file=sys.stderr)
    if failures:
        return 1
    print("vlocationd selftest: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
