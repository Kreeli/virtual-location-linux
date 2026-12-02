# Architecture notes

## The injection point, and why it is the only one

A Windows virtual-location tool replaces or intercepts the GNSS driver, because
Windows applications ask the location platform, which asks the driver. Linux
desktops do not have that driver layer at all. The chain is:

```
application → GeoClue 2 (D-Bus, system bus) → source → {Wi-Fi, 3G, modem GPS,
                                                        NMEA, GeoIP, static file}
```

GeoClue is a single service that every consumer shares: `gnome-shell`'s clock
and weather, `libgeoclue` clients, Firefox and Chromium through their own
GeoClue integration, and Electron apps via Chromium. There is no per-application
hook to install, and no driver to sign. That leaves the source layer, and
GeoClue already exposes a file-backed source for exactly this purpose.

### `static-source`

`gclue-static-source.c` reads `/etc/geolocation`, one value per line:

```
latitude
longitude
altitude        (metres)
accuracy        (metres)
```

Blank lines and `#` comments are skipped. A line that does not parse as a single
float causes `close_file_clear_location()` — the source clears its location
rather than keeping the previous value. That behaviour drives two design rules:

1. the daemon validates before writing, and
2. the daemon writes atomically, so a truncated file is never observable.

The source also has a `scramble-location` property. `gclue_static_source_get_singleton()`
sets it to `!is_exact`, meaning the coordinates are fuzzed unless the client asks
for `GCLUE_ACCURACY_LEVEL_EXACT` (8). Verification therefore requests EXACT; a
CITY-level client would legitimately see a nearby but different point and the
comparison would be meaningless.

### The drop-in

`gclue-config.c` loads `/etc/geoclue/geoclue.conf`, then every `*.conf` in
`/etc/geoclue/conf.d/` in alphabetical order. Later files overwrite earlier
ones. `90-vlocation.conf` is therefore enough to:

* set `[static-source] enable=true`
* set `enable=false` on `wifi`, `3g`, `cdma`, `modem-gps`, `network-nmea`, `compass`

Disabling the live sources matters more than enabling the static one. With Wi-Fi
left on, `gclue-locator.c` will happily deliver a real fix when the static file
is absent or momentarily unreadable, and the user sees their actual location
while the UI claims a mock is active.

`gclue-locator.c` also implements a *priority source lock*: the NMEA source marks
itself `priority-source`, and while that lock is held, other sources are ignored.
Disabling `network-nmea` is what keeps the lock from being taken.

## Process split

| Process | User | Touches | Authorisation |
|---|---|---|---|
| `vlocation-for-linux` | the logged-in user | `~/.config/vlocation-for-linux`, network | none needed |
| `vlocationd` | root, via systemd | `/etc/geolocation`, `/etc/geoclue/conf.d/`, `systemctl` | polkit per call |

The GUI cannot write `/etc` even if it wanted to, and the daemon has no UI. The
only channel is three D-Bus methods, each with its own polkit action.

`vlocationd` returns JSON strings rather than structured D-Bus types. That keeps
the signature `s` and lets the daemon add status fields without breaking an older
GUI — a real consideration here, because the GUI and the daemon are upgraded by
the same package but a stale running daemon is possible after an in-place
upgrade.

## Why verification is a separate step

Writing the file and restarting the service proves the *configuration* changed.
It does not prove applications see the new position: the GNOME location switch
could be off, a stale GeoClue process could be serving cached state, or a source
this project did not disable could be winning. So verification opens a fresh
GeoClue client, waits for `LocationUpdated`, and compares coordinates. The
comparison tolerance is `max(50 m, reading accuracy + target accuracy)` — wide
enough to absorb GeoClue snapping the point, narrow enough that a real Wi-Fi or
IP fix (usually kilometres away) fails loudly.

When the GNOME switch is off, `Start()` fails with
`org.freedesktop.DBus.Error.AccessDenied: Geolocation disabled for UID <uid>`.
That is detected specifically and surfaced as "turn on Settings → Privacy →
Location", because the user cannot fix it from inside this application.

## Tray implementation

`libayatana-appindicator` links GTK **3**. Loading it in a GTK 4 process fails
with a namespace/version conflict, which is what the first implementation hit.
The tray therefore speaks StatusNotifierItem directly over the session bus:

* `org.kde.StatusNotifierItem` at `/StatusNotifierItem`
* `com.canonical.dbusmenu` at `/MenuBar`
* `RegisterStatusNotifierItem` against `org.kde.StatusNotifierWatcher`

Ubuntu's default GNOME session hosts the watcher through
`ubuntu-appindicators`. Where nothing hosts it, `Tray.available` stays `False`
and closing the window quits normally instead of hiding into nowhere.

## Close-to-tray

`close-request` returns `True` (veto) while a tray host exists, so the window
hides and the daemon — and therefore the mock — keeps running. Quit is reachable
from the tray menu, `Ctrl+Q`, or the application action. If the tray is
unavailable the veto is skipped, because hiding a window with no way to bring it
back is a bug, not a feature.

## Test strategy

`VLOCATION_ROOT` prefixes every system path (`/etc/geolocation`,
`/var/lib/vlocation`, …) and makes the daemon skip `systemctl` and polkit. The
test suite points it at a temporary directory and exercises the real write,
backup and restore paths, including the four-line format and the
no-partial-file property. Without that variable — i.e. on any real installation —
the code paths are the ordinary ones.

The GUI is not unit-tested; it is exercised by launching it against the real
session and walking all six pages, which is what caught the
`PreferencesGroup`-accepts-only-rows and the double-`ToolbarView` mistakes.
