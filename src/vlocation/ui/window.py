"""Application shell: window, navigation, tray, and the shared async plumbing.

The shape follows Sarab Desktop's six-page console (overview, location,
favourites, logs, settings, setup) adapted to a GTK4/libadwaita
``NavigationSplitView``. Two behaviours are contractual:

* **Close hides, Quit exits.** The window's close request moves it to the tray.
  Only the tray's Quit item (or Ctrl+Q) ends the process, so the daemon's mock
  keeps running.
* **Nothing is claimed before it is measured.** Apply is a two-step operation:
  write through the daemon, then read back through GeoClue and report what the
  system actually says.
"""

from __future__ import annotations

import logging
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

import dbus  # noqa: E402

from ..backend.client import DaemonClient, DaemonError, Status  # noqa: E402
from ..backend.store import (  # noqa: E402
    FavouriteStore,
    LogStore,
    Preferences,
    PreferencesStore,
    load_api_key,
)
from ..constants import APP_ID, APP_NAME, APP_VERSION, UPSTREAM_URL  # noqa: E402
from ..coords import Coordinates  # noqa: E402
from ..i18n import LANGUAGE_LABELS, Translator  # noqa: E402

log = logging.getLogger(__name__)

#: Accent palette. Keys are the stored preference; values are the CSS colours.
ACCENTS = {
    "mint": "#68D5AB",
    "ocean": "#5FA8E0",
    "violet": "#A98BE8",
    "amber": "#E8B45F",
}

ACCENT_ON = {
    "mint": "#10221A",
    "ocean": "#0B1B26",
    "violet": "#16101F",
    "amber": "#241A08",
}


class AppState:
    """Everything the pages share: preferences, stores, daemon, translator."""

    def __init__(self) -> None:
        self.prefs_store = PreferencesStore()
        self.prefs: Preferences = self.prefs_store.load()
        self.favourites = FavouriteStore()
        self.logs = LogStore()
        self.daemon = DaemonClient()
        self.translator = Translator(self.prefs.language)

        self.api_key: str = load_api_key()
        self.status: Status = Status()
        self.status_error: str = ""

        #: One worker keeps D-Bus calls and network calls off the UI thread
        #: while still serialising them, which matters because geoclue and
        #: polkit both dislike concurrent prompting.
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="vlocation")

        self._status_listeners: list[Callable[[], None]] = []

    # -- preferences ------------------------------------------------------

    def save_prefs(self) -> None:
        self.prefs_store.save(self.prefs)

    # -- status -----------------------------------------------------------

    def connect_status(self, callback: Callable[[], None]) -> None:
        self._status_listeners.append(callback)

    def emit_status(self) -> None:
        for callback in list(self._status_listeners):
            try:
                callback()
            except Exception:  # noqa: BLE001
                log.exception("status listener failed")

    def refresh_status(self, done: Optional[Callable[[], None]] = None) -> None:
        def work() -> None:
            try:
                self.status = self.daemon.status()
                self.status_error = ""
            except DaemonError as exc:
                self.status_error = str(exc)
                self.status = Status()

            def finish() -> bool:
                self.emit_status()
                if done is not None:
                    done()
                return GLib.SOURCE_REMOVE

            GLib.idle_add(finish)

        self.executor.submit(work)

    # -- convenience ------------------------------------------------------

    def current_target(self) -> Coordinates:
        return Coordinates(self.prefs.last_latitude, self.prefs.last_longitude)

    def format_metres(self, value: float) -> str:
        return self.translator("common.metres", value=f"{value:.0f}")


def run_async(
    state: AppState,
    work: Callable[[], Any],
    on_success: Callable[[Any], None],
    on_error: Callable[[Exception], None],
) -> None:
    """Run ``work`` on the worker pool, deliver the result on the UI thread."""

    def runner() -> None:
        try:
            result = work()
        except Exception as exc:  # noqa: BLE001 - surfaced to the caller
            GLib.idle_add(lambda: (on_error(exc), False)[1])
            return
        GLib.idle_add(lambda: (on_success(result), False)[1])

    state.executor.submit(runner)


# --------------------------------------------------------------------------
# Theme
# --------------------------------------------------------------------------


def apply_theme(state: AppState) -> None:
    """Push theme, accent and font scale into libadwaita + a small CSS sheet."""

    style = Adw.StyleManager.get_default()
    preference = state.prefs.theme
    if preference == "light":
        style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    elif preference == "dark":
        style.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    else:
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)

    accent = ACCENTS.get(state.prefs.accent, ACCENTS["mint"])
    accent_on = ACCENT_ON.get(state.prefs.accent, ACCENT_ON["mint"])
    scale = max(90, min(125, state.prefs.font_scale)) / 100.0

    # libadwaita 1.9 exposes the accent colour read-only (it follows the system
    # setting), and a top-level @define-color in an application provider does
    # not override the theme's own resolution of @accent_bg_color. Rather than
    # ship a setting that silently does nothing, the accent is applied through
    # our own classes on the widgets we control.
    css = f"""

    .vlocation-badge {{
        background-color: alpha({accent}, 0.18);
        color: {accent};
        border-radius: 999px;
        padding: 3px 12px;
        min-height: 22px;
        font-size: 0.82em;
        font-weight: 600;
    }}
    .vlocation-badge.vlocation-danger {{
        background-color: alpha(@destructive_bg_color, 0.18);
        color: @destructive_color;
    }}

    button.vlocation-accent {{
        background-image: none;
        background-color: {accent};
        color: {accent_on};
        font-weight: 600;
    }}
    button.vlocation-accent:hover {{
        background-image: linear-gradient(alpha(white, 0.10), alpha(white, 0.10));
    }}
    button.vlocation-accent:active {{
        background-image: linear-gradient(alpha(black, 0.12), alpha(black, 0.12));
    }}
    .vlocation-accent-text {{
        color: {accent};
    }}
    .vlocation-coordinates {{
        font-family: monospace;
        font-feature-settings: "tnum";
    }}
    .vlocation-card {{
        border-radius: 18px;
    }}
    .vlocation-muted {{
        opacity: 0.72;
        font-size: 0.92em;
    }}
    .vlocation-danger {{
        color: #e01b24;
    }}
    .vlocation-map-frame {{
        border-radius: 14px;
        border: 1px solid alpha(currentColor, 0.12);
    }}
    window, .vlocation-root {{
        font-size: {scale:.3f}em;
    }}
    """
    provider = Gtk.CssProvider()
    provider.load_from_data(css.encode("utf-8"), -1)
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


# --------------------------------------------------------------------------
# Autostart
# --------------------------------------------------------------------------


def autostart_path() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "autostart", "vlocation-for-linux.desktop")


AUTOSTART_TEMPLATE = """\
[Desktop Entry]
Type=Application
Name={name}
Comment=GeoClue location control
Exec={exec_line}
Icon={icon}
Terminal=false
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=3
Categories=Utility;Settings;
"""


def set_autostart(enabled: bool, translator: Translator) -> bool:
    """Create or remove the XDG autostart entry. Returns the resulting state."""

    path = autostart_path()
    if not enabled:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        return False

    executable = _find_executable()
    if executable is None:
        return False

    os.makedirs(os.path.dirname(path), exist_ok=True)
    content = AUTOSTART_TEMPLATE.format(
        name=translator("app.title"),
        exec_line=f"{executable} --hidden",
        icon=APP_ID,
    )
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    return True


def is_autostart_enabled() -> bool:
    return os.path.exists(autostart_path())


def _find_executable() -> Optional[str]:
    candidates = [
        "/usr/bin/vlocation-for-linux",
        os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))), "vlocation-for-linux"),
    ]
    for candidate in candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


# --------------------------------------------------------------------------
# Tray (StatusNotifierItem via AyatanaAppIndicator)
# --------------------------------------------------------------------------


class Tray:
    """Tray icon with a right-click Quit, over a real StatusNotifierItem.

    The GTK3 AppIndicator binding cannot be loaded beside GTK4, so the tray
    speaks SNI directly (see :mod:`vlocation.ui.tray`). Ubuntu's default GNOME
    session hosts SNI through ``ubuntu-appindicators``; where nothing hosts it,
    :attr:`available` stays False and the window falls back to ordinary
    close-to-quit behaviour.
    """

    def __init__(self, app: Adw.Application, state: AppState) -> None:
        self.app = app
        self.state = state
        self._available = False
        self._item: Any = None
        self._menu: Any = None
        self._bus: Any = None
        self._actions: dict[int, Callable[[], None]] = {}

    @property
    def available(self) -> bool:
        return self._available

    def start(self) -> bool:
        try:
            from .tray import StatusNotifierTray, TrayMenu, _MenuItem

            # Attach the connection to the GLib main loop. Without it
            # dbus-python refuses to export objects on this connection at all
            # (RuntimeError: connections must be attached to a main loop), and
            # the tray silently never appears.
            import dbus.mainloop.glib as _dbus_glib

            _dbus_glib.DBusGMainLoop(set_as_default=True)
            self._bus = dbus.SessionBus(
                mainloop=_dbus_glib.DBusGMainLoop()
            )

            # Own a stable name before announcing. The watcher stores the exact
            # string it is handed; a unique name (:1.x) stops resolving when the
            # connection is replaced, and the icon silently vanishes.
            # The SNI specification requires the service name to be
            # "org.kde.StatusNotifierItem-<PID>"; a watcher is free to ignore
            # any other spelling, and gnome-shell's does exactly that while
            # still accepting the call without error.
            self._well_known = f"org.kde.StatusNotifierItem-{os.getpid()}"
            self._service = dbus.service.BusName(
                self._well_known, self._bus, do_not_queue=True
            )

            self._menu = TrayMenu(self._bus, self._on_menu_click)
            self._item = StatusNotifierTray(
                self._bus,
                icon_name="mark-location-symbolic",
                title=str(APP_NAME),
                on_activate=self._show_window,
                on_secondary=self._show_window,
            )
            self._item.menu = self._menu
            self._item._owns_name = self._well_known
            self._available = self._item.register(self._well_known)
            if self._available:
                self._rebuild_menu()
        except Exception as exc:  # noqa: BLE001 - the tray is optional
            log.info("tray unavailable: %s", exc)
            self._available = False
        return self._available

    def _show_window(self) -> None:
        self.app.activate()

    def _rebuild_menu(self) -> None:
        if not self._available or self._menu is None:
            return

        from .tray import _MenuItem

        tr = self.state.translator
        status = self.state.status
        can_apply = not (status.applied and status.has_point)

        # Stable ids: separators live at 90+, real actions stay 1..5 so the
        # click handler never has to guess.
        items = [
            _MenuItem(1, tr("common.show")),
            _MenuItem(2, tr("tray.apply_last"), enabled=can_apply),
            _MenuItem(3, tr("tray.clear"), enabled=bool(status.applied)),
            _MenuItem(90, "", separator=True),
            _MenuItem(4, tr("nav.settings")),
            _MenuItem(91, "", separator=True),
            _MenuItem(5, tr("common.quit")),
        ]

        self._actions = {
            1: self._show_window,
            2: lambda: self.app.activate_action("apply-last", None),
            3: lambda: self.app.activate_action("clear-location", None),
            4: lambda: self.app.activate_action("settings", None),
            5: lambda: self.app.activate_action("quit", None),
        }
        self._menu.set_items(items)

    def _on_menu_click(self, item_id: int) -> None:
        callback = self._actions.get(int(item_id))
        if callback is not None:
            GLib.idle_add(lambda: (callback(), False)[1])

    def update_status(self) -> None:
        if self._available:
            self._rebuild_menu()


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app: "VLocationApplication", state: AppState) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.state = state
        self._quitting = False

        self.set_default_size(state.prefs.window_width, state.prefs.window_height)
        self.set_size_request(880, 600)

        self._build()
        state.connect_status(self._on_status_changed)

        # Closing hides instead of quitting; the tray stays alive.
        self.connect("close-request", self._on_close_request)

    # -- construction -----------------------------------------------------

    def _build(self) -> None:
        tr = self.state.translator

        self.toast_overlay = Adw.ToastOverlay()
        self.split = Adw.NavigationSplitView()
        self.split.set_max_sidebar_width(360)
        self.split.set_min_sidebar_width(180)
        self.split.set_sidebar_width_unit(Adw.LengthUnit.PX)

        self._sidebar_page = self._build_sidebar()
        self._content_page = self._build_content()
        self.split.set_sidebar(self._sidebar_page)
        self.split.set_content(self._content_page)
        self.toast_overlay.set_child(self.split)
        self.set_content(self.toast_overlay)

        self._install_actions()

    def _build_sidebar(self) -> Adw.NavigationPage:
        tr = self.state.translator

        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)

        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        title = Gtk.Label(label=tr("app.title"))
        title.add_css_class("title-4")
        title.set_halign(Gtk.Align.START)
        subtitle = Gtk.Label(label=tr("app.subtitle"))
        subtitle.add_css_class("caption")
        subtitle.add_css_class("dim-label")
        subtitle.set_halign(Gtk.Align.START)
        title_box.append(title)
        title_box.append(subtitle)
        header.set_title_widget(title_box)

        self.nav_list = Gtk.ListBox()
        self.nav_list.add_css_class("navigation-sidebar")
        self.nav_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.nav_list.connect("row-activated", self._on_nav_activated)

        self._nav_rows: dict[str, Gtk.ListBoxRow] = {}
        for key, icon in (
            ("overview", "view-grid-symbolic"),
            ("location", "mark-location-symbolic"),
            ("favourites", "starred-symbolic"),
            ("logs", "document-open-recent-symbolic"),
            ("settings", "preferences-system-symbolic"),
            ("setup", "applications-system-symbolic"),
        ):
            self._add_nav_row(key, icon)

        scroller = Gtk.ScrolledWindow()
        scroller.set_child(self.nav_list)
        scroller.set_vexpand(True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self.sidebar_status = Gtk.Label(label=tr("overview.status.unknown"))
        self.sidebar_status.add_css_class("caption")
        self.sidebar_status.add_css_class("dim-label")
        self.sidebar_status.set_wrap(True)
        self.sidebar_status.set_halign(Gtk.Align.START)
        self.sidebar_status.set_margin_top(6)
        self.sidebar_status.set_margin_bottom(12)
        self.sidebar_status.set_margin_start(12)
        self.sidebar_status.set_margin_end(12)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(header)
        toolbar.set_content(scroller)
        toolbar.add_bottom_bar(self.sidebar_status)

        page = Adw.NavigationPage.new(toolbar, tr("app.title"))
        return page

    def _add_nav_row(self, key: str, icon: str) -> None:
        tr = self.state.translator
        row = Gtk.ListBoxRow()
        row.set_name(key)

        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        content.set_margin_top(8)
        content.set_margin_bottom(8)
        content.set_margin_start(12)
        content.set_margin_end(12)

        image = Gtk.Image.new_from_icon_name(icon)
        label = Gtk.Label(label=tr(f"nav.{key}"))
        label.set_xalign(0.0)
        content.append(image)
        content.append(label)
        row.set_child(content)

        self.nav_list.append(row)
        self._nav_rows[key] = row

        if len(self._nav_rows) == 1:
            self.nav_list.select_row(row)

    # -- content pages ----------------------------------------------------

    def _build_content(self) -> Adw.NavigationPage:
        from .pages import PageHost

        self.page_host = PageHost(self, self.state)
        return Adw.NavigationPage.new(self.page_host, self.state.translator("nav.overview"))

    def _on_nav_activated(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        key = row.get_name()
        if key:
            self.page_host.show(key)
            self._sync_content_title(key)

    def _sync_content_title(self, key: str) -> None:
        """Keep the NavigationPage title equal to the visible page's name.

        The split view draws the content page's title in the window toolbar, so
        without this the toolbar keeps saying whatever page was built first.
        """

        container = getattr(self, "_content_page", None)
        if container is not None:
            container.set_title(self.state.translator(f"nav.{key}"))

    def _install_actions(self) -> None:
        app = self.get_application()
        assert app is not None

        def add(name: str, callback: Callable[..., Any]) -> None:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            app.add_action(action)

        add("show-window", lambda *_: self.present_window())
        add("quit", lambda *_: self.request_quit())
        add("settings", lambda *_: self.show_page("settings"))

        def on_apply_last(*_: Any) -> None:
            self.page_host.apply_last_point()

        def on_clear(*_: Any) -> None:
            self.page_host.clear_location()

        add("apply-last", on_apply_last)
        add("clear-location", on_clear)

        app.set_accels_for_action("app.quit", ["<Control>q"])

    # -- behaviour --------------------------------------------------------

    def _on_close_request(self, *_args: Any) -> bool:
        if self._quitting:
            return False
        if self.state.prefs.close_to_tray and getattr(self.get_application(), "tray_available", False):
            self._remember_geometry()
            self.set_visible(False)
            return True  # veto the close
        # No tray: closing should still exit cleanly rather than leave a ghost.
        self.request_quit()
        return False

    def request_quit(self) -> None:
        self._quitting = True
        self._remember_geometry()
        app = self.get_application()
        if app is not None:
            app.quit()

    def _remember_geometry(self) -> None:
        width = self.get_width()
        height = self.get_height()
        if width > 0 and height > 0:
            self.state.prefs.window_width = width
            self.state.prefs.window_height = height
            self.state.save_prefs()

    def present_window(self) -> None:
        self.set_visible(True)
        self.present()

    def show_page(self, key: str) -> None:
        row = self._nav_rows.get(key)
        if row is not None:
            self.nav_list.select_row(row)
            self.page_host.show(key)

    def _on_status_changed(self) -> None:
        tr = self.state.translator
        status = self.state.status
        if status.applied and status.has_point:
            self.sidebar_status.set_text(
                tr("tray.status.applied",
                   coords=f"{status.latitude:.3f}, {status.longitude:.3f}")
            )
        else:
            self.sidebar_status.set_text(tr("tray.status.cleared"))

    # -- toast helper -----------------------------------------------------

    def toast(self, message: str) -> None:
        toast = Adw.Toast.new(message)
        toast.set_timeout(4)
        self.toast_overlay.add_toast(toast)
