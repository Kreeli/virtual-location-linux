#!/bin/sh
# Virtual Location for Linux — uninstaller.
#
# Restores the machine before removing files: any /etc/geolocation or GeoClue
# drop-in that existed before installation is put back, anything this project
# created is deleted, and GeoClue is restarted so applications stop receiving a
# mocked position. Removing the package must never leave a stale mock behind.
#
# Usage: sudo ./uninstall.sh [--purge-user-data]

set -eu

PREFIX="${PREFIX:-/usr}"
LIBEXEC="${LIBEXEC:-/usr/libexec/vlocation}"
DATADIR="${DATADIR:-/usr/share}"

die() { printf 'uninstall: %s\n' "$*" >&2; exit 1; }
note() { printf '  %s\n' "$*"; }

PURGE_USER_DATA=0
while [ $# -gt 0 ]; do
  case "$1" in
    --purge-user-data) PURGE_USER_DATA=1; shift ;;
    --help|-h) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

[ "$(id -u)" -eq 0 ] || die "run as root (sudo ./uninstall.sh)"

printf 'Virtual Location for Linux — removing\n'

# --------------------------------------------------------------------------
# Restore the system state first
# --------------------------------------------------------------------------

note "stopping helper"
systemctl disable --now vlocationd.service >/dev/null 2>&1 || true

MANIFEST="/var/lib/vlocation/manifest.json"
BACKUP_DIR="/var/lib/vlocation/backup"

if [ -f "$MANIFEST" ]; then
  note "restoring location files from the install manifest"
  python3 - "$MANIFEST" "$BACKUP_DIR" <<'PY'
import json, os, shutil, sys

manifest_path, backup_dir = sys.argv[1], sys.argv[2]
try:
    with open(manifest_path, encoding="utf-8") as handle:
        manifest = json.load(handle)
except (OSError, json.JSONDecodeError):
    manifest = {}

def restore(target, existed_key, backup_key):
    existed = bool(manifest.get(existed_key))
    if existed:
        backup = os.path.join(backup_dir, os.path.basename(target) + ".orig")
        if os.path.exists(backup):
            shutil.copy2(backup, target)
            print(f"  restored {target}")
            return
    try:
        os.unlink(target)
        print(f"  removed {target}")
    except FileNotFoundError:
        pass

restore("/etc/geolocation", "had_geolocation", "backup_geolocation")
restore("/etc/geoclue/conf.d/90-vlocation.conf", "had_dropin", "backup_dropin")
PY
else
  note "no manifest; removing files this project is known to create"
  rm -f /etc/geolocation /etc/geoclue/conf.d/90-vlocation.conf
fi

# Anything else this project created goes too, even without a manifest.
rm -f /etc/geoclue/conf.d/90-vlocation.conf

note "restarting geoclue so applications see the real source again"
systemctl daemon-reload
systemctl restart geoclue.service >/dev/null 2>&1 || systemctl start geoclue.service >/dev/null 2>&1 || true

# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------

note "removing installed files"
rm -rf "$LIBEXEC"
rm -f "$PREFIX/bin/vlocation-for-linux"
rm -f "$DATADIR/dbus-1/system.d/io.github.kreeli.VirtualLocation.Daemon.conf"
rm -f "$DATADIR/dbus-1/system-services/io.github.kreeli.VirtualLocation.Daemon.service"
rm -f "$DATADIR/polkit-1/actions/io.github.kreeli.VirtualLocation.policy"
rm -f /usr/lib/systemd/system/vlocationd.service
rm -f "$DATADIR/applications/io.github.kreeli.VirtualLocation.desktop"
rm -f "$DATADIR/metainfo/io.github.kreeli.VirtualLocation.metainfo.xml"
rm -f "$DATADIR/icons/hicolor/scalable/apps/io.github.kreeli.VirtualLocation.svg"
rm -f "$DATADIR/icons/hicolor/symbolic/apps/io.github.kreeli.VirtualLocation-symbolic.svg"
rm -rf "$DATADIR/vlocation"
rm -rf /var/lib/vlocation

# Autostart entries live per user.
for home in /home/* /root; do
  rm -f "$home/.config/autostart/vlocation-for-linux.desktop" 2>/dev/null || true
done

if [ "$PURGE_USER_DATA" -eq 1 ]; then
  note "purging per-user data"
  for home in /home/*; do
    rm -rf "$home/.config/vlocation-for-linux" 2>/dev/null || true
  done
  rm -rf /root/.config/vlocation-for-linux 2>/dev/null || true
else
  note "kept per-user settings and favourites (use --purge-user-data to remove)"
fi

dbus-send --system --type=method_call --dest=org.freedesktop.DBus \
  /org/freedesktop/DBus org.freedesktop.DBus.ReloadConfig >/dev/null 2>&1 || true
systemctl daemon-reload
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q "$DATADIR/applications" 2>/dev/null || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t -f "$DATADIR/icons/hicolor" 2>/dev/null || true
fi

printf '\nDone. Applications use the system location source again.\n'
