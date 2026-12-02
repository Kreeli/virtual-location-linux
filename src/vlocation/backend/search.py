"""Address search over Nominatim (default) or Google Geocoding.

Design constraints taken from Sarab Desktop, because they are the right ones:

* the provider is explicit and never silently switched on failure
* the Google key is only ever sent to Google, never logged, never exported
* a failure is reported as a failure, not papered over with a fallback result

Network work happens on a worker thread; callers get plain dataclasses back.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Optional

from ..constants import APP_SLUG, APP_VERSION
from ..coords import Coordinates

log = logging.getLogger(__name__)

USER_AGENT = f"{APP_SLUG}/{APP_VERSION} (+https://github.com/Kreeli/virtual-location-linux)"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
GOOGLE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
TIMEOUT_SECONDS = 15


@dataclass
class SearchResult:
    name: str
    latitude: float
    longitude: float
    provider: str

    @property
    def coordinates(self) -> Coordinates:
        return Coordinates(self.latitude, self.longitude)

    def detail(self) -> str:
        return f"{self.latitude:.6f}, {self.longitude:.6f}"


class SearchError(Exception):
    """Raised with a human-readable reason; the UI shows it verbatim."""


def search(
    query: str,
    provider: str = "nominatim",
    api_key: str = "",
    limit: int = 8,
) -> list[SearchResult]:
    """Search for places. Raises :class:`SearchError` on failure."""

    query = (query or "").strip()
    if not query:
        raise SearchError("empty query")

    if provider == "google":
        if not api_key:
            raise SearchError("a Google API key is required for Google search")
        return _google(query, api_key, limit)
    return _nominatim(query, limit)


def _nominatim(query: str, limit: int) -> list[SearchResult]:
    parameters = urllib.parse.urlencode(
        {"q": query, "format": "jsonv2", "limit": str(limit), "addressdetails": "1"}
    )
    request = urllib.request.Request(
        f"{NOMINATIM_URL}?{parameters}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    payload = _fetch_json(request, provider="OpenStreetMap")
    results: list[SearchResult] = []
    for entry in payload if isinstance(payload, list) else []:
        try:
            results.append(
                SearchResult(
                    name=_nominatim_label(entry),
                    latitude=float(entry["lat"]),
                    longitude=float(entry["lon"]),
                    provider="nominatim",
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return results


def _nominatim_label(entry: dict[str, Any]) -> str:
    display = str(entry.get("display_name") or "").strip()
    if display:
        return display
    name = str(entry.get("name") or "").strip()
    return name or "Unnamed place"


def _google(query: str, api_key: str, limit: int) -> list[SearchResult]:
    parameters = urllib.parse.urlencode({"address": query, "key": api_key})
    request = urllib.request.Request(
        f"{GOOGLE_URL}?{parameters}",
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    payload = _fetch_json(request, provider="Google", redact=api_key)

    status = str(payload.get("status", "")) if isinstance(payload, dict) else ""
    if status and status != "OK":
        message = str(payload.get("error_message") or status)
        raise SearchError(f"Google returned {status}: {message}")

    results: list[SearchResult] = []
    for entry in (payload.get("results") or [])[:limit]:
        try:
            location = entry["geometry"]["location"]
            results.append(
                SearchResult(
                    name=str(entry.get("formatted_address") or "Unnamed place"),
                    latitude=float(location["lat"]),
                    longitude=float(location["lng"]),
                    provider="google",
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return results


def _fetch_json(
    request: urllib.request.Request,
    *,
    provider: str,
    redact: str = "",
) -> Any:
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise SearchError(f"{provider} replied HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        reason = str(exc.reason)
        if redact:
            reason = reason.replace(redact, "[redacted]")
        raise SearchError(f"network error: {reason}") from exc
    except TimeoutError as exc:
        raise SearchError("the request timed out") from exc

    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise SearchError(f"{provider} returned a malformed response") from exc


def reverse(
    latitude: float,
    longitude: float,
    provider: str = "nominatim",
    api_key: str = "",
) -> Optional[str]:
    """Look up a human label for a point. Best effort; ``None`` on failure."""

    try:
        if provider == "google":
            if not api_key:
                return None
            parameters = urllib.parse.urlencode(
                {"latlng": f"{latitude},{longitude}", "key": api_key}
            )
            request = urllib.request.Request(
                f"{GOOGLE_URL}?{parameters}",
                headers={"Accept": "application/json", "User-Agent": USER_AGENT},
            )
            payload = _fetch_json(request, provider="Google", redact=api_key)
            results = payload.get("results") or []
            return str(results[0].get("formatted_address")) if results else None

        parameters = urllib.parse.urlencode(
            {"lat": f"{latitude:.6f}", "lon": f"{longitude:.6f}",
             "format": "jsonv2", "zoom": "16"}
        )
        request = urllib.request.Request(
            f"https://nominatim.openstreetmap.org/reverse?{parameters}",
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        payload = _fetch_json(request, provider="OpenStreetMap")
        if isinstance(payload, dict):
            return str(payload.get("display_name") or "") or None
    except SearchError as exc:
        log.info("reverse lookup failed: %s", exc)
    return None
