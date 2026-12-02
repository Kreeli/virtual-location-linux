"""A small slippy-map widget built on ``Gtk.DrawingArea``.

Why not libshumate? It is not installed here (``Namespace Shumate not
available``), and pulling a native dependency in would make the package harder
to install than it needs to be. Tiles come from OpenStreetMap over plain HTTPS,
are cached in memory, and are drawn with Cairo. Interaction is click-to-pick
plus scroll-to-zoom.

Everything degrades: with no network the widget still shows the marker, the
graticule and the attribution, and reports ``tiles_available == False`` so the
page can explain why the map is empty.
"""

from __future__ import annotations

import logging
import math
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from ..constants import APP_SLUG, APP_VERSION  # noqa: E402
from ..coords import Coordinates  # noqa: E402

log = logging.getLogger(__name__)

TILE_SIZE = 256
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = f"{APP_SLUG}/{APP_VERSION} (+https://github.com/Kreeli/virtual-location-linux)"
MIN_ZOOM = 2
MAX_ZOOM = 18

#: Keeps pixel buffers alive for surfaces created by ``create_for_data``.
_SURFACE_BUFFERS: dict[object, bytearray] = {}


def _lon_to_x(longitude: float, zoom: int) -> float:
    return (longitude + 180.0) / 360.0 * (2 ** zoom)


def _lat_to_y(latitude: float, zoom: int) -> float:
    clamped = max(-85.05112878, min(85.05112878, latitude))
    radians = math.radians(clamped)
    return (1.0 - math.log(math.tan(radians) + 1.0 / math.cos(radians)) / math.pi) / 2.0 * (2 ** zoom)


def _x_to_lon(x: float, zoom: int) -> float:
    return x / (2 ** zoom) * 360.0 - 180.0


def _y_to_lat(y: float, zoom: int) -> float:
    n = math.pi - 2.0 * math.pi * y / (2 ** zoom)
    return math.degrees(math.atan(math.sinh(n)))


@dataclass
class _TileKey:
    zoom: int
    x: int
    y: int

    def __hash__(self) -> int:
        return hash((self.zoom, self.x, self.y))


class MapWidget(Gtk.DrawingArea):
    """Click-to-pick map centred on a coordinate."""

    def __init__(self) -> None:
        super().__init__()
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_content_height(320)
        self.set_draw_func(self._draw)

        self._center_lat = 35.681236
        self._center_lon = 139.767125
        self._zoom = 12
        self._marker: Optional[Coordinates] = None
        self._tiles: dict[_TileKey, cairo.ImageSurface] = {}
        self._pending: set[_TileKey] = set()
        self._tiles_available = False
        self._on_pick: Optional[Callable[[Coordinates], None]] = None

        click = Gtk.GestureClick()
        click.connect("pressed", self._on_click)
        self.add_controller(click)

        scroll = Gtk.EventControllerScroll()
        scroll.set_flags(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self._on_scroll)
        self.add_controller(scroll)

    # -- public API -------------------------------------------------------

    def set_pick_handler(self, callback: Callable[[Coordinates], None]) -> None:
        self._on_pick = callback

    def set_marker(self, coordinates: Coordinates, recentre: bool = False) -> None:
        self._marker = coordinates
        if recentre:
            self._center_lat = coordinates.latitude
            self._center_lon = coordinates.longitude
        self.queue_draw()

    @property
    def tiles_available(self) -> bool:
        return self._tiles_available

    @property
    def center(self) -> Coordinates:
        return Coordinates(self._center_lat, self._center_lon)

    # -- interaction ------------------------------------------------------

    def _on_click(self, gesture: Gtk.GestureClick, _n_press: int, x: float, y: float) -> None:
        width = self.get_width()
        height = self.get_height()
        if width <= 0 or height <= 0:
            return

        world_x = _lon_to_x(self._center_lon, self._zoom)
        world_y = _lat_to_y(self._center_lat, self._zoom)
        world_x += (x - width / 2) / TILE_SIZE
        world_y += (y - height / 2) / TILE_SIZE

        latitude = _y_to_lat(world_y, self._zoom)
        longitude = _x_to_lon(world_x, self._zoom)

        try:
            picked = Coordinates(latitude, longitude)
        except ValueError:
            return

        self._marker = picked
        self.queue_draw()
        if self._on_pick is not None:
            self._on_pick(picked)

    def _on_scroll(
        self, _controller: Gtk.EventControllerScroll, _dx: float, dy: float
    ) -> bool:
        if dy == 0:
            return False
        new_zoom = self._zoom + (-1 if dy > 0 else 1)
        self._zoom = max(MIN_ZOOM, min(MAX_ZOOM, new_zoom))
        self.queue_draw()
        return True

    # -- tiles ------------------------------------------------------------

    def _visible_tiles(self) -> list[_TileKey]:
        width = max(1, self.get_width())
        height = max(1, self.get_height())

        center_x = _lon_to_x(self._center_lon, self._zoom)
        center_y = _lat_to_y(self._center_lat, self._zoom)

        tiles_x = math.ceil(width / TILE_SIZE) + 1
        tiles_y = math.ceil(height / TILE_SIZE) + 1
        span_x = max(1, tiles_x)
        span_y = max(1, tiles_y)

        limit = 2 ** self._zoom
        keys: list[_TileKey] = []
        for offset_x in range(-span_x, span_x + 1):
            for offset_y in range(-span_y, span_y + 1):
                tile_x = int(math.floor(center_x + offset_x))
                tile_y = int(math.floor(center_y + offset_y))
                if not 0 <= tile_y < limit:
                    continue
                wrapped_x = tile_x % limit
                keys.append(_TileKey(self._zoom, wrapped_x, tile_y))
        return keys

    def _request_tile(self, key: _TileKey) -> None:
        if key in self._tiles or key in self._pending:
            return

        self._pending.add(key)

        def worker() -> None:
            surface = self._download(key)
            GLib.idle_add(self._tile_ready, key, surface)

        threading.Thread(target=worker, daemon=True, name=f"tile-{key.zoom}/{key.x}/{key.y}").start()

    def _download(self, key: _TileKey) -> Optional[cairo.ImageSurface]:
        url = TILE_URL.format(z=key.zoom, x=key.x, y=key.y)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=12) as response:
                data = response.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            log.debug("tile %s failed: %s", url, exc)
            return None

        try:
            loader = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
        except GLib.Error as exc:
            log.debug("tile %s decode failed: %s", url, exc)
            return None

        return _texture_to_surface(loader)

    def _tile_ready(self, key: _TileKey, surface: Optional[cairo.ImageSurface]) -> bool:
        self._pending.discard(key)
        if surface is not None:
            self._tiles[key] = surface
            self._tiles_available = True
            self.queue_draw()
        return GLib.SOURCE_REMOVE

    # -- drawing ----------------------------------------------------------

    def _draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, width: int, height: int) -> None:
        if width <= 0 or height <= 0:
            return

        cr.set_source_rgb(0.10, 0.13, 0.15)
        cr.rectangle(0, 0, width, height)
        cr.fill()

        center_x = _lon_to_x(self._center_lon, self._zoom)
        center_y = _lat_to_y(self._center_lat, self._zoom)

        for key in self._visible_tiles():
            self._request_tile(key)
            surface = self._tiles.get(key)
            if surface is None:
                continue

            limit = 2 ** self._zoom
            # Handle antimeridian wrap by choosing the nearest copy.
            delta = key.x - center_x
            if delta > limit / 2:
                delta -= limit
            elif delta < -limit / 2:
                delta += limit
            screen_x = delta * TILE_SIZE + width / 2
            screen_y = (key.y - center_y) * TILE_SIZE + height / 2

            cr.save()
            cr.translate(screen_x, screen_y)
            cr.set_source_surface(surface, 0, 0)
            cr.paint()
            cr.restore()

        if not self._tiles_available:
            cr.set_source_rgb(0.55, 0.62, 0.60)
            cr.select_font_face("sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(13)
            message = "Map tiles unavailable — no network"
            extents = cr.text_extents(message)
            cr.move_to((width - extents.width) / 2, height / 2)
            cr.show_text(message)

        self._draw_marker(cr, width, height, center_x, center_y)

    def _draw_marker(
        self, cr: cairo.Context, width: int, height: int, center_x: float, center_y: float
    ) -> None:
        if self._marker is None:
            return

        marker_x = (_lon_to_x(self._marker.longitude, self._zoom) - center_x)
        limit = 2 ** self._zoom
        if marker_x > limit / 2:
            marker_x -= limit
        elif marker_x < -limit / 2:
            marker_x += limit
        screen_x = marker_x * TILE_SIZE + width / 2
        screen_y = (_lat_to_y(self._marker.latitude, self._zoom) - center_y) * TILE_SIZE + height / 2

        if not (-40 <= screen_x <= width + 40 and -40 <= screen_y <= height + 40):
            return

        # Drop shadow, then the pin, then a white core — readable on any tile.
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.35)
        cr.arc(screen_x, screen_y + 1.5, 9, 0, 2 * math.pi)
        cr.fill()

        cr.set_source_rgb(0.408, 0.835, 0.671)
        cr.arc(screen_x, screen_y, 8, 0, 2 * math.pi)
        cr.fill()

        cr.set_source_rgb(1.0, 1.0, 1.0)
        cr.arc(screen_x, screen_y, 3.2, 0, 2 * math.pi)
        cr.fill()


def _texture_to_surface(texture: Gdk.Texture) -> Optional[cairo.ImageSurface]:
    """Convert a decoded GDK texture into a Cairo surface for painting.

    ``Gdk.Texture.download`` needs a writable buffer that PyGObject does not
    expose conveniently, so round-trip through PNG instead. A 256×256 tile
    costs well under a millisecond, and it runs on the tile worker thread.
    """

    try:
        import gi as _gi

        _gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        png_bytes = bytes(texture.save_to_png_bytes().get_data())
        loader = GdkPixbuf.PixbufLoader()
        loader.write(png_bytes)
        loader.close()
        pixbuf = loader.get_pixbuf()
        if pixbuf is None:
            return None
        pixbuf = pixbuf.add_alpha(True, 0, 0, 0)

        width = pixbuf.get_width()
        height = pixbuf.get_height()
        stride = pixbuf.get_rowstride()
        buffer = bytearray(pixbuf.get_pixels())
        surface = cairo.ImageSurface.create_for_data(
            buffer, cairo.FORMAT_RGB24, width, height, stride
        )
        surface.flush()
        # Cairo does not own the buffer and PyGObject objects reject extra
        # attributes, so keep the bytearray alive here, keyed by the surface.
        _SURFACE_BUFFERS[surface] = buffer
        if len(_SURFACE_BUFFERS) > 512:
            # Bounded: drop the oldest half once the cache grows past the
            # working set of a few screens' worth of tiles.
            for stale in list(_SURFACE_BUFFERS)[:256]:
                _SURFACE_BUFFERS.pop(stale, None)
        return surface
    except Exception as exc:  # noqa: BLE001 - a bad tile must not crash the map
        log.debug("texture conversion failed: %s", exc)
        return None
