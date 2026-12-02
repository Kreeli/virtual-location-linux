#!/bin/sh
# Virtual Location for Linux — system installer.
#
# Installs the GUI, the privileged helper, and the three files the helper needs
# to be reachable: a D-Bus policy, a D-Bus activation entry, and a polkit action
# set. It does NOT touch the virtual location itself; nothing is mocked until
# the user applies a point in the GUI.
#
# Usage:  sudo ./install.sh [--prefix /usr/local]
# Uninstall: sudo ./uninstall.sh

set -eu

# DESTDIR stages the whole tree under a directory, for packaging and for
# testing the layout without touching the live system. Leave it empty for a
# normal install.
DESTDIR="${DESTDIR:-}"
PREFIX="${PREFIX:-/usr}"
LIBEXEC="${LIBEXEC:-/usr/libexec/vlocation}"
DATADIR="${DATADIR:-/usr/share}"

# Every absolute target goes through this.
t() { printf '%s%s' "$DESTDIR" "$1"; }

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SRC_DIR="$SCRIPT_DIR/src"

die() { printf 'install: %s\n' "$*" >&2; exit 1; }
note() { printf '  %s\n' "$*"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="${2:?--prefix needs a value}"; shift 2 ;;
    --help|-h)
      sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

[ "$(id -u)" -eq 0 ] || die "run as root (sudo ./install.sh)"

if [ ! -d "$SRC_DIR/vlocation" ]; then
  die "src/vlocation not found next to this script — run it from the repository"
fi

printf 'Virtual Location for Linux — installing\n'
note "prefix: $PREFIX"

# --------------------------------------------------------------------------
# Runtime dependency check
# --------------------------------------------------------------------------

missing=""
command -v python3 >/dev/null || missing="$missing python3"
python3 -c 'import gi' 2>/dev/null || missing="$missing python3-gi"
python3 - "$missing" <<'PY' || exit 1
import sys
missing = []
try:
    import gi
    gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
    from gi.repository import Gtk, Adw
except Exception:
    missing.append("gir1.2-gtk-4.0 / gir1.2-adw-1")
try:
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
except Exception:
    missing.append("gir1.2-gdkpixbuf-2.0")
try:
    import dbus
    import dbus.mainloop.glib
except Exception:
    missing.append("python3-dbus")
if missing:
    print("install: missing runtime dependencies: " + ", ".join(sorted(set(missing))), file=sys.stderr)
    print("install: on Debian/Ubuntu: sudo apt install python3-gi gir1.2-gtk-4.0 "
          "gir1.2-adw-1 gir1.2-gdkpixbuf-2.0 python3-dbus", file=sys.stderr)
    raise SystemExit(1)
PY
note "runtime dependencies: ok"

if systemctl is-active --quiet geoclue 2>/dev/null; then
  note "geoclue: active"
elif [ -f /usr/lib/systemd/system/geoclue.service ]; then
  note "geoclue: installed but not running (fine — it starts on demand)"
else
  printf '  warning: geoclue-2.0 does not look installed; the app will not have a backend\n'
fi

# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------

install -d -m 0755 "$(t "$LIBEXEC")"
install -d -m 0755 "$(t "$PREFIX/bin")"
install -d -m 0755 "$(t "$DATADIR/vlocation")"

printf '  copying Python sources\n'
rm -rf "$(t "$DATADIR/vlocation/vlocation")"
cp -R "$SRC_DIR/vlocation" "$(t "$DATADIR/vlocation/vlocation")"
find "$(t "$DATADIR/vlocation/vlocation")" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
find "$(t "$DATADIR/vlocation/vlocation")" -name '*.pyc' -delete 2>/dev/null || true

# cp -R preserves the source mode, and the repository checkout can legitimately
# hold 0600 files. Installed modules are read by the unprivileged GUI, so the
# mode must be set explicitly rather than inherited.
find "$(t "$DATADIR/vlocation/vlocation")" -type d -exec chmod 0755 {} +
find "$(t "$DATADIR/vlocation/vlocation")" -type f -name '*.py' -exec chmod 0644 {} +

printf '  installing helper and launcher\n'
install -m 0755 "$SRC_DIR/vlocation/daemon/vlocationd.py" "$(t "$LIBEXEC/vlocationd")"
sed -i "s|^sys.path.insert.*|sys.path.insert(0, \"$DATADIR/vlocation\")|" "$(t "$LIBEXEC/vlocationd")"

cat > "$(t "$PREFIX/bin/vlocation-for-linux")" <<LAUNCHER
#!/usr/bin/python3
# Virtual Location for Linux launcher (installed by install.sh)
import sys
sys.path.insert(0, "$DATADIR/vlocation")
from vlocation.app import main
sys.exit(main())
LAUNCHER
chmod 0755 "$(t "$PREFIX/bin/vlocation-for-linux")"

printf '  installing D-Bus and polkit policy\n'
install -d -m 0755 "$(t "$DATADIR/dbus-1/system.d")"
install -m 0644 "$SCRIPT_DIR/data/dbus-1/system.d/io.github.kreeli.VirtualLocation.Daemon.conf" \
  "$(t "$DATADIR/dbus-1/system.d")/"
install -d -m 0755 "$(t "$DATADIR/dbus-1/system-services")"
install -m 0644 "$SCRIPT_DIR/data/dbus-1/system-services/io.github.kreeli.VirtualLocation.Daemon.service" \
  "$(t "$DATADIR/dbus-1/system-services")/"
install -d -m 0755 "$(t "$DATADIR/polkit-1/actions")"
install -m 0644 "$SCRIPT_DIR/data/polkit-1/actions/io.github.kreeli.VirtualLocation.policy" \
  "$(t "$DATADIR/polkit-1/actions")/"

printf '  installing systemd unit\n'
install -d -m 0755 "$(t /usr/lib/systemd/system)"
install -m 0644 "$SCRIPT_DIR/data/systemd/system/vlocationd.service" \
  "$(t /usr/lib/systemd/system/vlocationd.service)"

printf '  installing desktop entry, metainfo and icons\n'
install -d -m 0755 "$(t "$DATADIR/applications")"
install -m 0644 "$SCRIPT_DIR/data/applications/io.github.kreeli.VirtualLocation.desktop" \
  "$(t "$DATADIR/applications")/"
install -d -m 0755 "$(t "$DATADIR/metainfo")"
install -m 0644 "$SCRIPT_DIR/data/metainfo/io.github.kreeli.VirtualLocation.metainfo.xml" \
  "$(t "$DATADIR/metainfo")/"
for size in scalable symbolic; do
  install -d -m 0755 "$(t "$DATADIR/icons/hicolor/$size/apps")"
done
install -m 0644 "$SCRIPT_DIR/data/icons/hicolor/scalable/apps/io.github.kreeli.VirtualLocation.svg" \
  "$(t "$DATADIR/icons/hicolor/scalable/apps")/"
install -m 0644 "$SCRIPT_DIR/data/icons/hicolor/symbolic/apps/io.github.kreeli.VirtualLocation-symbolic.svg" \
  "$(t "$DATADIR/icons/hicolor/symbolic/apps")/"

# --------------------------------------------------------------------------
# Activate
# --------------------------------------------------------------------------

if [ -n "$DESTDIR" ]; then
  printf '  staged install (DESTDIR set) — skipping service activation\n'
  printf '\nStaged into %s. Files are in place; activate them on the target system.\n' "$DESTDIR"
  exit 0
fi

printf '  reloading D-Bus and systemd\n'
if command -v dbus-send >/dev/null 2>&1; then
  dbus-send --system --type=method_call --dest=org.freedesktop.DBus \
    /org/freedesktop/DBus org.freedesktop.DBus.ReloadConfig >/dev/null 2>&1 || true
fi
systemctl daemon-reload

printf '  enabling helper\n'
systemctl enable --now vlocationd.service >/dev/null 2>&1 || {
  printf '  warning: could not start vlocationd; check: systemctl status vlocationd\n'
}

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q "$DATADIR/applications" 2>/dev/null || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t -f "$DATADIR/icons/hicolor" 2>/dev/null || true
fi

printf '\nDone. Launch "Virtual Location" from the app grid, or run:\n'
printf '  %s/bin/vlocation-for-linux\n\n' "$PREFIX"
printf 'Nothing is mocked until you apply a point. The helper only writes\n'
printf '/etc/geolocation and /etc/geoclue/conf.d/90-vlocation.conf when asked.\n'
