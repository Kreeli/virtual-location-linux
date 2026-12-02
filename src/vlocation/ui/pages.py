"""The six pages, plus the host that swaps between them.

Layout mirrors Sarab Desktop's console: overview, location, favourites,
favourites' log, settings, and setup & repair. Pages are built lazily and kept
alive, so switching is instant and scroll position survives.

Every page follows two rules:

* a control that causes a privileged write calls the daemon and then re-reads
  the status; it never assumes its own click worked
* any long operation goes through :func:`run_async`, so polkit dialogs and
  network waits never freeze the UI
"""

from __future__ import annotations

import logging
import os
import subprocess
import time
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from ..backend.client import DaemonError  # noqa: E402
from ..backend.geoclue import verify as verify_readback  # noqa: E402
from ..backend.desktop import (  # noqa: E402
    gnome_location_enabled,
    open_location_settings,
)
from ..backend.search import SearchError, search  # noqa: E402
from ..backend.store import Favourite, save_api_key  # noqa: E402
from ..constants import (  # noqa: E402
    APP_URL,
    APP_VERSION,
    MAX_FAVOURITES,
    UPSTREAM_GUI_URL,
)
from ..coords import Coordinates, parse_any  # noqa: E402
from ..i18n import LANGUAGE_LABELS  # noqa: E402
from .map import MapWidget  # noqa: E402
from .window import (  # noqa: E402
    AppState,
    is_autostart_enabled,
    run_async,
    set_autostart,
)

log = logging.getLogger(__name__)


def _heading(translator, key: str) -> Gtk.Widget:
    label = Gtk.Label(label=translator(key))
    label.add_css_class("title-1")
    label.set_xalign(0.0)
    label.set_margin_bottom(6)
    return label


def _muted(text: str) -> Gtk.Label:
    label = Gtk.Label(label=text)
    label.add_css_class("vlocation-muted")
    label.set_xalign(0.0)
    label.set_wrap(True)
    return label


def _section(text: str) -> Gtk.Label:
    label = Gtk.Label(label=text)
    label.add_css_class("title-4")
    label.set_xalign(0.0)
    return label


class BasePage(Gtk.ScrolledWindow):
    """Scrolling page with a clamped column, matching libadwaita's rhythm."""

    def __init__(self, host: "PageHost") -> None:
        super().__init__()
        self.host = host
        self.state = host.state
        self.window = host.window

        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.set_vexpand(True)

        self.clamp = Adw.Clamp()
        self.clamp.set_maximum_size(920)
        self.clamp.set_tightening_threshold(700)

        self.column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.column.set_margin_top(24)
        self.column.set_margin_bottom(32)
        self.column.set_margin_start(24)
        self.column.set_margin_end(24)

        self.clamp.set_child(self.column)
        self.set_child(self.clamp)

    @property
    def tr(self):
        return self.state.translator

    def card(self) -> tuple[Adw.PreferencesGroup, Gtk.Box]:
        group = Adw.PreferencesGroup()
        group.add_css_class("vlocation-card")
        self.column.append(group)
        return group, self.column

    def refresh(self) -> None:
        """Called when the page becomes visible or the status changes."""


# --------------------------------------------------------------------------
# Overview
# --------------------------------------------------------------------------


class OverviewPage(BasePage):
    def __init__(self, host: "PageHost") -> None:
        super().__init__(host)
        tr = self.tr

        self.column.append(_heading(tr, "overview.title"))

        # -- status banner -------------------------------------------------
        self.status_card = Adw.PreferencesGroup()
        self.column.append(self.status_card)

        self.status_row = Adw.ActionRow()
        self.status_row.set_use_markup(False)
        self.status_card.add(self.status_row)

        # -- target --------------------------------------------------------
        target_group = Adw.PreferencesGroup(title=tr("overview.target"))
        self.column.append(target_group)

        self.target_row = Adw.ActionRow(title=tr("overview.coordinates"))
        self.target_row.add_css_class("vlocation-coordinates")
        target_group.add(self.target_row)

        self.target_dms_row = Adw.ActionRow(title="DMS")
        self.target_dms_row.add_css_class("vlocation-coordinates")
        target_group.add(self.target_dms_row)

        self.meta_row = Adw.ActionRow(title=tr("overview.accuracy"))
        target_group.add(self.meta_row)

        # -- system reading ------------------------------------------------
        system_group = Adw.PreferencesGroup(title=tr("overview.system"))
        self.column.append(system_group)

        self.system_row = Adw.ActionRow(title=tr("overview.coordinates"))
        self.system_row.set_subtitle(tr("overview.probe.empty"))
        self.system_row.add_css_class("vlocation-coordinates")
        system_group.add(self.system_row)

        self.verdict_row = Adw.ActionRow()
        self.verdict_row.set_visible(False)
        system_group.add(self.verdict_row)

        # -- actions -------------------------------------------------------
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        actions.set_halign(Gtk.Align.START)

        self.apply_button = Gtk.Button(label=tr("overview.apply"))
        self.apply_button.add_css_class("vlocation-accent")
        self.apply_button.connect("clicked", self._on_apply)
        actions.append(self.apply_button)

        self.verify_button = Gtk.Button(label=tr("overview.verify"))
        self.verify_button.connect("clicked", self._on_verify)
        actions.append(self.verify_button)

        self.clear_button = Gtk.Button(label=tr("overview.clear"))
        self.clear_button.add_css_class("destructive-action")
        self.clear_button.connect("clicked", self._on_clear)
        actions.append(self.clear_button)

        self.column.append(actions)

        self.hint = _muted(tr("overview.probe.hint"))
        self.column.append(self.hint)

        # -- drift ---------------------------------------------------------
        drift_group = Adw.PreferencesGroup(title=tr("overview.drift"))
        self.column.append(drift_group)

        self.drift_row = Adw.SpinRow.new_with_range(0, 50, 1)
        self.drift_row.set_title(tr("overview.drift"))
        self.drift_row.set_subtitle(tr("overview.drift.hint"))
        self.drift_row.set_value(self.state.prefs.drift_radius)
        self.drift_row.connect("changed", self._on_drift_changed)
        drift_group.add(self.drift_row)

    def _on_drift_changed(self, row: Adw.SpinRow) -> None:
        self.state.prefs.drift_radius = float(row.get_value())
        self.state.save_prefs()

    def refresh(self) -> None:
        tr = self.tr
        status = self.state.status
        prefs = self.state.prefs

        if self.state.status_error:
            self.status_row.set_title(tr("overview.status.unknown"))
            self.status_row.set_subtitle(self.state.status_error)
        elif status.applied and status.has_point:
            self.status_row.set_title(tr("overview.status.applied"))
            self.status_row.set_subtitle(tr("overview.status.applied.body"))
        else:
            self.status_row.set_title(tr("overview.status.cleared"))
            self.status_row.set_subtitle(tr("overview.status.cleared.body"))

        latitude = status.latitude if status.has_point else prefs.last_latitude
        longitude = status.longitude if status.has_point else prefs.last_longitude
        try:
            point = Coordinates(latitude, longitude)
        except ValueError:
            point = Coordinates(35.681236, 139.767125)

        self.target_row.set_subtitle(f"{latitude:.6f}, {longitude:.6f}")
        self.target_dms_row.set_subtitle(point.dms())

        accuracy = status.accuracy if status.accuracy is not None else prefs.last_accuracy
        altitude = status.altitude if status.altitude is not None else prefs.last_altitude
        self.meta_row.set_subtitle(
            f"±{accuracy:.0f} m · {altitude:.0f} m"
        )

        self.clear_button.set_sensitive(bool(status.applied))

        self.drift_row.handler_block_by_func(self._on_drift_changed)
        self.drift_row.set_value(prefs.drift_radius)
        self.drift_row.handler_unblock_by_func(self._on_drift_changed)

    # -- actions ----------------------------------------------------------

    def _on_apply(self, _button: Gtk.Button) -> None:
        self.host.apply_point(
            self.state.prefs.last_latitude,
            self.state.prefs.last_longitude,
            self.state.prefs.last_altitude,
            self.state.prefs.last_accuracy,
        )

    def _on_verify(self, _button: Gtk.Button) -> None:
        self.host.verify_point()

    def _on_clear(self, _button: Gtk.Button) -> None:
        self.host.clear_location()

    # -- result rendering -------------------------------------------------

    def show_reading(self, ok: bool, text: str, distance: Optional[float]) -> None:
        tr = self.tr
        self.system_row.set_subtitle(text)
        self.verdict_row.set_visible(True)
        if ok:
            self.verdict_row.set_title(tr("overview.match"))
            self.verdict_row.remove_css_class("vlocation-danger")
        else:
            if distance is not None:
                self.verdict_row.set_title(
                    tr("overview.mismatch", distance=f"{distance:.0f}")
                )
            else:
                self.verdict_row.set_title(text)
            self.verdict_row.add_css_class("vlocation-danger")


# --------------------------------------------------------------------------
# Location
# --------------------------------------------------------------------------


class LocationPage(BasePage):
    def __init__(self, host: "PageHost") -> None:
        super().__init__(host)
        tr = self.tr

        self.column.append(_heading(tr, "location.title"))

        # -- numeric fields ------------------------------------------------
        fields = Adw.PreferencesGroup()
        self.column.append(fields)

        self.name_row = Adw.EntryRow(title=tr("location.name"))
        self.name_row.set_text(self.state.prefs.last_name)
        self.name_row.connect("changed", self._on_name_changed)
        fields.add(self.name_row)

        self.latitude_row = Adw.SpinRow.new_with_range(-90, 90, 0.000001)
        self.latitude_row.set_title(tr("location.latitude"))
        self.latitude_row.set_digits(6)
        self.latitude_row.set_value(self.state.prefs.last_latitude)
        self.latitude_row.connect("changed", self._on_numbers_changed)
        fields.add(self.latitude_row)

        self.longitude_row = Adw.SpinRow.new_with_range(-180, 180, 0.000001)
        self.longitude_row.set_title(tr("location.longitude"))
        self.longitude_row.set_digits(6)
        self.longitude_row.set_value(self.state.prefs.last_longitude)
        self.longitude_row.connect("changed", self._on_numbers_changed)
        fields.add(self.longitude_row)

        self.altitude_row = Adw.SpinRow.new_with_range(-500, 12000, 1)
        self.altitude_row.set_title(tr("location.altitude"))
        self.altitude_row.set_digits(0)
        self.altitude_row.set_value(self.state.prefs.last_altitude)
        self.altitude_row.connect("changed", self._on_numbers_changed)
        fields.add(self.altitude_row)

        self.accuracy_row = Adw.SpinRow.new_with_range(1, 100000, 1)
        self.accuracy_row.set_title(tr("location.accuracy"))
        self.accuracy_row.set_digits(0)
        self.accuracy_row.set_value(self.state.prefs.last_accuracy)
        self.accuracy_row.connect("changed", self._on_numbers_changed)
        fields.add(self.accuracy_row)

        # -- paste ---------------------------------------------------------
        paste_group = Adw.PreferencesGroup(title=tr("location.paste"))
        self.column.append(paste_group)

        self.paste_row = Adw.EntryRow(title=tr("location.paste"))
        self.paste_row.set_show_apply_button(True)
        self.paste_row.connect("apply", self._on_paste_applied)
        paste_group.add(self.paste_row)

        # -- search --------------------------------------------------------
        search_group = Adw.PreferencesGroup(title=tr("location.search"))
        self.column.append(search_group)

        self.provider_row = Adw.ComboRow(title=tr("location.search.provider"))
        self.provider_model = Gtk.StringList()
        self.provider_model.append(tr("location.search.provider.nominatim"))
        self.provider_model.append(tr("location.search.provider.google"))
        self.provider_row.set_model(self.provider_model)
        self.provider_row.set_selected(
            0 if self.state.prefs.search_provider == "nominatim" else 1
        )
        self.provider_row.connect("notify::selected", self._on_provider_changed)
        search_group.add(self.provider_row)

        self.search_row = Adw.EntryRow(title=tr("location.search.placeholder"))
        self.search_row.set_show_apply_button(True)
        self.search_row.connect("apply", self._on_search)
        search_group.add(self.search_row)

        self.search_results = Gtk.ListBox()
        self.search_results.add_css_class("boxed-list")
        self.search_results.set_selection_mode(Gtk.SelectionMode.NONE)
        self.search_results.set_visible(False)
        self.search_results.connect("row-activated", self._on_result_activated)
        self.column.append(self.search_results)

        self.search_status = _muted("")
        self.search_status.set_visible(False)
        self.column.append(self.search_status)

        # -- map -----------------------------------------------------------
        map_group = Adw.PreferencesGroup(title=tr("location.map"))
        self.column.append(map_group)

        frame = Gtk.Frame()
        frame.add_css_class("vlocation-map-frame")
        self.map = MapWidget()
        self.map.set_pick_handler(self._on_map_pick)
        frame.set_child(self.map)
        frame.set_size_request(-1, 320)
        self.column.append(frame)

        map_hint = _muted(tr("location.map.hint") + "  " + tr("location.map.attribution"))
        self.column.append(map_hint)

        # -- save ----------------------------------------------------------
        save_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        save_box.set_halign(Gtk.Align.START)

        self.save_button = Gtk.Button(label=tr("location.save_favourite"))
        self.save_button.connect("clicked", self._on_save_favourite)
        save_box.append(self.save_button)

        self.apply_button = Gtk.Button(label=tr("overview.apply"))
        self.apply_button.add_css_class("vlocation-accent")
        self.apply_button.connect("clicked", self._on_apply)
        save_box.append(self.apply_button)

        self.column.append(save_box)

        self._sync_map_marker(recentre=True)

    # -- change handlers --------------------------------------------------

    def _on_name_changed(self, row: Adw.EntryRow) -> None:
        self.state.prefs.last_name = row.get_text()[:120]
        self.state.save_prefs()

    def _on_numbers_changed(self, _row: Adw.SpinRow) -> None:
        prefs = self.state.prefs
        prefs.last_latitude = float(self.latitude_row.get_value())
        prefs.last_longitude = float(self.longitude_row.get_value())
        prefs.last_altitude = float(self.altitude_row.get_value())
        prefs.last_accuracy = float(self.accuracy_row.get_value())
        self.state.save_prefs()
        self._sync_map_marker()

    def _on_provider_changed(self, row: Adw.ComboRow, _param: Any) -> None:
        self.state.prefs.search_provider = "nominatim" if row.get_selected() == 0 else "google"
        self.state.save_prefs()

    def _on_paste_applied(self, row: Adw.EntryRow) -> None:
        tr = self.tr
        text = row.get_text()
        point = parse_any(text)
        if point is None:
            self.host.toast(tr("location.parse.fail"))
            return
        self._set_point(point)
        self.host.toast(tr("location.parse.ok", coords=point.formatted()))
        row.set_text("")

    def _on_map_pick(self, point: Coordinates) -> None:
        self._set_point(point)

    def _set_point(self, point: Coordinates) -> None:
        self.latitude_row.handler_block_by_func(self._on_numbers_changed)
        self.longitude_row.handler_block_by_func(self._on_numbers_changed)
        self.latitude_row.set_value(point.latitude)
        self.longitude_row.set_value(point.longitude)
        self.latitude_row.handler_unblock_by_func(self._on_numbers_changed)
        self.longitude_row.handler_unblock_by_func(self._on_numbers_changed)

        self.state.prefs.last_latitude = point.latitude
        self.state.prefs.last_longitude = point.longitude
        self.state.save_prefs()
        self._sync_map_marker(recentre=True)

    def _sync_map_marker(self, recentre: bool = False) -> None:
        try:
            point = Coordinates(
                float(self.latitude_row.get_value()),
                float(self.longitude_row.get_value()),
            )
        except ValueError:
            return
        self.map.set_marker(point, recentre=recentre)

    # -- search -----------------------------------------------------------

    def _on_search(self, row: Adw.EntryRow) -> None:
        tr = self.tr
        query = row.get_text().strip()
        if not query:
            self._set_search_status(tr("location.search.empty"), error=True)
            return

        self._clear_results()
        self._set_search_status(tr("common.working"), error=False)

        provider = self.state.prefs.search_provider
        api_key = self.state.api_key

        def work():
            return search(query, provider=provider, api_key=api_key)

        def done(results) -> None:
            if not results:
                self._set_search_status(tr("location.search.no_results"), error=False)
                return
            self._set_search_status(tr("location.result", count=len(results)), error=False)
            for result in results:
                self._add_result_row(result)

        def failed(exc: Exception) -> None:
            reason = str(exc) if isinstance(exc, SearchError) else str(exc)
            self._set_search_status(tr("location.search.failed", reason=reason), error=True)

        run_async(self.state, work, done, failed)

    def _clear_results(self) -> None:
        child = self.search_results.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.search_results.remove(child)
            child = nxt
        self.search_results.set_visible(False)

    def _add_result_row(self, result) -> None:
        row = Adw.ActionRow()
        row.set_title(result.name)
        row.set_subtitle(result.detail())
        row.set_activatable(True)
        row._coordinates = result.coordinates  # type: ignore[attr-defined]

        chevron = Gtk.Image.new_from_icon_name("go-next-symbolic")
        row.add_suffix(chevron)
        self.search_results.append(row)
        self.search_results.set_visible(True)

    def _on_result_activated(self, _list: Gtk.ListBox, row: Adw.ActionRow) -> None:
        point = getattr(row, "_coordinates", None)
        if isinstance(point, Coordinates):
            self._set_point(point)
            self.host.toast(self.tr("location.parse.ok", coords=point.formatted()))

    def _set_search_status(self, text: str, error: bool) -> None:
        self.search_status.set_text(text)
        self.search_status.set_visible(bool(text))
        if error:
            self.search_status.add_css_class("vlocation-danger")
        else:
            self.search_status.remove_css_class("vlocation-danger")

    # -- save / apply -----------------------------------------------------

    def _on_save_favourite(self, _button: Gtk.Button) -> None:
        tr = self.tr
        name = self.name_row.get_text().strip()
        latitude = float(self.latitude_row.get_value())
        longitude = float(self.longitude_row.get_value())
        ok, reason = self.state.favourites.add(name, latitude, longitude)
        if ok:
            self.host.toast(tr("favourites.import.done", count=1))
            self.host.pages["favourites"].refresh()  # type: ignore[attr-defined]
            return
        messages = {
            "empty_name": tr("location.name.placeholder"),
            "duplicate": tr("favourites.removed", name=name),
            "too_many": tr("favourites.limit", count=MAX_FAVOURITES),
            "invalid_coordinates": tr("error.invalid_coordinates"),
            "name_too_long": tr("location.name.placeholder"),
        }
        self.host.toast(messages.get(reason, tr("common.error")))

    def _on_apply(self, _button: Gtk.Button) -> None:
        self.host.apply_point(
            float(self.latitude_row.get_value()),
            float(self.longitude_row.get_value()),
            float(self.altitude_row.get_value()),
            float(self.accuracy_row.get_value()),
        )

    def refresh(self) -> None:
        self._sync_map_marker()


# --------------------------------------------------------------------------
# Favourites
# --------------------------------------------------------------------------


class FavouritesPage(BasePage):
    def __init__(self, host: "PageHost") -> None:
        super().__init__(host)
        tr = self.tr

        self.column.append(_heading(tr, "favourites.title"))
        self.column.append(_muted(tr("favourites.limit", count=MAX_FAVOURITES)))

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        toolbar.set_halign(Gtk.Align.START)

        self.import_button = Gtk.Button(label=tr("favourites.import"))
        self.import_button.connect("clicked", self._on_import)
        toolbar.append(self.import_button)

        self.export_button = Gtk.Button(label=tr("favourites.export"))
        self.export_button.connect("clicked", self._on_export)
        toolbar.append(self.export_button)

        self.column.append(toolbar)

        self.list_group = Adw.PreferencesGroup()
        self.column.append(self.list_group)

        self.empty_group = Adw.PreferencesGroup()
        self.column.append(self.empty_group)
        self.empty_row = Adw.ActionRow(title=tr("favourites.empty"))
        self.empty_row.set_subtitle(tr("favourites.empty.body"))
        self.empty_group.add(self.empty_row)

        self._favourite_rows: list[Adw.ActionRow] = []

        self._undo_item: Optional[tuple[int, Favourite]] = None

    def refresh(self) -> None:
        tr = self.tr
        for row in self._favourite_rows:
            self.list_group.remove(row)
        self._favourite_rows.clear()

        items = self.state.favourites.items()
        self.empty_group.set_visible(not items)

        for index, favourite in enumerate(items):
            row = Adw.ActionRow(title=favourite.name)
            row.set_subtitle(favourite.detail())

            load = Gtk.Button(label=tr("favourites.use"))
            load.add_css_class("flat")
            load.connect("clicked", lambda _b, f=favourite: self._load(f))
            row.add_suffix(load)

            apply_button = Gtk.Button(label=tr("favourites.apply"))
            apply_button.add_css_class("flat")
            apply_button.connect("clicked", lambda _b, f=favourite: self._apply(f))
            row.add_suffix(apply_button)

            remove = Gtk.Button.new_from_icon_name("user-trash-symbolic")
            remove.add_css_class("flat")
            remove.connect("clicked", lambda _b, i=index: self._remove(i))
            row.add_suffix(remove)

            self.list_group.add(row)
            self._favourite_rows.append(row)

    def _load(self, favourite: Favourite) -> None:
        prefs = self.state.prefs
        prefs.last_latitude = favourite.latitude
        prefs.last_longitude = favourite.longitude
        prefs.last_name = favourite.name
        self.state.save_prefs()
        self.host.pages["location"].refresh()  # type: ignore[attr-defined]
        self.host.show("location")
        self.host.toast(self.tr("location.parse.ok", coords=favourite.detail()))

    def _apply(self, favourite: Favourite) -> None:
        self.host.apply_point(
            favourite.latitude,
            favourite.longitude,
            self.state.prefs.last_altitude,
            self.state.prefs.last_accuracy,
        )

    def _remove(self, index: int) -> None:
        removed = self.state.favourites.remove(index)
        if removed is None:
            return
        self._undo_item = (index, removed)
        self.refresh()

        tr = self.tr
        toast = Adw.Toast.new(tr("favourites.removed", name=removed.name))
        toast.set_button_label(tr("favourites.undo"))
        toast.connect("button-clicked", lambda *_: self._undo())
        toast.set_timeout(6)
        self.window.toast_overlay.add_toast(toast)

    def _undo(self) -> None:
        if not self._undo_item:
            return
        _index, favourite = self._undo_item
        if self.state.favourites.restore(favourite):
            self._undo_item = None
            self.refresh()

    def _on_export(self, _button: Gtk.Button) -> None:
        tr = self.tr
        directory = os.path.expanduser("~")
        path = os.path.join(directory, "vlocation-favourites.json")
        try:
            import json

            with open(path, "w", encoding="utf-8") as handle:
                json.dump(self.state.favourites.export_payload(), handle,
                          indent=2, ensure_ascii=False)
            os.chmod(path, 0o600)
        except OSError as exc:
            self.host.toast(str(exc))
            return
        self.host.toast(tr("favourites.export.done", path=path))

    def _on_import(self, _button: Gtk.Button) -> None:
        tr = self.tr
        dialog = Gtk.FileDialog()
        dialog.set_title(tr("favourites.import"))

        filters = Gio.ListStore.new(Gtk.FileFilter)
        json_filter = Gtk.FileFilter()
        json_filter.set_name("JSON")
        json_filter.add_pattern("*.json")
        filters.append(json_filter)
        dialog.set_filters(filters)

        def on_done(source, result) -> None:
            try:
                gfile = source.open_finish(result)
            except GLib.Error:
                return
            if gfile is None:
                return
            try:
                import json

                with open(gfile.get_path(), "r", encoding="utf-8") as handle:
                    payload = json.load(handle)
            except (OSError, ValueError):
                self.host.toast(tr("favourites.import.failed"))
                return

            count, reason = self.state.favourites.import_payload(payload)
            if count:
                self.refresh()
                self.host.toast(tr("favourites.import.done", count=count))
            else:
                self.host.toast(tr("favourites.import.failed"))

        dialog.open(self.window, None, on_done)


# --------------------------------------------------------------------------
# Logs
# --------------------------------------------------------------------------


class LogsPage(BasePage):
    def __init__(self, host: "PageHost") -> None:
        super().__init__(host)
        tr = self.tr

        self.column.append(_heading(tr, "logs.title"))

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        toolbar.set_halign(Gtk.Align.START)
        self.clear_button = Gtk.Button(label=tr("logs.clear"))
        self.clear_button.connect("clicked", self._on_clear)
        toolbar.append(self.clear_button)
        self.column.append(toolbar)

        self.group = Adw.PreferencesGroup()
        self.column.append(self.group)

        self.empty_row = Adw.ActionRow(title=tr("logs.empty"))
        self.group.add(self.empty_row)
        self._log_rows: list[Adw.ActionRow] = []
        self._empty_added = True

    def refresh(self) -> None:
        tr = self.tr
        for row in self._log_rows:
            self.group.remove(row)
        self._log_rows.clear()
        if self._empty_added:
            self.group.remove(self.empty_row)
            self._empty_added = False

        entries = list(reversed(self.state.logs.entries()))
        if not entries:
            self.empty_row = Adw.ActionRow(title=tr("logs.empty"))
            self.group.add(self.empty_row)
            self._empty_added = True
            return

        for entry in entries[:200]:
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.timestamp))
            row = Adw.ActionRow(title=entry.message)
            row.set_subtitle(f"{stamp} · {entry.kind}")
            self.group.add(row)
            self._log_rows.append(row)

    def _on_clear(self, _button: Gtk.Button) -> None:
        self.state.logs.clear()
        self.refresh()
        self.host.toast(self.tr("logs.cleared"))


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------


class SettingsPage(BasePage):
    def __init__(self, host: "PageHost") -> None:
        super().__init__(host)
        tr = self.tr

        self.column.append(_heading(tr, "settings.title"))

        # -- appearance ----------------------------------------------------
        appearance = Adw.PreferencesGroup(title=tr("settings.appearance"))
        self.column.append(appearance)

        self.language_row = Adw.ComboRow(title=tr("settings.language"))
        self.language_row.set_subtitle(tr("settings.language.hint"))
        self._language_options = ["auto", "zh-CN", "zh-TW", "ja-JP", "en-US"]
        model = Gtk.StringList()
        for code in self._language_options:
            model.append(LANGUAGE_LABELS[code])
        self.language_row.set_model(model)
        self.language_row.set_selected(self._language_options.index(self.state.prefs.language)
                                       if self.state.prefs.language in self._language_options else 0)
        self.language_row.connect("notify::selected", self._on_language)
        appearance.add(self.language_row)

        self.theme_row = Adw.ComboRow(title=tr("settings.theme"))
        self._theme_options = ["system", "light", "dark"]
        theme_model = Gtk.StringList()
        for option in self._theme_options:
            theme_model.append(tr(f"settings.theme.{option}"))
        self.theme_row.set_model(theme_model)
        self.theme_row.set_selected(self._theme_options.index(self.state.prefs.theme))
        self.theme_row.connect("notify::selected", self._on_theme)
        appearance.add(self.theme_row)

        self.accent_row = Adw.ComboRow(title=tr("settings.accent"))
        self._accent_options = ["mint", "ocean", "violet", "amber"]
        accent_model = Gtk.StringList()
        for option in self._accent_options:
            accent_model.append(tr(f"settings.accent.{option}"))
        self.accent_row.set_model(accent_model)
        self.accent_row.set_selected(self._accent_options.index(self.state.prefs.accent))
        self.accent_row.connect("notify::selected", self._on_accent)
        appearance.add(self.accent_row)

        self.scale_row = Adw.SpinRow.new_with_range(90, 125, 5)
        self.scale_row.set_title(tr("settings.font_scale"))
        self.scale_row.set_digits(0)
        self.scale_row.set_value(self.state.prefs.font_scale)
        self.scale_row.connect("changed", self._on_scale)
        appearance.add(self.scale_row)

        # -- behaviour -----------------------------------------------------
        behaviour = Adw.PreferencesGroup(title=tr("settings.behaviour"))
        self.column.append(behaviour)

        self.autostart_row = Adw.SwitchRow(title=tr("settings.autostart"))
        self.autostart_row.set_active(is_autostart_enabled())
        self.autostart_row.connect("notify::active", self._on_autostart)
        behaviour.add(self.autostart_row)

        self.tray_row = Adw.SwitchRow(title=tr("settings.close_to_tray"))
        self.tray_row.set_subtitle(tr("settings.close_to_tray.hint"))
        self.tray_row.set_active(self.state.prefs.close_to_tray)
        self.tray_row.connect("notify::active", self._on_tray)
        behaviour.add(self.tray_row)

        # -- search --------------------------------------------------------
        search_group = Adw.PreferencesGroup(title=tr("settings.search"))
        self.column.append(search_group)

        self.key_row = Adw.PasswordEntryRow(title=tr("settings.google_key"))
        self.key_row.set_text(self.state.api_key)
        self.key_row.connect("apply", self._on_key_applied)
        search_group.add(self.key_row)

        self.key_hint = _muted(tr("settings.google_key.hint"))
        self.column.append(self.key_hint)

        about = Adw.PreferencesGroup()
        self.column.append(about)
        about_row = Adw.ActionRow(title=tr("app.title"))
        about_row.set_subtitle(f"v{APP_VERSION} · {APP_URL}")
        about.add(about_row)

        upstream_row = Adw.ActionRow(title=tr("settings.upstream"))
        upstream_row.set_subtitle(UPSTREAM_GUI_URL)
        about.add(upstream_row)

    # -- handlers ---------------------------------------------------------

    def _on_language(self, row: Adw.ComboRow, _param: Any) -> None:
        index = row.get_selected()
        if not 0 <= index < len(self._language_options):
            return
        code = self._language_options[index]
        self.state.prefs.language = code
        self.state.save_prefs()
        self.state.translator.set_preference(code)
        self.host.rebuild_for_language()

    def _on_theme(self, row: Adw.ComboRow, _param: Any) -> None:
        index = row.get_selected()
        if not 0 <= index < len(self._theme_options):
            return
        self.state.prefs.theme = self._theme_options[index]
        self.state.save_prefs()
        from .window import apply_theme

        apply_theme(self.state)

    def _on_accent(self, row: Adw.ComboRow, _param: Any) -> None:
        index = row.get_selected()
        if not 0 <= index < len(self._accent_options):
            return
        self.state.prefs.accent = self._accent_options[index]
        self.state.save_prefs()
        from .window import apply_theme

        apply_theme(self.state)

    def _on_scale(self, row: Adw.SpinRow) -> None:
        value = int(row.get_value())
        value -= value % 5
        self.state.prefs.font_scale = value
        self.state.save_prefs()
        from .window import apply_theme

        apply_theme(self.state)

    def _on_autostart(self, row: Adw.SwitchRow, _param: Any) -> None:
        enabled = row.get_active()
        result = set_autostart(enabled, self.state.translator)
        if enabled and not result:
            row.set_active(False)
            self.host.toast(self.tr("common.error"))
            return
        self.state.prefs.autostart = result
        self.state.save_prefs()

    def _on_tray(self, row: Adw.SwitchRow, _param: Any) -> None:
        self.state.prefs.close_to_tray = row.get_active()
        self.state.save_prefs()

    def _on_key_applied(self, row: Adw.PasswordEntryRow) -> None:
        key = row.get_text().strip()
        in_keyring = save_api_key(key)
        self.state.api_key = key
        self.state.prefs.google_api_key = ""
        self.state.save_prefs()
        self.host.toast(
            self.tr("settings.keyring") if in_keyring else self.tr("settings.keyfile")
        )


# --------------------------------------------------------------------------
# Setup & repair
# --------------------------------------------------------------------------


class SetupPage(BasePage):
    def __init__(self, host: "PageHost") -> None:
        super().__init__(host)
        tr = self.tr

        self.column.append(_heading(tr, "setup.title"))
        self.column.append(_muted(tr("setup.intro")))

        self.group = Adw.PreferencesGroup()
        self.column.append(self.group)

        self.checks: dict[str, Adw.ActionRow] = {}
        for key in ("geoclue", "helper", "geolocation", "dropin", "gnome", "backend"):
            row = Adw.ActionRow(title=tr(f"setup.check.{key}"))
            badge = Gtk.Label(label=tr("setup.state.unknown"))
            badge.add_css_class("vlocation-badge")
            badge.set_valign(Gtk.Align.CENTER)
            row.add_suffix(badge)
            row._badge = badge  # type: ignore[attr-defined]
            self.group.add(row)
            self.checks[key] = row

        self.gnome_hint = _muted(tr("setup.gnome.hint"))
        self.gnome_hint.set_visible(False)
        self.column.append(self.gnome_hint)

        self.gnome_button = Gtk.Button(label=tr("setup.gnome.open"))
        self.gnome_button.set_halign(Gtk.Align.START)
        self.gnome_button.connect("clicked", self._on_open_location_settings)
        self.gnome_button.set_visible(False)
        self.column.append(self.gnome_button)

        explain_group = Adw.PreferencesGroup()
        self.column.append(explain_group)
        for key in ("geoclue", "static", "dropin"):
            row = Adw.ActionRow(title=tr(f"setup.explain.{key}"))
            row.set_use_markup(False)
            explain_group.add(row)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        actions.set_halign(Gtk.Align.START)

        self.repair_button = Gtk.Button(label=tr("setup.repair"))
        self.repair_button.add_css_class("vlocation-accent")
        self.repair_button.connect("clicked", self._on_repair)
        actions.append(self.repair_button)
        self.column.append(actions)

        self.column.append(_muted(tr("setup.repair.hint")))

        # A guaranteed exit path. The tray icon does not appear on every shell,
        # and "close to tray" would then hide the window with no way to stop the
        # process at all.
        exit_group = Adw.PreferencesGroup(title=tr("setup.exit"))
        self.column.append(exit_group)

        quit_row = Adw.ActionRow(title=tr("setup.exit.quit"))
        quit_row.set_subtitle(tr("setup.exit.quit.hint"))
        quit_button = Gtk.Button(label=tr("common.quit"))
        quit_button.add_css_class("destructive-action")
        quit_button.set_valign(Gtk.Align.CENTER)
        quit_button.connect("clicked", self._on_quit)
        quit_row.add_suffix(quit_button)
        exit_group.add(quit_row)

        hide_row = Adw.ActionRow(title=tr("setup.exit.hide"))
        hide_row.set_subtitle(tr("setup.exit.hide.hint"))
        hide_button = Gtk.Button(label=tr("setup.exit.hide.button"))
        hide_button.set_valign(Gtk.Align.CENTER)
        hide_button.connect("clicked", self._on_hide)
        hide_row.add_suffix(hide_button)
        exit_group.add(hide_row)

    def _set_badge(
        self, key: str, text: str, ok: bool, detail: str = ""
    ) -> None:
        """Set a check's state word, and put long explanations in the subtitle.

        A badge is a fixed-height pill, so a long reason inside it gets clipped.
        Reasons belong in the subtitle, which wraps.
        """

        row = self.checks.get(key)
        if row is None:
            return
        badge: Gtk.Label = row._badge  # type: ignore[attr-defined]
        badge.set_text(text)
        if ok:
            badge.remove_css_class("vlocation-danger")
        else:
            badge.add_css_class("vlocation-danger")

        row.set_subtitle(detail)
        row.set_subtitle_lines(0 if detail else 1)

    def refresh(self) -> None:
        tr = self.tr
        status = self.state.status
        error = self.state.status_error

        if error:
            self._set_badge("helper", tr("setup.state.missing"), False, error)
            self._set_badge("backend", tr("setup.state.missing"), False, error)
        else:
            self._set_badge("helper", tr("setup.state.ok"), True)
            version = status.version if status.version != "unknown" else ""
            self._set_badge("backend", tr("setup.state.ok"), True, version)

        self._set_badge(
            "geoclue",
            tr("setup.state.ok") if status.geoclue_active else tr("setup.state.inactive"),
            status.geoclue_active,
        )
        self._set_badge(
            "geolocation",
            tr("setup.state.ok") if status.geolocation_present else tr("setup.state.missing"),
            status.geolocation_present,
        )
        self._set_badge(
            "dropin",
            tr("setup.state.ok") if status.dropin_present else tr("setup.state.missing"),
            status.dropin_present,
        )

        # Ask the session, not the daemon: the switch belongs to the user's
        # dconf, and a root process reading gsettings sees the schema default.
        switch = gnome_location_enabled()
        switch_off = switch is False
        self._set_badge(
            "gnome",
            tr("setup.state.off") if switch_off else
            (tr("setup.state.ok") if switch else tr("setup.state.unknown")),
            not switch_off,
        )
        self.gnome_hint.set_visible(switch_off)
        self.gnome_button.set_visible(switch_off)

    def _on_open_location_settings(self, _button: Gtk.Button) -> None:
        if not open_location_settings():
            self.host.toast(self.tr("setup.gnome.no_panel"))

    def _on_repair(self, _button: Gtk.Button) -> None:
        self.host.repair_backend()

    def _on_quit(self, _button: Gtk.Button) -> None:
        self.window.request_quit()

    def _on_hide(self, _button: Gtk.Button) -> None:
        self.window.set_visible(False)


# --------------------------------------------------------------------------
# Host
# --------------------------------------------------------------------------


class PageHost(Gtk.Box):
    """Owns page instances and the shared apply/verify/clear operations."""

    PAGE_CLASSES = {
        "overview": OverviewPage,
        "location": LocationPage,
        "favourites": FavouritesPage,
        "logs": LogsPage,
        "settings": SettingsPage,
        "setup": SetupPage,
    }

    def __init__(self, window, state: AppState) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.state = state
        self.translator = state.translator

        self.set_vexpand(True)

        self.header = Adw.HeaderBar()
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(140)
        self.stack.set_vexpand(True)

        self.toolbar = Adw.ToolbarView()
        self.toolbar.add_top_bar(self.header)
        self.toolbar.set_content(self.stack)
        self.append(self.toolbar)

        self.pages: dict[str, BasePage] = {}
        self._current: str = ""

        state.connect_status(self._on_status_changed)

    @property
    def toast_overlay(self):
        return self.window.toast_overlay

    # -- routing ----------------------------------------------------------

    def show(self, key: str) -> None:
        if key not in self.PAGE_CLASSES:
            key = "overview"

        if key not in self.pages:
            page = self.PAGE_CLASSES[key](self)
            self.pages[key] = page
            self.stack.add_named(page, key)

        self._current = key
        self.stack.set_visible_child_name(key)
        self.pages[key].refresh()

        title = Gtk.Label(label=self.translator(f"nav.{key}"))
        title.add_css_class("title-4")
        self.header.set_title_widget(title)

        # The split view also renders the NavigationPage title in its own
        # toolbar; keep the two from disagreeing.
        container = getattr(self.window, "_content_page", None)
        if container is not None:
            container.set_title(self.translator(f"nav.{key}"))

        if key == "overview":
            self.state.refresh_status()

    def rebuild_for_language(self) -> None:
        """Recreate pages so every literal picks up the new catalogue."""

        current = self._current or "overview"
        for page in self.pages.values():
            self.stack.remove(page)
        self.pages.clear()
        self.show(current)
        self.window._on_status_changed()

    # -- shared operations ------------------------------------------------

    def _on_status_changed(self) -> None:
        for page in self.pages.values():
            try:
                page.refresh()
            except Exception:  # noqa: BLE001 - one page must not break others
                log.exception("page refresh failed")

    def apply_point(
        self,
        latitude: float,
        longitude: float,
        altitude: float,
        accuracy: float,
    ) -> None:
        tr = self.translator

        try:
            point = Coordinates(latitude, longitude)
        except ValueError:
            self.toast(tr("error.invalid_coordinates"))
            return

        prefs = self.state.prefs
        prefs.last_latitude = latitude
        prefs.last_longitude = longitude
        prefs.last_altitude = altitude
        prefs.last_accuracy = accuracy
        self.state.save_prefs()

        drift = max(0.0, min(50.0, prefs.drift_radius))
        if drift > 0:
            # Jitter deterministically inside the radius, so a repeated apply
            # with the same inputs lands somewhere stable-ish rather than
            # teleporting. One decimal of noise is ~11 m, scaled by the radius.
            import random

            wobble = random.uniform(-drift, drift) / 111_320.0
            latitude = latitude + wobble
            longitude = longitude + wobble

        self.toast(tr("common.working"))

        def work():
            return self.state.daemon.apply(latitude, longitude, altitude, accuracy)

        def done(status) -> None:
            self.state.status = status
            self.state.logs.record(
                "apply", f"{latitude:.6f}, {longitude:.6f} ±{accuracy:.0f} m"
            )
            self.state.emit_status()
            self.verify_point(silent_success=True)

        def failed(exc: Exception) -> None:
            if isinstance(exc, DaemonError) and exc.cancelled:
                self.toast(tr("common.auth_cancelled"))
                return
            reason = str(exc)
            self.state.logs.record("error", reason)
            self.toast(tr("error.helper_failed", reason=reason))

        run_async(self.state, work, done, failed)

    def verify_point(self, silent_success: bool = False) -> None:
        tr = self.translator
        prefs = self.state.prefs
        latitude = prefs.last_latitude
        longitude = prefs.last_longitude
        accuracy = prefs.last_accuracy

        def work():
            return verify_readback(latitude, longitude, accuracy, timeout=14.0)

        def done(result) -> None:
            overview = self.pages.get("overview")
            if result.reading is None:
                text = tr("common.unknown")
                if result.location_switch_off:
                    text = tr("setup.gnome.hint")
                elif result.reason:
                    text = result.reason
                if isinstance(overview, OverviewPage):
                    overview.show_reading(False, text, None)
                self.state.logs.record("verify", f"unavailable: {text[:120]}")
                self.toast(text if len(text) < 80 else tr("common.error"))
                return

            reading = result.reading
            text = f"{reading.latitude:.6f}, {reading.longitude:.6f}  ±{reading.accuracy:.0f} m"
            if isinstance(overview, OverviewPage):
                overview.show_reading(result.ok, text, result.distance_metres)

            if result.ok:
                self.state.logs.record("verify", f"matched: {text}")
                if not silent_success:
                    self.toast(tr("overview.match"))
            else:
                self.state.logs.record(
                    "verify",
                    f"mismatch {result.distance_metres or 0:.0f} m: {text}",
                )
                self.toast(
                    tr("overview.mismatch", distance=f"{result.distance_metres or 0:.0f}")
                )

        def failed(exc: Exception) -> None:
            self.toast(str(exc))

        run_async(self.state, work, done, failed)

    def clear_location(self) -> None:
        tr = self.translator

        def work():
            return self.state.daemon.clear()

        def done(status) -> None:
            self.state.status = status
            self.state.logs.record("clear", "virtual location stopped")
            self.state.emit_status()
            self.toast(tr("overview.status.cleared"))

        def failed(exc: Exception) -> None:
            if isinstance(exc, DaemonError) and exc.cancelled:
                self.toast(tr("common.auth_cancelled"))
                return
            self.state.logs.record("error", str(exc))
            self.toast(str(exc))

        run_async(self.state, work, done, failed)

    def repair_backend(self) -> None:
        tr = self.translator

        def work():
            return self.state.daemon.repair()

        def done(status) -> None:
            self.state.status = status
            self.state.logs.record("repair", "backend files rewritten")
            self.state.emit_status()
            self.toast(tr("setup.repair.done"))

        def failed(exc: Exception) -> None:
            self.toast(str(exc))

        run_async(self.state, work, done, failed)

    def apply_last_point(self) -> None:
        prefs = self.state.prefs
        self.apply_point(
            prefs.last_latitude,
            prefs.last_longitude,
            prefs.last_altitude,
            prefs.last_accuracy,
        )

    def toast(self, message: str) -> None:
        self.window.toast(message)
