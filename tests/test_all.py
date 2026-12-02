"""Offline test suite. No display, no network, no root.

Run with:  python3 -m pytest tests/ -q
       or:  python3 tests/test_all.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from vlocation.coords import (  # noqa: E402
    Coordinates,
    haversine_metres,
    parse_any,
    parse_dms,
    parse_maps_url,
    to_dms,
)
from vlocation.i18n import CATALOGUES, EN, Translator, detect_system_language  # noqa: E402
from vlocation.backend.store import (  # noqa: E402
    Favourite,
    FavouriteStore,
    LogStore,
    Preferences,
    PreferencesStore,
)


class CoordinateTests(unittest.TestCase):
    def test_decimal_pair(self) -> None:
        point = parse_any("51.5074,-0.1278")
        self.assertIsNotNone(point)
        assert point is not None
        self.assertAlmostEqual(point.latitude, 51.5074, places=6)
        self.assertAlmostEqual(point.longitude, -0.1278, places=6)

    def test_space_separated(self) -> None:
        point = parse_any("35.6762 139.6503")
        self.assertIsNotNone(point)
        assert point is not None
        self.assertAlmostEqual(point.latitude, 35.6762, places=4)

    def test_dms(self) -> None:
        point = parse_dms('51°30\'26.6"N 0°07\'39.9"W')
        self.assertIsNotNone(point)
        assert point is not None
        self.assertAlmostEqual(point.latitude, 51.50739, places=4)
        self.assertAlmostEqual(point.longitude, -0.12775, places=4)

    def test_maps_url_prefers_marker_over_viewport(self) -> None:
        url = (
            "https://www.google.com/maps/place/X/@1.0,2.0,15z/"
            "data=!3m1!4b1!4m6!3m5!1s0x0:0x0!8m2!3d35.6895!4d139.6917"
        )
        point = parse_maps_url(url)
        self.assertIsNotNone(point)
        assert point is not None
        self.assertAlmostEqual(point.latitude, 35.6895, places=4)
        self.assertAlmostEqual(point.longitude, 139.6917, places=4)

    def test_maps_url_at_form(self) -> None:
        point = parse_maps_url("https://www.google.com/maps/@35.6812,139.7671,17z")
        self.assertIsNotNone(point)
        assert point is not None
        self.assertAlmostEqual(point.latitude, 35.6812, places=4)

    def test_maps_url_query_form(self) -> None:
        point = parse_maps_url("https://maps.google.com/?q=48.8584,2.2945")
        self.assertIsNotNone(point)
        assert point is not None
        self.assertAlmostEqual(point.latitude, 48.8584, places=4)

    def test_rejects_garbage(self) -> None:
        for text in ("", "   ", "not a location", "999,999", "12", "abc,def"):
            self.assertIsNone(parse_any(text), msg=f"accepted {text!r}")

    def test_range_validation(self) -> None:
        with self.assertRaises(ValueError):
            Coordinates(91.0, 0.0)
        with self.assertRaises(ValueError):
            Coordinates(0.0, 181.0)
        with self.assertRaises(ValueError):
            Coordinates(float("nan"), 0.0)
        with self.assertRaises(ValueError):
            Coordinates(float("inf"), 0.0)

    def test_dms_formatting_roundtrip(self) -> None:
        rendered = to_dms(35.6762, True)
        self.assertIn("N", rendered)
        self.assertIn("35°", rendered)
        self.assertIn("S", to_dms(-33.8688, True))
        self.assertIn("W", to_dms(-0.1278, False))

    def test_haversine(self) -> None:
        tokyo = Coordinates(35.6812, 139.7671)
        osaka = Coordinates(34.6937, 135.5023)
        distance = haversine_metres(tokyo, osaka)
        # Real great-circle distance is ~402 km.
        self.assertGreater(distance, 395_000)
        self.assertLess(distance, 410_000)
        self.assertAlmostEqual(haversine_metres(tokyo, tokyo), 0.0, places=6)


class LocalizationTests(unittest.TestCase):
    def test_all_catalogues_complete(self) -> None:
        for language, catalogue in CATALOGUES.items():
            missing = sorted(set(EN) - set(catalogue))
            self.assertEqual(missing, [], msg=f"{language} is missing {missing[:5]}")
            extra = sorted(set(catalogue) - set(EN))
            self.assertEqual(extra, [], msg=f"{language} has stray keys {extra[:5]}")

    def test_placeholders_present_in_every_language(self) -> None:
        import re

        pattern = re.compile(r"\{(\w+)\}")
        for key, english in EN.items():
            expected = set(pattern.findall(english))
            if not expected:
                continue
            for language, catalogue in CATALOGUES.items():
                found = set(pattern.findall(catalogue.get(key, "")))
                self.assertEqual(
                    found, expected,
                    msg=f"{language}/{key}: placeholders {found} != {expected}",
                )

    def test_translator_falls_back(self) -> None:
        translator = Translator("zh-CN")
        self.assertEqual(translator("nonexistent.key"), "nonexistent.key")
        self.assertNotEqual(translator("overview.apply"), "overview.apply")

    def test_formatting(self) -> None:
        translator = Translator("en-US")
        self.assertIn("403", translator("overview.mismatch", distance="403"))

    def test_detect_language_handles_hant(self) -> None:
        original = dict(os.environ)
        try:
            os.environ["LC_ALL"] = "zh_TW.UTF-8"
            self.assertEqual(detect_system_language(), "zh-TW")
            os.environ["LC_ALL"] = "zh_CN.UTF-8"
            self.assertEqual(detect_system_language(), "zh-CN")
            os.environ["LC_ALL"] = "ja_JP.UTF-8"
            self.assertEqual(detect_system_language(), "ja-JP")
            os.environ["LC_ALL"] = "de_DE.UTF-8"
            self.assertEqual(detect_system_language(), "en-US")
        finally:
            os.environ.clear()
            os.environ.update(original)


class PreferencesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp())

    def test_defaults_are_valid(self) -> None:
        prefs = Preferences()
        prefs.clamp()
        self.assertEqual(prefs.language, "auto")
        self.assertTrue(90 <= prefs.font_scale <= 125)
        self.assertEqual(prefs.search_provider, "nominatim")

    def test_out_of_range_values_are_clamped(self) -> None:
        prefs = Preferences(
            font_scale=999,
            language="klingon",
            theme="neon",
            accent="chartreuse",
            last_latitude=999.0,
            drift_radius=500.0,
            sidebar_width=9999,
        ).clamp()
        self.assertEqual(prefs.font_scale, 125)
        self.assertEqual(prefs.language, "auto")
        self.assertEqual(prefs.theme, "system")
        self.assertEqual(prefs.accent, "mint")
        self.assertLessEqual(abs(prefs.last_latitude), 90)
        self.assertEqual(prefs.drift_radius, 50.0)
        self.assertEqual(prefs.sidebar_width, 360)

    def test_roundtrip_is_private(self) -> None:
        store = PreferencesStore(self.directory)
        prefs = Preferences(accent="ocean", font_scale=110)
        store.save(prefs)
        loaded = PreferencesStore(self.directory).load()
        self.assertEqual(loaded.accent, "ocean")
        self.assertEqual(loaded.font_scale, 110)
        mode = os.stat(self.directory / "settings.json").st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_corrupt_file_does_not_raise(self) -> None:
        (self.directory / "settings.json").write_text("{not json", encoding="utf-8")
        prefs = PreferencesStore(self.directory).load()
        self.assertIsInstance(prefs, Preferences)


class FavouriteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = FavouriteStore(Path(tempfile.mkdtemp()))

    def test_add_and_list(self) -> None:
        ok, reason = self.store.add("Tokyo", 35.6812, 139.7671)
        self.assertTrue(ok, msg=reason)
        self.assertEqual(len(self.store.items()), 1)

    def test_duplicate_name_rejected(self) -> None:
        self.store.add("Tokyo", 35.6812, 139.7671)
        ok, reason = self.store.add("Tokyo", 1.0, 1.0)
        self.assertFalse(ok)
        self.assertEqual(reason, "duplicate")

    def test_invalid_input_rejected(self) -> None:
        self.assertEqual(self.store.add("", 1.0, 1.0)[1], "empty_name")
        self.assertEqual(self.store.add("x" * 200, 1.0, 1.0)[1], "name_too_long")
        self.assertEqual(self.store.add("x", 999.0, 1.0)[1], "invalid_coordinates")

    def test_cap_enforced(self) -> None:
        from vlocation.constants import MAX_FAVOURITES

        for index in range(MAX_FAVOURITES):
            ok, _ = self.store.add(f"place {index}", 1.0 + index / 1000, 1.0)
            self.assertTrue(ok)
        ok, reason = self.store.add("one too many", 1.0, 1.0)
        self.assertFalse(ok)
        self.assertEqual(reason, "too_many")
        self.assertEqual(len(self.store.items()), MAX_FAVOURITES)

    def test_remove_and_restore(self) -> None:
        self.store.add("A", 1.0, 1.0)
        self.store.add("B", 2.0, 2.0)
        removed = self.store.remove(0)
        assert removed is not None
        self.assertEqual(removed.name, "A")
        self.assertEqual([item.name for item in self.store.items()], ["B"])
        self.assertTrue(self.store.restore(removed))
        self.assertEqual(len(self.store.items()), 2)

    def test_export_never_leaks_key(self) -> None:
        self.store.add("A", 1.0, 1.0)
        payload = json.dumps(self.store.export_payload())
        self.assertNotIn("api_key", payload)
        self.assertNotIn("google", payload.lower())

    def test_import_skips_junk(self) -> None:
        payload = {
            "favourites": [
                {"name": "Good", "latitude": 10.0, "longitude": 20.0},
                {"name": "Bad", "latitude": 999.0, "longitude": 0.0},
                {"nope": True},
                "not a dict",
            ]
        }
        added, _ = self.store.import_payload(payload)
        self.assertEqual(added, 1)
        self.assertEqual(self.store.items()[0].name, "Good")

    def test_import_bad_file(self) -> None:
        added, reason = self.store.import_payload("garbage")
        self.assertEqual(added, 0)
        self.assertEqual(reason, "not_a_favourite_file")


class LogTests(unittest.TestCase):
    def test_record_and_persist(self) -> None:
        directory = Path(tempfile.mkdtemp())
        store = LogStore(directory)
        store.record("apply", "35.0, 139.0")
        store.record("verify", "matched")

        reloaded = LogStore(directory)
        self.assertEqual(len(reloaded.entries()), 2)
        self.assertEqual(reloaded.entries()[0].kind, "apply")

    def test_cap_enforced(self) -> None:
        from vlocation.constants import MAX_LOG_ENTRIES

        store = LogStore(Path(tempfile.mkdtemp()))
        for index in range(MAX_LOG_ENTRIES + 25):
            store.record("info", f"entry {index}")
        self.assertEqual(len(store.entries()), MAX_LOG_ENTRIES)
        # The oldest entries are the ones dropped.
        self.assertEqual(store.entries()[-1].message, f"entry {MAX_LOG_ENTRIES + 24}")

    def test_clear(self) -> None:
        store = LogStore(Path(tempfile.mkdtemp()))
        store.record("info", "x")
        store.clear()
        self.assertEqual(store.entries(), [])


class DesktopSessionTests(unittest.TestCase):
    """The location switch belongs to the user's dconf, not to root."""

    def test_returns_none_without_gsettings(self) -> None:
        import vlocation.backend.desktop as desktop

        original = desktop.shutil.which
        desktop.shutil.which = lambda _name: None
        try:
            self.assertIsNone(desktop.gnome_location_enabled())
        finally:
            desktop.shutil.which = original

    def test_parses_true_and_false(self) -> None:
        import subprocess as subprocess_module

        import vlocation.backend.desktop as desktop

        class FakeCompleted:
            def __init__(self, stdout: str, returncode: int = 0) -> None:
                self.stdout = stdout
                self.stderr = ""
                self.returncode = returncode

        original_which = desktop.shutil.which
        original_run = desktop.subprocess.run
        desktop.shutil.which = lambda _name: "/usr/bin/gsettings"
        try:
            for output, expected in (
                ("true\n", True),
                ("false\n", False),
                ("garbage\n", None),
            ):
                desktop.subprocess.run = lambda *a, _o=output, **k: FakeCompleted(_o)
                self.assertEqual(desktop.gnome_location_enabled(), expected, msg=output)

            desktop.subprocess.run = lambda *a, **k: FakeCompleted("", returncode=1)
            self.assertIsNone(desktop.gnome_location_enabled())
        finally:
            desktop.shutil.which = original_which
            desktop.subprocess.run = original_run

    def test_timeout_is_not_fatal(self) -> None:
        import subprocess as subprocess_module

        import vlocation.backend.desktop as desktop

        original_which = desktop.shutil.which
        original_run = desktop.subprocess.run
        desktop.shutil.which = lambda _name: "/usr/bin/gsettings"

        def boom(*_a, **_k):
            raise subprocess_module.TimeoutExpired(cmd="gsettings", timeout=6)

        desktop.subprocess.run = boom
        try:
            self.assertIsNone(desktop.gnome_location_enabled())
        finally:
            desktop.shutil.which = original_which
            desktop.subprocess.run = original_run


class DaemonLogicTests(unittest.TestCase):
    """Exercise the privileged backend against a staged filesystem root."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        (self.root / "etc/geoclue/conf.d").mkdir(parents=True)
        self.root_file = self.root / "etc/geolocation"
        self.dropin = self.root / "etc/geoclue/conf.d/90-vlocation.conf"

    def _backend(self):
        os.environ["VLOCATION_ROOT"] = str(self.root)
        for module in [m for m in list(sys.modules) if m.startswith("vlocation")]:
            del sys.modules[module]
        from vlocation.daemon import vlocationd

        return vlocationd

    def tearDown(self) -> None:
        os.environ.pop("VLOCATION_ROOT", None)
        for module in [m for m in list(sys.modules) if m.startswith("vlocation")]:
            del sys.modules[module]

    def test_apply_writes_four_line_format(self) -> None:
        vlocationd = self._backend()
        backend = vlocationd.Backend()
        backend.apply(35.681236, 139.767125, 40.0, 15.0)

        lines = self.root_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 4)
        self.assertAlmostEqual(float(lines[0]), 35.681236, places=6)
        self.assertAlmostEqual(float(lines[1]), 139.767125, places=6)
        self.assertAlmostEqual(float(lines[2]), 40.0)
        self.assertAlmostEqual(float(lines[3]), 15.0)

        dropin_text = self.dropin.read_text(encoding="utf-8")
        self.assertIn("[static-source]", dropin_text)
        self.assertIn("[wifi]", dropin_text)
        self.assertIn("enable=false", dropin_text)

    def test_clear_restores_original_content(self) -> None:
        self.root_file.write_text("1.0\n2.0\n3.0\n4.0\n", encoding="utf-8")
        vlocationd = self._backend()
        backend = vlocationd.Backend()

        backend.apply(35.0, 139.0, 0.0, 10.0)
        self.assertNotEqual(self.root_file.read_text(encoding="utf-8"),
                            "1.0\n2.0\n3.0\n4.0\n")

        backend.clear()
        self.assertEqual(self.root_file.read_text(encoding="utf-8"),
                         "1.0\n2.0\n3.0\n4.0\n")
        self.assertFalse(self.dropin.exists())

    def test_clear_removes_files_that_did_not_exist(self) -> None:
        vlocationd = self._backend()
        backend = vlocationd.Backend()
        backend.apply(35.0, 139.0, 0.0, 10.0)
        backend.clear()
        self.assertFalse(self.root_file.exists())

    def test_invalid_values_rejected(self) -> None:
        vlocationd = self._backend()
        backend = vlocationd.Backend()
        for values in (
            (91.0, 0.0, 0.0, 10.0),
            (0.0, 181.0, 0.0, 10.0),
            (0.0, 0.0, 99999.0, 10.0),
            (0.0, 0.0, 0.0, 0.0),
            (0.0, 0.0, 0.0, 200000.0),
        ):
            with self.assertRaises(vlocationd.InvalidLocation, msg=str(values)):
                backend.apply(*values)

    def test_apply_is_atomic(self) -> None:
        """No partially written file is ever visible."""

        vlocationd = self._backend()
        backend = vlocationd.Backend()
        backend.apply(10.0, 20.0, 0.0, 5.0)
        content = self.root_file.read_text(encoding="utf-8")
        self.assertEqual(len(content.splitlines()), 4)
        # No temporary file is left behind.
        leftovers = [p.name for p in self.root_file.parent.iterdir()
                     if p.name.startswith(".vlocation-")]
        self.assertEqual(leftovers, [])

    def test_manifest_records_state(self) -> None:
        vlocationd = self._backend()
        backend = vlocationd.Backend()
        backend.apply(10.0, 20.0, 0.0, 5.0)
        manifest = json.loads(
            (self.root / "var/lib/vlocation/manifest.json").read_text(encoding="utf-8")
        )
        self.assertTrue(manifest["applied"])
        self.assertAlmostEqual(manifest["latitude"], 10.0)

    def test_selftest_passes(self) -> None:
        vlocationd = self._backend()
        self.assertEqual(vlocationd._selftest(), 0)


class PolkitSignatureTests(unittest.TestCase):
    """The polkit call must build its arguments with explicit signatures.

    Regression: an empty ``{}`` for details infers no signature and dbus-python
    raises before the call is sent, and a plain dict of ints for the subject
    infers a{su} where polkit requires a{sv}. Either mistake makes every
    Apply/Clear/Repair fail with a ValueError the user sees as "Something went
    wrong", while the daemon itself looks healthy.
    """

    def test_all_arguments_carry_explicit_signatures(self) -> None:
        import inspect

        from vlocation.daemon import vlocationd

        source = inspect.getsource(vlocationd.check_authorization)
        self.assertIn('signature="ss"', source,
                      "details must be a{ss}, not an implicit empty dict")
        self.assertIn('signature="sv"', source,
                      "subject must be a{sv}, not an inferred a{su}")

    def test_variant_map_values_are_typed(self) -> None:
        import inspect

        from vlocation.daemon import vlocationd

        source = inspect.getsource(vlocationd.check_authorization)
        self.assertIn("dbus.UInt32(pid)", source)
        self.assertIn("dbus.UInt64(0)", source)


class TrayProtocolTests(unittest.TestCase):
    """The tray must speak the *standard* Properties interface.

    Regression: dbus-python does not synthesise org.freedesktop.DBus.Properties.
    Providing only a GetProperty method made the Ubuntu appindicator extension
    fail with "Unknown method: Get", destroy the indicator, and leave no icon —
    with the failure visible only in the GNOME Shell log.
    """

    TRAYPY = Path(__file__).resolve().parent.parent / "src/vlocation/ui/tray.py"

    def _classes(self):
        import ast
        tree = ast.parse(self.TRAYPY.read_text(encoding="utf-8"))
        return {
            node.name: {n.name for n in node.body if isinstance(n, ast.FunctionDef)}
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef)
        }

    def test_sni_item_implements_standard_properties(self) -> None:
        classes = self._classes()
        self.assertIn("StatusNotifierTray", classes)
        for required in ("Get", "GetAll", "Set"):
            self.assertIn(required, classes["StatusNotifierTray"],
                          msg=f"StatusNotifierTray missing {required}()")
        self.assertIn("_pixmap", classes["StatusNotifierTray"],
                      msg="icon pixels required; IconName alone is not enough")

    def test_menu_implements_standard_properties(self) -> None:
        classes = self._classes()
        self.assertIn("TrayMenu", classes)
        for required in ("Get", "GetAll"):
            self.assertIn(required, classes["TrayMenu"],
                          msg=f"TrayMenu missing {required}()")


class DropInTemplateTests(unittest.TestCase):
    def test_template_disables_every_live_source(self) -> None:
        os.environ["VLOCATION_ROOT"] = "/nonexistent-sandbox"
        try:
            for module in [m for m in list(sys.modules) if m.startswith("vlocation")]:
                del sys.modules[module]
            from vlocation.daemon import vlocationd

            rendered = vlocationd.DROPIN_TEMPLATE.format(
                version="test", geolocation="/etc/geolocation"
            )
            for section in ("static-source", "wifi", "3g", "cdma",
                            "modem-gps", "network-nmea", "compass"):
                self.assertIn(f"[{section}]", rendered, msg=f"missing {section}")
            # static must be enabled, all others disabled.
            blocks = {}
            current = None
            for line in rendered.splitlines():
                line = line.strip()
                if line.startswith("[") and line.endswith("]"):
                    current = line[1:-1]
                    blocks[current] = []
                elif current and "=" in line:
                    blocks[current].append(line)
            self.assertIn("enable=true", blocks["static-source"])
            for section in ("wifi", "3g", "cdma", "modem-gps",
                            "network-nmea", "compass"):
                self.assertIn("enable=false", blocks[section],
                              msg=f"{section} should be disabled")
        finally:
            os.environ.pop("VLOCATION_ROOT", None)
            for module in [m for m in list(sys.modules) if m.startswith("vlocation")]:
                del sys.modules[module]


if __name__ == "__main__":
    unittest.main(verbosity=2)
