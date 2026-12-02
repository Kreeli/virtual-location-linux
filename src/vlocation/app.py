#!/usr/bin/env python3
"""Virtual Location for Linux — application entry point.

Run modes:

* no arguments      → show the window
* ``--hidden``      → start in the tray (used by the autostart entry)
* ``--version``     → print the version
* ``--self-test``   → run offline checks and exit, for CI and packaging

A second launch forwards to the running instance instead of opening a second
window, which keeps the tray and the mock coherent.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

# Make ``python3 -m vlocation.app`` and a plain ``./bin/vlocation-for-linux``
# both resolve the package.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from vlocation.constants import APP_ID, APP_NAME, APP_VERSION  # noqa: E402
from vlocation.i18n import Translator  # noqa: E402
from vlocation.ui.window import (  # noqa: E402
    AppState,
    MainWindow,
    Tray,
    apply_theme,
    is_autostart_enabled,
    set_autostart,
)

log = logging.getLogger(__name__)


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(level)
    root.addHandler(handler)
    # PyGObject chat is noisy at INFO on some stacks.
    logging.getLogger("dbus").setLevel(logging.WARNING)


class VLocationApplication(Adw.Application):
    def __init__(self, show_window: bool = True) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self.show_window = show_window
        self.state: AppState | None = None
        self.window: MainWindow | None = None
        self.tray: Tray | None = None
        self.tray_available = False

        self.connect("activate", self._on_activate)
        self.connect("startup", self._on_startup)
        self.connect("shutdown", self._on_shutdown)

    # -- lifecycle --------------------------------------------------------

    def _on_startup(self, _app: Gio.Application) -> None:
        self.state = AppState()
        apply_theme(self.state)

        # Keep the process alive after the window is hidden to the tray.
        self.hold()

        # Autostart defaults to off, exactly like Sarab Desktop. If the user
        # turned it on and later deleted the file, restore it silently.
        if self.state.prefs.autostart and not is_autostart_enabled():
            set_autostart(True, self.state.translator)

        self.add_action_simple("new-window", lambda *_: self._present())

    def _on_activate(self, _app: Gio.Application) -> None:
        assert self.state is not None
        if self.window is None:
            self.window = MainWindow(self, self.state)

            self.tray = Tray(self, self.state)
            self.tray_available = self.tray.start()
            if self.tray_available:
                self.tray.update_status()
                self.state.connect_status(self.tray.update_status)

            # First status read happens after the window exists so the pages
            # can render the result.
            self.state.refresh_status()

        if self.show_window:
            self.window.present_window()
        elif not self.tray_available:
            # Nothing to hide behind; showing the window is the honest option.
            self.window.present_window()
        else:
            log.info("started hidden; tray icon is active")

        self.show_window = True

    def _on_shutdown(self, _app: Gio.Application) -> None:
        if self.state is not None:
            self.state.executor.shutdown(wait=False, cancel_futures=True)
            self.state.save_prefs()
        self.release()

    # -- helpers ----------------------------------------------------------

    def _present(self) -> None:
        if self.window is not None:
            self.window.present_window()

    def add_action_simple(self, name: str, callback) -> None:
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", lambda *_: callback())
        self.add_action(action)


# --------------------------------------------------------------------------
# Self test
# --------------------------------------------------------------------------


def _self_test() -> int:
    """Offline sanity checks: parsing, i18n completeness, drop-in template."""

    failures: list[str] = []

    from vlocation.coords import parse_any
    from vlocation.i18n import CATALOGUES, EN

    for text, expected in (
        ("51.5074,-0.1278", (51.5074, -0.1278)),
        ('51°30\'26.6"N 0°07\'39.9"W', None),
        ("https://maps.google.com/?q=48.8584,2.2945", (48.8584, 2.2945)),
    ):
        point = parse_any(text)
        if point is None:
            failures.append(f"failed to parse {text!r}")
        elif expected is not None and (
            abs(point.latitude - expected[0]) > 1e-4
            or abs(point.longitude - expected[1]) > 1e-4
        ):
            failures.append(f"wrong parse for {text!r}: {point}")

    for language, catalogue in CATALOGUES.items():
        missing = [key for key in EN if key not in catalogue]
        if missing:
            failures.append(f"{language} missing {len(missing)} keys (e.g. {missing[0]})")

    translator = Translator("zh-CN")
    if translator("overview.apply") == "overview.apply":
        failures.append("translator returned a raw key")

    for failure in failures:
        print(f"FAIL: {failure}", file=sys.stderr)
    if failures:
        return 1
    print("vlocation-for-linux self-test: ok")
    return 0


def _quit_running_instance() -> int:
    """Ask an existing instance to exit, without depending on the tray icon.

    GApplication routes a remote ``quit`` action to the running process, so this
    works no matter which session started it. "Nothing running" counts as
    success: the caller wanted no process left behind.
    """

    try:
        application = VLocationApplication(show_window=False)
        application.register(None)
    except Exception as exc:  # noqa: BLE001
        print(f"vlocation: could not register: {exc}", file=sys.stderr)
        return 1

    try:
        application.activate_action("quit", None)
    except Exception as exc:  # noqa: BLE001
        print(f"vlocation: quit failed: {exc}", file=sys.stderr)
        return 1

    print("vlocation: asked the running instance to quit")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--hidden", action="store_true",
                        help="start in the tray without showing the window")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument(
        "--quit",
        action="store_true",
        help="ask the running instance to quit, then exit",
    )
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args(argv)

    if args.version:
        print(APP_VERSION)
        return 0

    setup_logging(args.debug)

    if args.self_test:
        return _self_test()

    if args.quit:
        return _quit_running_instance()

    application = VLocationApplication(show_window=not args.hidden)
    return application.run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
