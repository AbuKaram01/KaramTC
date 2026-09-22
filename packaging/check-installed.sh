#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Installs a Textrium package (.deb or .rpm) the way a user would, on a machine that has nothing of Textrium, and
# checks that what was installed works. It is the Linux counterpart of the checks that CI runs on the Windows
# installer. It must run as root, on a throw-away machine: it installs and removes packages.
#
#   packaging/check-installed.sh deb packaging/dist/textrium_<version>_amd64.deb
#   packaging/check-installed.sh rpm packaging/dist/textrium-<version>-1.x86_64.rpm
#
# CI runs it in a container of each distribution that the project claims to support (see
# .github/workflows/ci.yml). What it checks, in this order:
#   1. the package installs, with the dependencies that the distribution's own repositories provide;
#   2. the files are where the launcher, the menu entry and the icon expect them;
#   3. the install script made the private Python environment, and what the tabs need can be imported in it
#      (GTK and libadwaita from the distribution, the speech engine and the libraries of the Articles and Telegram
#      tabs from pip);
#   4. the menu entry is valid;
#   5. the program starts and stays up (under a virtual display), and all five tabs open, none of them showing the
#      page that says its packages are missing;
#   6. installing the package again over itself (what an upgrade does) leaves a working installation;
#   7. removing the package removes everything it installed.
# Only the first failure is reported: the exit code is 1 and the line that starts with "FAIL" says what went wrong.
#
# TEXTRIUM_CHECK_ALLOW_NO_SPEECH=1 lets the check pass on a distribution where the speech engine of the Audio/Video tab
# cannot be installed (a Python newer than what its libraries have been built for): that is said on a line that
# starts with "WARN", and the engine is not looked for afterwards. Everything else is still required, so the packages
# of the Articles and Telegram tabs, which the install script sets up apart from the speech engine, must be there.

set -euo pipefail

FORMAT="${1:-}"
PACKAGE="${2:-}"
APP_ID="io.github.AbuKaram01.Textrium"
ALLOW_NO_SPEECH="${TEXTRIUM_CHECK_ALLOW_NO_SPEECH:-0}"
SPEECH_MISSING=0
SCRATCH="$(mktemp -d)"
LOG="$SCRATCH/log.txt"
trap 'rm -rf "$SCRATCH"' EXIT

ok()   { printf 'OK  %s\n' "$1"; }
info() { printf '==> %s\n' "$1"; }
# Print what the last command said (if a file is given), then stop.
fail() {
    printf 'FAIL  %s\n' "$1" >&2
    [ -n "${2:-}" ] && [ -s "$2" ] && { echo "--- output ---" >&2; cat "$2" >&2; }
    exit 1
}

case "$FORMAT" in
    deb|rpm) ;;
    *) echo "Usage: $0 <deb|rpm> <package file>" >&2; exit 2 ;;
esac
[ -f "$PACKAGE" ] || { echo "There is no package at: $PACKAGE" >&2; exit 2; }
[ "$(id -u)" -eq 0 ] || { echo "Run this as root, on a machine you do not mind changing." >&2; exit 2; }
PACKAGE="$(realpath "$PACKAGE")"

# A name for the report, and the name the package manager knows the package by.
PRETTY="$(. /etc/os-release && printf '%s' "${PRETTY_NAME:-unknown}")"
PACKAGE_NAME="$(basename "$PACKAGE" | sed -E 's/^(textrium(-cuda)?)[_-].*/\1/')"
info "Checking $(basename "$PACKAGE") on $PRETTY"

# ---- The package manager of this distribution ----
export DEBIAN_FRONTEND=noninteractive
install_package() {
    if [ "$FORMAT" = deb ]; then apt-get install -y "$PACKAGE"; else dnf install -y "$PACKAGE"; fi
}
install_again() {
    # What an upgrade (or a reinstall) runs: the same maintainer scripts, over an existing installation. rpm itself
    # (unlike dnf, which installed the package the first time) refuses a package that is not signed, and this one
    # is not: the signature is the only thing it is told not to look at.
    if [ "$FORMAT" = deb ]; then
        apt-get install -y --reinstall "$PACKAGE"
    else
        rpm -Uvh --replacepkgs --nosignature "$PACKAGE"
    fi
}
remove_package() {
    if [ "$FORMAT" = deb ]; then apt-get remove -y "$PACKAGE_NAME"; else dnf remove -y "$PACKAGE_NAME"; fi
}
install_test_tools() {
    # Only what the checks need to look at the program: a virtual display and a validator. Installed after the
    # package, so that nothing in it hides a dependency that the package forgot to name.
    if [ "$FORMAT" = deb ]; then
        apt-get install -y xvfb xauth desktop-file-utils
    else
        dnf install -y xorg-x11-server-Xvfb xauth desktop-file-utils
    fi
}

# What the install script said about what it could not set up (it does not fail the install, so only its words tell).
check_setup_messages() {
    if grep -q "packages of the Articles and Telegram tabs could not be set up" "$1"; then
        fail "the install script could not set up the packages of the Articles and Telegram tabs (see the log above)"
    fi
    if grep -q "speech engine for the Audio/Video tab could not be set up" "$1"; then
        if [ "$ALLOW_NO_SPEECH" = 1 ]; then
            SPEECH_MISSING=1
            echo "WARN  the speech engine could not be set up on this distribution (allowed for it in the CI matrix)"
        else
            fail "the install script could not set up the speech engine of the Audio/Video tab (see the log above)"
        fi
    fi
}

# ---- 1. Install ----
# On a machine that has it already, installing the same version would change nothing and the checks would look at
# an older installation, so a machine like that is refused.
if { [ "$FORMAT" = deb ] && dpkg-query -W -f='${db:Status-Abbrev}' "$PACKAGE_NAME" 2> /dev/null | grep -q '^ii'; } \
   || { [ "$FORMAT" = rpm ] && rpm -q "$PACKAGE_NAME" > /dev/null 2>&1; }; then
    echo "$PACKAGE_NAME is already installed on this machine. Run this on a clean one." >&2
    exit 2
fi
[ "$FORMAT" = deb ] && apt-get update -qq
echo "::group::Installing $(basename "$PACKAGE")"
if ! install_package > "$LOG" 2>&1; then
    echo "::endgroup::"
    fail "the package could not be installed" "$LOG"
fi
cat "$LOG"
echo "::endgroup::"
check_setup_messages "$LOG"
ok "the package installed, with the dependencies of this distribution"

# ---- 2. The files ----
for path in /usr/bin/textrium /usr/lib/textrium/setup-venv \
            "/usr/share/applications/$APP_ID.desktop" "/usr/share/icons/hicolor/scalable/apps/$APP_ID.svg" \
            /opt/textrium/main.py /opt/textrium/ui/main_window.py \
            /opt/textrium/web/gui/tabs/articles_tab.py /opt/textrium/web/gui/tabs/telegram_tab.py; do
    [ -e "$path" ] || fail "the package did not install $path"
done
[ -x /usr/bin/textrium ] || fail "/usr/bin/textrium is not executable"
ok "the program, the launcher, the menu entry and the icon are in place"

# ---- 3. The private Python environment ----
check_environment() {
    [ -x /opt/textrium/venv/bin/python3 ] || fail "there is no private Python environment in /opt/textrium/venv"
    CHECK_SPEECH=$((1 - SPEECH_MISSING)) /opt/textrium/venv/bin/python3 - > "$LOG" 2>&1 <<'PYTHON' \
        || fail "a library the program needs cannot be imported" "$LOG"
import importlib
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

print("GTK %d.%d, libadwaita %d.%d" % (Gtk.get_major_version(), Gtk.get_minor_version(),
                                       Adw.get_major_version(), Adw.get_minor_version()))
try:
    importlib.import_module("pymupdf")
except ImportError:
    importlib.import_module("fitz")  # what older PyMuPDF packages of the distributions are called
names = ["PIL.Image", "trafilatura", "httpx", "telethon", "playwright.sync_api"]
if os.environ["CHECK_SPEECH"] == "1":
    names += ["faster_whisper", "av"]
for name in names:
    importlib.import_module(name)
print("every library imports" if os.environ["CHECK_SPEECH"] == "1" else "every library imports (but the speech engine)")
PYTHON
    sed 's/^/    /' "$LOG"
}
check_environment
ok "GTK, libadwaita and every Python library of the five tabs import in the private environment"

# ---- 4. The menu entry ----
install_test_tools > "$LOG" 2>&1 || fail "the tools that the checks need could not be installed" "$LOG"
desktop-file-validate "/usr/share/applications/$APP_ID.desktop" > "$LOG" 2>&1 \
    || fail "the menu entry is not valid" "$LOG"
ok "the menu entry is valid"

# ---- 5. The program runs ----
# Nothing of the user's: the program writes its settings and data into these.
export XDG_CONFIG_HOME="$SCRATCH/config" XDG_DATA_HOME="$SCRATCH/data" HOME="$SCRATCH/home"
mkdir -p "$HOME"
# A container has no graphics card: draw in software, as GTK does by itself once it has failed to find one.
export GSK_RENDERER=cairo LIBGL_ALWAYS_SOFTWARE=1

# The real launcher, as the menu entry runs it. Still alive when the timeout stops it (exit code 124) is a pass.
set +e
xvfb-run -a timeout 15 textrium > "$LOG" 2>&1
code=$?
set -e
[ "$code" -eq 124 ] || fail "the program stopped by itself (exit code $code) instead of staying up for 15 seconds" "$LOG"
grep -q "Traceback" "$LOG" && fail "the program printed an error while it ran" "$LOG"
ok "the program was still running after 15 seconds"

# The code that was installed, with the libraries of the private environment: every tab has to open.
cat > "$SCRATCH/tabs.py" <<'PYTHON'
import sys
import time

sys.path.insert(0, "/opt/textrium")
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib

Adw.init()
from ui.main_window import OcrWindow

window = OcrWindow()
window.present()
for tab in ("pdf", "image", "media", "articles", "telegram"):
    window._select_tab(tab, remember=False)
    end = time.monotonic() + 0.3
    while time.monotonic() < end:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)
    print("opened the %s tab" % tab)
assert window._web.articles_tab is not None, "the Articles tab shows the page for missing packages"
assert window._web.telegram_tab is not None, "the Telegram tab shows the page for missing packages"
print("all five tabs are there")
PYTHON
xvfb-run -a /opt/textrium/venv/bin/python3 "$SCRATCH/tabs.py" > "$LOG" 2>&1 \
    || fail "the main window or one of its five tabs could not be opened" "$LOG"
sed 's/^/    /' "$LOG"
ok "all five tabs open, with what the package installed"

# ---- 6. Installing over the installation (an upgrade) ----
echo "::group::Installing the package again over itself"
if ! install_again > "$LOG" 2>&1; then
    echo "::endgroup::"
    fail "installing the package over itself failed" "$LOG"
fi
cat "$LOG"
echo "::endgroup::"
check_setup_messages "$LOG"
check_environment
ok "installing the package again over itself leaves a working installation"

# ---- 7. Removing ----
echo "::group::Removing the package"
if ! remove_package > "$LOG" 2>&1; then
    echo "::endgroup::"
    fail "the package could not be removed" "$LOG"
fi
cat "$LOG"
echo "::endgroup::"
for path in /opt/textrium /usr/bin/textrium /usr/lib/textrium "/usr/share/applications/$APP_ID.desktop"; do
    [ ! -e "$path" ] || fail "removing the package left $path behind"
done
ok "removing the package removed everything it installed"

echo
echo "RESULT: $(basename "$PACKAGE") installs, runs, upgrades and uninstalls on $PRETTY."
[ "$SPEECH_MISSING" -eq 0 ] || echo "        (without the speech engine of the Audio/Video tab, which could not be installed there)"
