"""Persistent GUI state: preferences, favourites, and the operation log.

Everything lives under ``$XDG_CONFIG_HOME/vlocation-for-linux`` (usually
``~/.config``), which is user-private. No coordinates are ever written world
readable, and the log deliberately records *what changed* rather than being a
surveillance trail.

The Google API key is the one secret here. It is stored through libsecret
(GNOME Keyring) when available, with a documented fallback to a 0600 file so the
app still works on a minimal desktop without a running keyring daemon.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

from ..constants import (
    ACCURACY_RANGE,
    MAX_FAVOURITES,
    MAX_LOG_ENTRIES,
    MAX_NAME_LENGTH,
)
from ..coords import Coordinates, is_valid

log = logging.getLogger(__name__)

APP_DIR_NAME = "vlocation-for-linux"


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / APP_DIR_NAME


def _ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _write_json(path: Path, payload: Any) -> None:
    _ensure_private_dir(path.parent)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True, ensure_ascii=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def _read_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return None
    except (json.JSONDecodeError, OSError) as exc:
        log.warning("ignoring unreadable %s: %s", path, exc)
        return None


# --------------------------------------------------------------------------
# Preferences
# --------------------------------------------------------------------------


@dataclass
class Preferences:
    language: str = "auto"              # auto | zh-CN | zh-TW | ja-JP | en-US
    theme: str = "system"               # system | light | dark
    accent: str = "mint"                # mint | ocean | violet | amber
    font_scale: int = 100               # 90..125 in steps of 5
    last_latitude: float = 35.681236    # Tokyo Station — a neutral, public default
    last_longitude: float = 139.767125
    last_altitude: float = 0.0
    last_accuracy: float = 25.0
    last_name: str = ""
    drift_radius: float = 0.0           # 0..50 metres
    altitude_enabled: bool = False
    autostart: bool = False
    close_to_tray: bool = True
    search_provider: str = "nominatim"  # nominatim | google
    google_api_key: str = ""
    sidebar_width: int = 220
    window_width: int = 1120
    window_height: int = 760

    def clamp(self) -> "Preferences":
        """Coerce anything that could break the UI into a sane value."""

        if self.language not in ("auto", "zh-CN", "zh-TW", "ja-JP", "en-US"):
            self.language = "auto"
        if self.theme not in ("system", "light", "dark"):
            self.theme = "system"
        if self.accent not in ("mint", "ocean", "violet", "amber"):
            self.accent = "mint"
        self.font_scale = min(125, max(90, int(self.font_scale or 100)))
        self.font_scale -= self.font_scale % 5
        if not is_valid(float(self.last_latitude), float(self.last_longitude)):
            self.last_latitude, self.last_longitude = 35.681236, 139.767125
        self.last_altitude = max(-500.0, min(12000.0, float(self.last_altitude or 0.0)))
        self.last_accuracy = max(ACCURACY_RANGE[0], min(ACCURACY_RANGE[1], float(self.last_accuracy or 25.0)))
        self.drift_radius = max(0.0, min(50.0, float(self.drift_radius or 0.0)))
        self.last_name = (self.last_name or "")[:MAX_NAME_LENGTH]
        if self.search_provider not in ("nominatim", "google"):
            self.search_provider = "nominatim"
        self.sidebar_width = max(76, min(360, int(self.sidebar_width or 220)))
        self.window_width = max(880, int(self.window_width or 1120))
        self.window_height = max(600, int(self.window_height or 760))
        return self


class PreferencesStore:
    FILE_NAME = "settings.json"

    def __init__(self, directory: Optional[Path] = None) -> None:
        self.directory = directory or config_dir()
        self.path = self.directory / self.FILE_NAME
        self._cache: Optional[Preferences] = None

    def load(self) -> Preferences:
        if self._cache is not None:
            return self._cache
        raw = _read_json(self.path)
        if isinstance(raw, dict):
            known = {name for name in Preferences.__dataclass_fields__}
            prefs = Preferences(**{k: v for k, v in raw.items() if k in known})
        else:
            prefs = Preferences()
        self._cache = prefs.clamp()
        return self._cache

    def save(self, prefs: Preferences) -> None:
        prefs.clamp()
        self._cache = prefs
        _write_json(self.path, asdict(prefs))


# --------------------------------------------------------------------------
# Secrets
# --------------------------------------------------------------------------

SECRET_SCHEMA = "io.github.kreeli.VirtualLocation.GoogleApiKey"
SECRET_ATTRS = {"application": "vlocation-for-linux", "purpose": "google-geocoding"}


def secret_store_available() -> bool:
    try:
        import gi

        gi.require_version("Secret", "1")
        from gi.repository import Secret  # noqa: F401
    except (ImportError, ValueError):
        return False
    try:
        schema = Secret.Schema.new(
            SECRET_SCHEMA,
            Secret.SchemaFlags.NONE,
            {"application": Secret.SchemaAttributeType.STRING,
             "purpose": Secret.SchemaAttributeType.STRING},
        )
        service = Secret.Service.get_sync(Secret.ServiceFlags.NONE, None)
        return service is not None and bool(schema)
    except Exception:  # noqa: BLE001 - keyring problems are not fatal
        return False


def save_api_key(key: str) -> bool:
    """Store the Google key. Returns True when it went into the keyring."""

    if not key:
        clear_api_key()
        return False

    try:
        import gi

        gi.require_version("Secret", "1")
        from gi.repository import Secret

        schema = Secret.Schema.new(
            SECRET_SCHEMA,
            Secret.SchemaFlags.NONE,
            {"application": Secret.SchemaAttributeType.STRING,
             "purpose": Secret.SchemaAttributeType.STRING},
        )
        Secret.password_store_sync(
            schema, SECRET_ATTRS, Secret.COLLECTION_DEFAULT,
            "Virtual Location — Google Geocoding API key", key, None,
        )
        return True
    except Exception as exc:  # noqa: BLE001
        log.info("keyring unavailable (%s), using a 0600 file", exc)
        _write_secret_file(key)
        return False


def load_api_key() -> str:
    try:
        import gi

        gi.require_version("Secret", "1")
        from gi.repository import Secret

        schema = Secret.Schema.new(
            SECRET_SCHEMA,
            Secret.SchemaFlags.NONE,
            {"application": Secret.SchemaAttributeType.STRING,
             "purpose": Secret.SchemaAttributeType.STRING},
        )
        value = Secret.password_lookup_sync(schema, SECRET_ATTRS, None)
        if value:
            return value
    except Exception:  # noqa: BLE001
        pass
    return _read_secret_file()


def clear_api_key() -> None:
    try:
        import gi

        gi.require_version("Secret", "1")
        from gi.repository import Secret

        schema = Secret.Schema.new(
            SECRET_SCHEMA,
            Secret.SchemaFlags.NONE,
            {"application": Secret.SchemaAttributeType.STRING,
             "purpose": Secret.SchemaAttributeType.STRING},
        )
        Secret.password_clear_sync(schema, SECRET_ATTRS, None)
    except Exception:  # noqa: BLE001
        pass
    try:
        _secret_file_path().unlink()
    except FileNotFoundError:
        pass


def _secret_file_path() -> Path:
    return config_dir() / "google-api-key"


def _write_secret_file(key: str) -> None:
    path = _secret_file_path()
    _ensure_private_dir(path.parent)
    path.write_text(key, encoding="utf-8")
    os.chmod(path, 0o600)


def _read_secret_file() -> str:
    try:
        return _secret_file_path().read_text(encoding="utf-8").strip()
    except (FileNotFoundError, OSError):
        return ""


# --------------------------------------------------------------------------
# Favourites
# --------------------------------------------------------------------------


@dataclass
class Favourite:
    name: str
    latitude: float
    longitude: float
    created_at: float = field(default_factory=time.time)

    @property
    def coordinates(self) -> Coordinates:
        return Coordinates(self.latitude, self.longitude)

    def detail(self) -> str:
        return f"{self.latitude:.6f}, {self.longitude:.6f}"

    def to_payload(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_payload(cls, raw: dict[str, Any]) -> Optional["Favourite"]:
        try:
            name = str(raw["name"]).strip()[:MAX_NAME_LENGTH]
            latitude = float(raw["latitude"])
            longitude = float(raw["longitude"])
        except (KeyError, TypeError, ValueError):
            return None
        if not name or not is_valid(latitude, longitude):
            return None
        created = raw.get("created_at")
        try:
            created_at = float(created) if created is not None else time.time()
        except (TypeError, ValueError):
            created_at = time.time()
        return cls(name=name, latitude=latitude, longitude=longitude, created_at=created_at)


class FavouriteStore:
    FILE_NAME = "favourites.json"

    def __init__(self, directory: Optional[Path] = None) -> None:
        self.directory = directory or config_dir()
        self.path = self.directory / self.FILE_NAME
        self._items: Optional[list[Favourite]] = None

    def items(self) -> list[Favourite]:
        if self._items is None:
            raw = _read_json(self.path)
            items: list[Favourite] = []
            if isinstance(raw, list):
                for entry in raw:
                    if isinstance(entry, dict):
                        favourite = Favourite.from_payload(entry)
                        if favourite is not None:
                            items.append(favourite)
            self._items = items[:MAX_FAVOURITES]
        return list(self._items)

    def _persist(self) -> None:
        _write_json(self.path, [item.to_payload() for item in self._items or []])

    def add(self, name: str, latitude: float, longitude: float) -> tuple[bool, str]:
        name = (name or "").strip()
        if not name:
            return False, "empty_name"
        if len(name) > MAX_NAME_LENGTH:
            return False, "name_too_long"
        if not is_valid(latitude, longitude):
            return False, "invalid_coordinates"

        self.items()
        assert self._items is not None
        if len(self._items) >= MAX_FAVOURITES:
            return False, "too_many"
        if any(item.name == name for item in self._items):
            return False, "duplicate"

        self._items.append(Favourite(name=name, latitude=latitude, longitude=longitude))
        self._persist()
        return True, ""

    def remove(self, index: int) -> Optional[Favourite]:
        self.items()
        assert self._items is not None
        if not 0 <= index < len(self._items):
            return None
        removed = self._items.pop(index)
        self._persist()
        return removed

    def restore(self, favourite: Favourite) -> bool:
        """Undo a removal, respecting the cap and the duplicate rule."""

        self.items()
        assert self._items is not None
        if len(self._items) >= MAX_FAVOURITES:
            return False
        if any(item.name == favourite.name for item in self._items):
            return False
        self._items.append(favourite)
        self._items.sort(key=lambda item: item.created_at)
        self._persist()
        return True

    def replace_all(self, items: Iterable[Favourite]) -> None:
        self._items = list(items)[:MAX_FAVOURITES]
        self._persist()

    def export_payload(self) -> dict[str, Any]:
        return {
            "application": "vlocation-for-linux",
            "format": 1,
            "exported_at": time.time(),
            "favourites": [
                {"name": item.name, "latitude": item.latitude,
                 "longitude": item.longitude, "created_at": item.created_at}
                for item in self.items()
            ],
        }

    def import_payload(self, payload: Any) -> tuple[int, str]:
        """Import favourites, skipping anything invalid. Never raises."""

        entries: Any = payload
        if isinstance(payload, dict):
            entries = payload.get("favourites", [])
        if not isinstance(entries, list):
            return 0, "not_a_favourite_file"

        current = self.items()
        taken = {item.name for item in current}
        added = 0
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            favourite = Favourite.from_payload(entry)
            if favourite is None or favourite.name in taken:
                continue
            if len(current) >= MAX_FAVOURITES:
                break
            current.append(favourite)
            taken.add(favourite.name)
            added += 1

        if added:
            self.replace_all(current)
        return added, "" if added else "nothing_to_import"


# --------------------------------------------------------------------------
# Operation log
# --------------------------------------------------------------------------


@dataclass
class LogEntry:
    timestamp: float
    kind: str          # apply | clear | verify | repair | error | info
    message: str


class LogStore:
    FILE_NAME = "operations.log.json"

    def __init__(self, directory: Optional[Path] = None) -> None:
        self.directory = directory or config_dir()
        self.path = self.directory / self.FILE_NAME
        self._entries: Optional[list[LogEntry]] = None

    def entries(self) -> list[LogEntry]:
        if self._entries is None:
            raw = _read_json(self.path)
            parsed: list[LogEntry] = []
            if isinstance(raw, list):
                for entry in raw:
                    if not isinstance(entry, dict):
                        continue
                    try:
                        parsed.append(
                            LogEntry(
                                timestamp=float(entry["timestamp"]),
                                kind=str(entry["kind"]),
                                message=str(entry["message"]),
                            )
                        )
                    except (KeyError, TypeError, ValueError):
                        continue
            self._entries = parsed
        return list(self._entries)

    def record(self, kind: str, message: str) -> None:
        self.entries()
        assert self._entries is not None
        self._entries.append(LogEntry(timestamp=time.time(), kind=kind, message=message))
        if len(self._entries) > MAX_LOG_ENTRIES:
            self._entries = self._entries[-MAX_LOG_ENTRIES:]
        _write_json(
            self.path,
            [asdict(entry) for entry in self._entries],
        )

    def clear(self) -> None:
        self._entries = []
        _write_json(self.path, [])
