"""Tray icon via StatusNotifierItem, implemented directly on D-Bus.

Why not libayatana-appindicator? It links GTK **3**, and this application is
GTK 4. Loading both in one process is not supported, so the binding fails with
a version conflict. The SNI protocol itself is small and stable, and
gnome-shell's ``ubuntu-appindicators`` extension (present in the default Ubuntu
session) already hosts it, so speaking it directly is both simpler and
dependency-free.

Exports on the session bus:

* ``org.kde.StatusNotifierItem`` at ``/StatusNotifierItem``
* ``com.canonical.dbusmenu`` at ``/MenuBar``
* registration with ``org.kde.StatusNotifierWatcher``
"""

from __future__ import annotations

import logging
import sys
import subprocess
import time
from typing import Any, Callable, Optional

import dbus
import dbus.service
from gi.repository import GLib

log = logging.getLogger(__name__)

WATCHER_BUS = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"
WATCHER_IFACE = "org.kde.StatusNotifierWatcher"

ITEM_IFACE = "org.kde.StatusNotifierItem"
ITEM_PATH = "/StatusNotifierItem"
PROPS_IFACE = "org.freedesktop.DBus.Properties"

MENU_IFACE = "com.canonical.dbusmenu"
MENU_PATH = "/MenuBar"

ITEM_CATEGORY = "ApplicationStatus"
ITEM_STATUS_ACTIVE = "Active"


class _MenuItem:
    """One clickable entry in the tray context menu."""

    def __init__(
        self,
        item_id: int,
        label: str,
        callback: Optional[Callable[[], None]] = None,
        *,
        enabled: bool = True,
        visible: bool = True,
        separator: bool = False,
    ) -> None:
        self.id = item_id
        self.label = label
        self.callback = callback
        self.enabled = enabled
        self.visible = visible
        self.separator = separator

    def properties(self) -> dict[str, Any]:
        if self.separator:
            return {"type": "separator", "visible": self.visible}
        return {
            "label": self.label,
            "enabled": self.enabled,
            "visible": self.visible,
        }


class TrayMenu(dbus.service.Object):
    """Minimal ``com.canonical.dbusmenu`` implementation.

    ``org.freedesktop.DBus.Properties.Get`` is implemented explicitly: the
    appindicator extension reads ``Menu`` through the standard Properties
    interface, and dbus-python does not synthesise it.
    """

    def __init__(self, bus: dbus.Bus, on_activate: Callable[[int], None]) -> None:
        super().__init__(bus, MENU_PATH)
        self._items: dict[int, _MenuItem] = {}
        self._order: list[int] = []
        self._on_activate = on_activate
        self._revision = 1

    def set_items(self, items: list[_MenuItem]) -> None:
        self._items = {item.id: item for item in items}
        self._order = [item.id for item in items]
        self._revision += 1
        try:
            self.LayoutUpdated(dbus.UInt32(self._revision), dbus.Int32(0))
            self.ItemsPropertiesUpdated(
                dbus.Array([str(i) for i in self._order], signature="s"),
                dbus.Dictionary({}, signature="sv"),
            )
        except dbus.DBusException:
            pass

    # -- standard Properties interface ------------------------------------

    def _all_props(self) -> dict[str, Any]:
        return {"Version": dbus.UInt32(3), "TextDirection": dbus.String("ltr"),
                "Status": dbus.String("normal"), "IconThemePath": dbus.Array([], signature="s")}

    @dbus.service.method(PROPS_IFACE, in_signature="ss", out_signature="v")
    def Get(self, interface_name, property_name):  # noqa: N802 - D-Bus name
        props = self._all_props()
        key = str(property_name)
        if key not in props:
            raise dbus.exceptions.DBusException(
                f"No such property {key}",
                name="org.freedesktop.DBus.Error.InvalidArgs",
            )
        return props[key]

    @dbus.service.method(PROPS_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface_name):  # noqa: N802 - D-Bus name
        return self._all_props()

    @dbus.service.method(PROPS_IFACE, in_signature="ssv", out_signature="")
    def Set(self, interface_name, property_name, value):  # noqa: N802
        pass

    # -- dbusmenu API -----------------------------------------------------

    @dbus.service.method(MENU_IFACE, in_signature="iias", out_signature="u(ia{sv}av)")
    def GetLayout(self, parent_id, recursion_depth, property_names) -> tuple:
        return (self._revision, self._layout_variant())

    @dbus.service.method(MENU_IFACE, in_signature="ai", out_signature="a(ia{sv})")
    def GetGroupProperties(self, ids) -> list[tuple]:
        target = [int(i) for i in ids] or self._order
        return [
            (dbus.Int32(item_id), dbus.Dictionary(self._items[item_id].properties(),
                                                  signature="sv"))
            for item_id in target
            if item_id in self._items
        ]

    @dbus.service.method(MENU_IFACE, in_signature="is", out_signature="v")
    def GetProperty(self, item_id, name) -> Any:
        item = self._items.get(int(item_id))
        if item is None:
            return dbus.String("")
        value = item.properties().get(str(name), "")
        return _to_variant(value)

    @dbus.service.method(MENU_IFACE, in_signature="isvu", out_signature="")
    def Event(self, item_id, event_id, data, timestamp) -> None:
        if str(event_id) != "clicked":
            return
        self._on_activate(int(item_id))

    @dbus.service.method(MENU_IFACE, in_signature="ai", out_signature="ai")
    def AboutToShow(self, ids) -> list[int]:
        return [dbus.Int32(i) for i in self._order]

    @dbus.service.signal(MENU_IFACE, signature="ui")
    def LayoutUpdated(self, revision, parent) -> None:  # noqa: N802 - D-Bus name
        pass

    @dbus.service.signal(MENU_IFACE, signature="asa{sv}")
    def ItemsPropertiesUpdated(self, updated, removed) -> None:  # noqa: N802
        pass

    # -- internals --------------------------------------------------------

    def _layout_variant(self) -> tuple:
        children = [
            (
                dbus.Int32(item_id),
                dbus.Dictionary(self._items[item_id].properties(), signature="sv"),
                dbus.Array([], signature="v"),
            )
            for item_id in self._order
        ]
        return (
            dbus.Int32(0),
            dbus.Dictionary({"children-display": dbus.String("submenu")}, signature="sv"),
            dbus.Array(children, signature="(ia{sv}av)"),
        )


def _to_variant(value: Any) -> dbus.types.Variant:
    if isinstance(value, bool):
        return dbus.Boolean(value)
    if isinstance(value, int):
        return dbus.Int32(value)
    return dbus.String(str(value))


class StatusNotifierTray(dbus.service.Object):
    """The SNI item object exported on the session bus.

    ``dbus.service.Object`` defaults to the *private* connection of the bus it
    is handed, and an object exported there is invisible under the well-known
    name the watcher was told about. Passing the connection explicitly is what
    makes ``org.kde.StatusNotifierItem-<pid>`` resolve to this object.
    """

    def __init__(
        self,
        bus: dbus.Bus,
        icon_name: str,
        title: str,
        on_activate: Callable[[], None],
        on_secondary: Optional[Callable[[], None]] = None,
    ) -> None:
        # Signature is (conn, object_path, bus_name). Passing bus_name is what
        # ties this object to the well-known name the watcher was told about;
        # without it the object is exported on the connection's default name
        # and the well-known name resolves to nothing.
        super().__init__(bus, ITEM_PATH)
        self._bus = bus
        self._icon_name = icon_name
        self._title = title
        self._on_activate = on_activate
        self._on_secondary = on_secondary or on_activate
        self.menu: Optional[TrayMenu] = None
        self._owns_name: Optional[str] = None

    # -- properties -------------------------------------------------------

    def _props(self) -> dict[str, dbus.types.Variant]:
        return {
            "Category": dbus.String(ITEM_CATEGORY),
            "Id": dbus.String("vlocation-for-linux"),
            "Title": dbus.String(self._title),
            "Status": dbus.String(ITEM_STATUS_ACTIVE),
            "IconName": dbus.String(self._icon_name),
            "IconThemePath": dbus.Array([], signature="s"),
            "Menu": dbus.ObjectPath(MENU_PATH),
            "ItemIsMenu": dbus.Boolean(True),
            "WindowId": dbus.Int32(0),
            "IconPixmap": dbus.Array(self._pixmap(), signature="(iiay)"),
        }

    @staticmethod
    def _pixmap() -> list:
        """A 22x22 ARGB32 dot, drawn here so the icon never depends on a theme.

        The extension accepts IconName but silently draws nothing when the name
        is missing from the icon theme it is using. Embedded pixels always work.
        """

        size = 22
        pixels = bytearray(size * size * 4)
        cx = cy = (size - 1) / 2.0
        radius = size / 2.0 - 1.0

        for y in range(size):
            for x in range(size):
                dx = x - cx
                dy = y - cy
                dist = (dx * dx + dy * dy) ** 0.5
                index = (y * size + x) * 4
                if dist <= radius:
                    # network byte order: A, R, G, B
                    pixels[index + 0] = 0xFF
                    pixels[index + 1] = 0x68
                    pixels[index + 2] = 0xD5
                    pixels[index + 3] = 0xAB
                else:
                    pixels[index + 0] = 0x00

        return [
            dbus.Struct(
                (dbus.Int32(size), dbus.Int32(size), dbus.ByteArray(bytes(pixels))),
                signature="iiay",
            )
        ]

    # -- standard Properties interface -------------------------------------
    #
    # dbus-python does not synthesise org.freedesktop.DBus.Properties, and the
    # Ubuntu appindicator extension reads Id/Menu through exactly that
    # interface. Without these three methods it logs
    # "Unknown method: Get" and destroys the indicator before drawing anything.

    @dbus.service.method(PROPS_IFACE, in_signature="ss", out_signature="v")
    def Get(self, interface_name, property_name):  # noqa: N802 - D-Bus name
        props = self._props()
        key = str(property_name)
        if key not in props:
            raise dbus.exceptions.DBusException(
                f"No such property {key}",
                name="org.freedesktop.DBus.Error.InvalidArgs",
            )
        return props[key]

    @dbus.service.method(PROPS_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface_name):  # noqa: N802 - D-Bus name
        return self._props()

    @dbus.service.method(PROPS_IFACE, in_signature="ssv", out_signature="")
    def Set(self, interface_name, property_name, value):  # noqa: N802
        pass

    @dbus.service.method(ITEM_IFACE, in_signature="s", out_signature="v")
    def GetProperty(self, name) -> Any:  # noqa: N802 - D-Bus name
        props = self._props()
        return props.get(str(name), dbus.String(""))

    @dbus.service.method(ITEM_IFACE, in_signature="", out_signature="a{sv}")
    def GetAllProperties(self) -> dict:  # noqa: N802
        return self._props()

    @dbus.service.signal(ITEM_IFACE, signature="")
    def NewIcon(self) -> None:  # noqa: N802
        pass

    @dbus.service.signal(ITEM_IFACE, signature="")
    def NewTitle(self) -> None:  # noqa: N802
        pass

    @dbus.service.signal(ITEM_IFACE, signature="")
    def NewStatus(self, status: str = ITEM_STATUS_ACTIVE) -> None:  # noqa: N802
        pass

    # -- actions ----------------------------------------------------------

    @dbus.service.method(ITEM_IFACE, in_signature="ii", out_signature="")
    def Activate(self, x, y) -> None:  # noqa: N802
        self._invoke(self._on_activate)

    @dbus.service.method(ITEM_IFACE, in_signature="ii", out_signature="")
    def SecondaryActivate(self, x, y) -> None:  # noqa: N802
        self._invoke(self._on_secondary)

    @dbus.service.method(ITEM_IFACE, in_signature="ii", out_signature="")
    def ContextMenu(self, x, y) -> None:  # noqa: N802
        pass

    @dbus.service.method(ITEM_IFACE, in_signature="ii", out_signature="")
    def Scroll(self, delta, orientation) -> None:  # noqa: N802
        pass

    @staticmethod
    def _invoke(callback: Callable[[], None]) -> None:
        # Tray callbacks arrive on the D-Bus thread; hop to the GTK loop.
        GLib.idle_add(lambda: (callback(), False)[1])

    # -- registration -----------------------------------------------------

    @property
    def unique_name(self) -> str:
        """The connection name this item is exported on."""

        return str(self._bus.get_unique_name())

    def register(self, service_name: str) -> bool:
        """Register this item with the watcher, from the connection that owns it.

        Self-registration is the only form that works: the watcher derives the
        item's identity from the message sender, so a helper process registering
        on our behalf is accepted silently and then dropped. Calling this on the
        same connection the object is exported on makes the item appear for every
        other process immediately.
        """

        try:
            watcher = self._bus.get_object(WATCHER_BUS, WATCHER_PATH)
            iface = dbus.Interface(watcher, WATCHER_IFACE)

            unique = str(self._bus.get_unique_name())
            iface.RegisterStatusNotifierItem(unique)
            log.info("tray registered as %s (alias %s)", unique, service_name)
            return True
        except dbus.DBusException as exc:
            log.info("no StatusNotifierWatcher (%s); tray disabled", exc)
            return False
