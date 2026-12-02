"""Coordinate parsing and formatting.

Sarab Desktop accepts four input shapes for a location and so does this port:

* decimal ``51.5074,-0.1278``
* degrees / minutes / seconds ``51°30'26.6"N 0°07'39.9"W``
* a Google Maps URL (``@lat,lon``, ``!3dlat!4dlon`` or ``?q=lat,lon``)
* nothing at all, when the user is dragging on the map instead

Everything here is pure and side-effect free, which keeps it testable without
a display server.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

from .constants import LATITUDE_RANGE, LONGITUDE_RANGE

# --------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Coordinates:
    """A validated WGS84 point."""

    latitude: float
    longitude: float

    def __post_init__(self) -> None:
        if not is_valid(self.latitude, self.longitude):
            raise ValueError(f"coordinates out of range: {self.latitude}, {self.longitude}")

    def as_tuple(self) -> tuple[float, float]:
        return (self.latitude, self.longitude)

    def formatted(self) -> str:
        """Six decimals, which is ~11 cm — plenty for a location mock."""
        return f"{self.latitude:.6f}, {self.longitude:.6f}"

    def dms(self) -> str:
        return f"{to_dms(self.latitude, True)} {to_dms(self.longitude, False)}"

    def is_close_to(self, other: "Coordinates", metres: float) -> bool:
        return haversine_metres(self, other) <= metres


def is_valid(latitude: float, longitude: float) -> bool:
    if not (isinstance(latitude, (int, float)) and isinstance(longitude, (int, float))):
        return False
    if math.isnan(latitude) or math.isnan(longitude):
        return False
    if math.isinf(latitude) or math.isinf(longitude):
        return False
    return (
        LATITUDE_RANGE[0] <= latitude <= LATITUDE_RANGE[1]
        and LONGITUDE_RANGE[0] <= longitude <= LONGITUDE_RANGE[1]
    )


def haversine_metres(a: Coordinates, b: Coordinates) -> float:
    """Great-circle distance, good enough for the drift and verification checks."""

    radius = 6_371_008.8
    lat1, lon1 = math.radians(a.latitude), math.radians(a.longitude)
    lat2, lon2 = math.radians(b.latitude), math.radians(b.longitude)
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(h)))


# --------------------------------------------------------------------------
# Decimal / DMS
# --------------------------------------------------------------------------

_DECIMAL_PAIR = re.compile(
    r"^\s*(?P<lat>[+-]?\d{1,3}(?:\.\d+)?)\s*[,;\s]\s*(?P<lon>[+-]?\d{1,3}(?:\.\d+)?)\s*$"
)

# 51°30'26.6"N   51 30 26.6 N   51°30.443'N   51.5074N 0.1278W
_DMS_TOKEN = re.compile(
    r"""
    (?P<deg>[+-]?\d{1,3}(?:\.\d+)?)
    \s*(?:°|d|deg|\s)\s*
    (?:(?P<min>\d{1,2}(?:\.\d+)?)\s*(?:'|m|min|\s))?\s*
    (?:(?P<sec>\d{1,2}(?:\.\d+)?)\s*(?:"|s|sec|\s))?\s*
    (?P<hemi>[NSEWnsew])?
    """,
    re.VERBOSE,
)


def to_dms(value: float, is_latitude: bool) -> str:
    """Format a decimal degree as ``51°30'26.6"N``."""

    hemi = ("N" if value >= 0 else "S") if is_latitude else ("E" if value >= 0 else "W")
    magnitude = abs(value)
    degrees = int(magnitude)
    minutes_full = (magnitude - degrees) * 60
    minutes = int(minutes_full)
    seconds = (minutes_full - minutes) * 60
    return f"{degrees}°{minutes:02d}'{seconds:04.1f}\"{hemi}"


def _apply_hemisphere(value: float, hemi: Optional[str]) -> float:
    if not hemi:
        return value
    hemi = hemi.upper()
    if hemi in ("S", "W"):
        return -abs(value)
    return abs(value)


def parse_dms(text: str) -> Optional[Coordinates]:
    """Parse a DMS pair. Returns ``None`` when the text is not a DMS pair."""

    normalised = unicodedata.normalize("NFKC", text).strip()
    if not normalised:
        return None
    tokens = _DMS_TOKEN.findall(normalised)
    if len(tokens) < 2:
        return None

    values: list[float] = []
    for deg, minutes, seconds, hemi in tokens:
        try:
            magnitude = abs(float(deg))
            if minutes:
                magnitude += float(minutes) / 60
            if seconds:
                magnitude += float(seconds) / 3600
            signed = _apply_hemisphere(magnitude, hemi)
            if hemi:
                sign = -1 if hemi.upper() in ("S", "W") else 1
                signed = magnitude * sign
            else:
                signed = magnitude if float(deg) >= 0 else -magnitude
            values.append(signed)
        except ValueError:
            return None
        if len(values) == 2:
            break

    if len(values) < 2:
        return None
    if is_valid(values[0], values[1]):
        return Coordinates(values[0], values[1])
    return None


# --------------------------------------------------------------------------
# URLs
# --------------------------------------------------------------------------

_MAPS_AT = re.compile(r"@(?P<lat>-?\d+(?:\.\d+)?),(?P<lon>-?\d+(?:\.\d+)?)")
_MAPS_BANG = re.compile(r"!3d(?P<lat>-?\d+(?:\.\d+)?)!4d(?P<lon>-?\d+(?:\.\d+)?)")
_MAPS_QUERY = re.compile(
    r"[?&](?:q|query|ll|center|destination)=(?P<lat>-?\d+(?:\.\d+)?),(?P<lon>-?\d+(?:\.\d+)?)"
)


def parse_maps_url(text: str) -> Optional[Coordinates]:
    """Extract a point from a Google Maps (or generic maps) URL.

    Order matters: ``!3d/!4d`` is the marker the user actually clicked, while
    ``@lat,lon`` is only the viewport centre. Sarab Desktop makes the same
    choice, so keep it.
    """

    stripped = text.strip()
    if not stripped.lower().startswith(("http://", "https://")):
        return None
    if not any(host in stripped.lower() for host in ("google.", "maps.", "bing.", "apple.")):
        return None

    for pattern in (_MAPS_BANG, _MAPS_QUERY, _MAPS_AT):
        match = pattern.search(stripped)
        if not match:
            continue
        try:
            lat = float(match.group("lat"))
            lon = float(match.group("lon"))
        except (TypeError, ValueError):
            continue
        if is_valid(lat, lon):
            return Coordinates(lat, lon)
    return None


# --------------------------------------------------------------------------
# The one entry point the UI needs
# --------------------------------------------------------------------------


def parse_any(text: str) -> Optional[Coordinates]:
    """Best-effort parse of any supported user input.

    Order: URL, then DMS, then plain decimal, then ``lat lon`` with no comma.
    """

    if not text:
        return None
    stripped = unicodedata.normalize("NFKC", text).strip()
    if not stripped:
        return None

    url_point = parse_maps_url(stripped)
    if url_point:
        return url_point

    match = _DECIMAL_PAIR.match(stripped)
    if match:
        try:
            lat = float(match.group("lat"))
            lon = float(match.group("lon"))
        except ValueError:
            return None
        if is_valid(lat, lon):
            return Coordinates(lat, lon)

    dms_point = parse_dms(stripped)
    if dms_point:
        return dms_point

    return None
