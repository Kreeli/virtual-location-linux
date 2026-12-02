# Virtual Location for Linux

[English](README.md) | [简体中文](README.zh-CN.md)

**A location control console for Linux, covering the same ground as [Sarab Desktop](https://github.com/Kreeli/sarab-desktop) does on Windows.** The mechanism has to be different: there is no GNSS driver to replace on Linux, so this project injects at **GeoClue's static location source**, disables the live Wi-Fi, modem and GeoIP sources with a `conf.d` drop-in, and restarts the service.

No kernel module, no Secure Boot changes, and it works under **Wayland**.

## Why this approach

On Windows, Sarab replaces the location driver. Linux desktops have no such layer: GNOME, Firefox, Chromium and Electron applications all get position through the **GeoClue 2** D-Bus service. That makes GeoClue's data-source layer the one genuinely universal injection point, and GeoClue already ships the switch this project needs:

* `static-source` reads four lines from `/etc/geolocation` (latitude, longitude, altitude, accuracy) and reports it as a real fix
* `/etc/geoclue/conf.d/90-vlocation.conf` enables the static source and disables `wifi`, `3g`, `cdma`, `modem-gps`, `network-nmea` and `compass`
* restarting `geoclue.service` makes the change take effect

Those same two files are the restore point: `uninstall.sh` puts back whatever existed before installation.

## Features

* **Overview** — current state, target coordinates and the system's actual reading side by side; apply and verify are separate buttons
* **Location** — latitude/longitude/altitude/accuracy, DMS, decimal pairs, Google Maps link parsing, address search (OpenStreetMap without a key, or Google with your own), click-to-pick map
* **Favourites** — save, load, apply, remove with undo, import/export (up to 200 places)
* **Operation log** — local record of every change and verification, clearable
* **Settings** — instant switching between 简体中文 / 繁體中文 / 日本語 / English, light/dark/system theme, four accent colours, 90–125 % interface scale
* **Setup & repair** — item-by-item checks for the GeoClue service, helper daemon, location file, drop-in and the desktop location switch, plus a one-click backend rewrite
* **Tray resident** — closing the window hides it to the tray (StatusNotifierItem); only the tray's right-click Quit ends it. Optional start-at-login.

## Verification reads the system, it does not trust a flag

This is the most important difference from tools that call a config write a success. `Verify`:

1. opens a GeoClue client over D-Bus with `RequestedAccuracyLevel = EXACT`
2. waits for `LocationUpdated` and reads back `Latitude` / `Longitude` / `Accuracy`
3. compares against the target with haversine, passing only when the distance is within `max(50 m, reading accuracy + target accuracy)`

If the configuration was written but a live source still wins, this step says "the system reports a point N m away" instead of showing a green tick.

## Install

Needs a distribution with GeoClue 2 and GTK 4 — Ubuntu 22.04+, Debian 12+, Fedora 39+ and similar.

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gdkpixbuf-2.0 python3-dbus
sudo ./install.sh
vlocation-for-linux
```

The installer places the GUI, the privileged helper, the D-Bus policy, the polkit actions and the systemd unit, then enables `vlocationd`. **Installing changes no location data**; nothing is written until you press Apply in the UI.

Uninstall:

```bash
sudo ./uninstall.sh                # keeps per-user settings and favourites
sudo ./uninstall.sh --purge-user-data
```

## Architecture

```
┌─────────────────────────┐       D-Bus (system bus)        ┌──────────────────────┐
│ vlocation-for-linux     │ ──────────────────────────────► │ vlocationd (root)    │
│   GTK4 + libadwaita     │   Apply / Clear / Repair        │   polkit check       │
│   unprivileged, as user │ ◄────────────────────────────── │   atomic writes      │
└─────────────────────────┘        JSON status            └──────────┬───────────┘
           │                                                          │
           │ readback through a normal GeoClue client                  │ systemctl restart geoclue
           ▼                                                          ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ GeoClue 2  ── static-source (/etc/geolocation) + conf.d drop-in              │
└──────────────────────────────────────────────────────────────────────────────┘
```

* The GUI never touches `/etc`. Every privileged operation goes through the helper and a polkit prompt.
* The helper writes atomically (temp file + `os.replace`). A partially written file must never be observable, because GeoClue **clears** the location when it meets a malformed line.
* Original files are backed up before the first write, with a manifest at `/var/lib/vlocation/manifest.json`.

## Known limits

* **Public IP is out of scope.** Applications that geolocate by IP, or services that use their own account/network data, still see your real position. A successful system readback does not mean every application is covered.
* **The GNOME location master switch must be on.** While it is off, GeoClue's agent reports `max_accuracy = 0` and refuses every client (`Geolocation disabled for UID 1000`). The setup page says so and offers a shortcut.
* Needs GeoClue **2.7+**, which is where `conf.d` overrides and the current `static-source` behaviour landed. Older releases need the main config edited instead; the setup page reports this.
* Wayland needs no special handling because this approach never touches input or the window system.

## Development

```bash
python3 tests/test_all.py          # 38 offline tests, no root, no display
python3 -m vlocation.app --self-test
python3 -m vlocation.daemon.vlocationd --selftest
```

Exercise the privileged path against a staged root (never touches the real `/etc`):

```bash
VLOCATION_ROOT=/tmp/vlroot python3 -m vlocation.daemon.vlocationd --print-status
```

`VLOCATION_ROOT` prefixes every system path and skips `systemctl` and polkit. It is a test fixture and is absent on a normal installation.

Verified on: Ubuntu 26.04 / GNOME / Wayland / GTK 4.22 / libadwaita 1.9.1 / GeoClue 2.7.2.

## Licence

MIT, © 2026 Kreeli. The design follows [Sarab Desktop](https://github.com/Kreeli/sarab-desktop) (MIT); the location-core concept comes from [TheMRVX/Sarab](https://github.com/TheMRVX/sarab). This repository contains **no** code from the upstream Windows driver or Rust CLI — the Linux injection mechanism is independent, so there was nothing to reuse.
