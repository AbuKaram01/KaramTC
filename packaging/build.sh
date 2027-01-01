#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Builds, into packaging/dist/, every package format this machine has the tools for:
#   textrium_<ver>_amd64.deb         textrium-cuda_<ver>_amd64.deb         (Debian/Ubuntu)
#   textrium-<ver>-1.x86_64.rpm      textrium-cuda-<ver>-1.x86_64.rpm      (Fedora/RHEL family)
#   textrium-<ver>-1-x86_64.pkg.tar.*  textrium-cuda-<ver>-1-x86_64.pkg.tar.*  (Arch Linux,
#                                                          built by packaging/build-arch.sh)
#
# The packages are small: they ship the app, and PyMuPDF, Pillow and PyGObject come from the
# distribution's own packages. The speech engine for the Audio/Video tab (faster-whisper) is not
# packaged by distributions, so on install the package's script (packaging/textrium-setup-venv, installed
# as /usr/lib/textrium/setup-venv) creates a private venv at /opt/textrium/venv and runs `pip install`
# there. That needs internet access once. If it is not available the install still succeeds and
# everything except the Audio/Video tab works; `sudo /usr/lib/textrium/setup-venv` finishes the job later.
#
# The cuda variant also installs NVIDIA's cuBLAS and cuDNN (pip wheels) into that venv, which
# faster-whisper needs to run on an NVIDIA GPU, and needs an NVIDIA driver. The launcher
# (packaging/textrium-launcher) points LD_LIBRARY_PATH at those libraries. The cpu and cuda packages
# conflict with each other, like KaramVT's.
#
# Tools needed on the machine that RUNS this script (not on the machine
# installing the packages) — at least one set:
#   .deb  → dpkg-deb  (Debian/Ubuntu: dpkg-dev)
#   .rpm  → rpmbuild  (the `rpm` package; `rpm-build` on Fedora)
#   Arch  → makepkg   (Arch Linux; must NOT be run as root — makepkg refuses)
# Formats whose tool is missing are skipped, with a note at the end.
# Extra makepkg options can be passed with MAKEPKG_FLAGS (e.g. MAKEPKG_FLAGS=-s to
# install missing dependencies with pacman first). The Arch packages are built by
# packaging/build-arch.sh, which you can also run on its own.

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK_DIR="$PROJECT_ROOT/packaging/work"
OUT_DIR="$PROJECT_ROOT/packaging/dist"
VERSION="$(sed -n 's/^VERSION[[:space:]]*=[[:space:]]*"\(.*\)"/\1/p' "$PROJECT_ROOT/src/config.py")"
APP_ID="io.github.AbuKaram01.Textrium"
MAINTAINER="AbuKaram01 <AbuKaram01@users.noreply.github.com>"

[ -n "$VERSION" ] || { echo "Could not read the version from src/config.py." >&2; exit 1; }

info() { printf '\033[1;34m==>\033[0m %s\n' "$1"; }
ok()   { printf '\033[1;32m\xE2\x9C\x93\033[0m %s\n' "$1"; }
warn() { printf '\033[1;33m! %s\033[0m\n' "$1"; }

HAVE_DEB=0; HAVE_RPM=0; HAVE_ARCH=0
command -v dpkg-deb >/dev/null 2>&1 && HAVE_DEB=1
command -v rpmbuild >/dev/null 2>&1 && HAVE_RPM=1
if command -v makepkg >/dev/null 2>&1; then
    if [ "$(id -u)" -eq 0 ]; then
        warn "makepkg is installed but refuses to run as root — run build.sh as a normal user to build the Arch packages."
    else
        HAVE_ARCH=1
    fi
fi
if [ $((HAVE_DEB + HAVE_RPM + HAVE_ARCH)) -eq 0 ]; then
    echo "No packaging tool found. Install at least one of: dpkg-deb (dpkg-dev), rpmbuild (rpm / rpm-build)," >&2
    echo "or run on Arch Linux as a normal user with makepkg available." >&2
    exit 1
fi

# Clean only what this script produces, so packages built by build-arch.sh survive.
rm -rf "$WORK_DIR/cpu" "$WORK_DIR/cuda"
mkdir -p "$WORK_DIR" "$OUT_DIR"
rm -f "$OUT_DIR"/textrium*_amd64.deb "$OUT_DIR"/textrium*.x86_64.rpm

# ── Shared payload: identical for every variant/format ──────────────────────
# $1 = payload folder, $2 = variant (cpu|cuda), recorded in /opt/textrium/variant so the setup script
# knows whether to install NVIDIA's libraries too.
build_payload() {
    local payload="$1" variant="$2"
    mkdir -p "$payload/opt/textrium"
    cp -r "$PROJECT_ROOT/src/main.py" "$PROJECT_ROOT/src/config.py" "$PROJECT_ROOT/src/settings.py" \
          "$PROJECT_ROOT/src/tools.py" "$PROJECT_ROOT/src/history_store.py" \
          "$PROJECT_ROOT/src/atomic_file.py" "$PROJECT_ROOT/src/pending.py" \
          "$PROJECT_ROOT/src/core" "$PROJECT_ROOT/src/providers" "$PROJECT_ROOT/src/ui" "$PROJECT_ROOT/src/web" \
          "$payload/opt/textrium/"
    find "$payload/opt/textrium" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
    printf '%s\n' "$variant" > "$payload/opt/textrium/variant"

    mkdir -p "$payload/usr/bin" "$payload/usr/lib/textrium"
    cp "$PROJECT_ROOT/packaging/textrium-launcher" "$payload/usr/bin/textrium"
    cp "$PROJECT_ROOT/packaging/textrium-setup-venv" "$payload/usr/lib/textrium/setup-venv"
    chmod 755 "$payload/usr/bin/textrium" "$payload/usr/lib/textrium/setup-venv"

    mkdir -p "$payload/usr/share/applications"
    sed "s|^Exec=textrium-exec-placeholder|Exec=textrium|" \
        "$PROJECT_ROOT/data/${APP_ID}.desktop" \
        > "$payload/usr/share/applications/${APP_ID}.desktop"

    mkdir -p "$payload/usr/share/icons/hicolor/scalable/apps"
    cp "$PROJECT_ROOT/data/icons/hicolor/scalable/apps/${APP_ID}.svg" \
        "$payload/usr/share/icons/hicolor/scalable/apps/${APP_ID}.svg"
}

for variant in cpu cuda; do
    case "$variant" in
        cpu)
            pkg_name="textrium"
            conflicts_pkg="textrium-cuda"
            summary_suffix=""
            description_extra=""
            ;;
        cuda)
            pkg_name="textrium-cuda"
            conflicts_pkg="textrium"
            summary_suffix=" (CUDA-accelerated speech recognition)"
            description_extra=" The CUDA variant also installs NVIDIA's cuBLAS and cuDNN (a large download)
 and needs an NVIDIA driver."
            ;;
    esac

    info "Building payload for $pkg_name..."
    variant_dir="$WORK_DIR/$variant"
    payload="$variant_dir/payload"
    build_payload "$payload" "$variant"

    # ==== .deb ==============================================================
    if [ "$HAVE_DEB" -eq 1 ]; then
    info "Building ${pkg_name}_${VERSION}_amd64.deb..."
    deb_root="$variant_dir/deb-root"
    rm -rf "$deb_root"
    cp -r "$payload" "$deb_root"
    mkdir -p "$deb_root/DEBIAN"

    cat > "$deb_root/DEBIAN/control" << CONTROL
Package: $pkg_name
Version: $VERSION
Section: utils
Priority: optional
Architecture: amd64
Depends: python3 (>= 3.10), python3-venv, python3-pip, python3-gi, python3-gi-cairo, gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.5), python3-fitz, python3-pil, tesseract-ocr, tesseract-ocr-ara, tesseract-ocr-eng
Recommends: hicolor-icon-theme
Conflicts: $conflicts_pkg
Maintainer: $MAINTAINER
Description: Independent text tools in one desktop app: copy text out of images, PDFs and recordings, and save web articles and Telegram channels${summary_suffix}
 Textrium - Independent Tools. One Desktop App.
 .
 A GTK4 + libadwaita desktop app that brings independent text tools
 together, each tab with its own purpose and workflow: extracting text from
 images (JPEG, PNG, WebP) and PDFs, with hybrid direct-text/OCR extraction,
 transcribing audio and video, and saving web articles and Telegram
 channels. The images, PDFs and recordings never leave the computer: on
 install it downloads the packages of the Audio/Video, Articles and Telegram
 tabs into a private Python environment (needs internet access then; the
 Image and PDF tabs work without it).${description_extra}
CONTROL

    cat > "$deb_root/DEBIAN/postinst" << 'POSTINST'
#!/bin/sh
set -e
# Makes the app icon show up immediately instead of only after the next
# unrelated package triggers a cache rebuild (or a logout/login).
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi
case "$1" in
    configure)
        # Only the Audio/Video, Articles and Telegram tabs need what this downloads, so a failure
        # here (no internet, say) must not make the install itself fail.
        if ! /usr/lib/textrium/setup-venv; then
            echo "Textrium: not everything it downloads could be set up (the messages above say what)."
            echo "The rest works. Fix the cause (internet connection?) and run:"
            echo "    sudo /usr/lib/textrium/setup-venv"
        fi
        ;;
esac
exit 0
POSTINST
    cat > "$deb_root/DEBIAN/postrm" << 'POSTRM'
#!/bin/sh
set -e
# The private environment is made at install time, so dpkg never tracked it (and anything
# written under /opt/textrium at run time would be untracked too): remove the whole folder.
if [ "$1" = "purge" ] || [ "$1" = "remove" ]; then
    rm -rf /opt/textrium
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi
exit 0
POSTRM
    chmod 755 "$deb_root/DEBIAN/postinst" "$deb_root/DEBIAN/postrm"

    dpkg-deb --build --root-owner-group "$deb_root" "$OUT_DIR/${pkg_name}_${VERSION}_amd64.deb" >/dev/null
    ok "${pkg_name}_${VERSION}_amd64.deb"
    fi

    # ==== .rpm ==============================================================
    if [ "$HAVE_RPM" -eq 1 ]; then
    info "Building ${pkg_name}-${VERSION}-1.x86_64.rpm..."
    rpm_topdir="$variant_dir/rpmbuild"
    mkdir -p "$rpm_topdir"/{BUILD,RPMS,SOURCES,SPECS,SRPMS,BUILDROOT} "$variant_dir/rpmdb"

    # Package names verified against Fedora's actual repos rather than
    # assumed — python3-PyMuPDF, python3-gobject, gtk4, and libadwaita are
    # all real, current Fedora package names (unlike Debian's python3-fitz,
    # Fedora's PyMuPDF package keeps the project's own capitalization).
    spec_file="$rpm_topdir/SPECS/${pkg_name}.spec"
    cat > "$spec_file" << SPEC
Name:           $pkg_name
Version:        $VERSION
Release:        1
Summary:        Independent text tools in one desktop app: copy text out of images, PDFs and recordings, and save web articles and Telegram channels${summary_suffix}
License:        AGPL-3.0-or-later
URL:            https://github.com/AbuKaram01/Textrium
BuildArch:      x86_64
# Every real runtime dependency is already declared by hand below, so
# rpmbuild's automatic dependency scanner (which would otherwise inspect each
# payload file, including the shebang of /usr/bin/textrium) is switched off.
# Note: this does not stop rpmbuild from opening the system RPM database on a
# non-RPM-native distro; that is handled by the rpmbuild flags further down.
AutoReqProv:    no

Requires:       python3 >= 3.10
Requires:       python3-pip
Requires:       python3-gobject
# GTK cannot be imported without the typelib of cairo, which this package has: python3-gobject needs it on some
# releases of Fedora (45) and not on others (44), so it is named here instead of being left to chance.
Requires:       gobject-introspection
Requires:       gtk4
Requires:       libadwaita >= 1.5
Requires:       python3-PyMuPDF
Requires:       python3-pillow
Requires:       tesseract
Requires:       tesseract-langpack-ara
Requires:       tesseract-langpack-eng
Requires:       tesseract-osd
Recommends:     hicolor-icon-theme
Conflicts:      $conflicts_pkg

%description
Textrium - Independent Tools. One Desktop App.

A GTK4 + libadwaita desktop app that brings independent text tools
together, each tab with its own purpose and workflow: extracting text from
images (JPEG, PNG, WebP) and PDFs, with hybrid direct-text/OCR extraction,
transcribing audio and video, and saving web articles and Telegram
channels. The images, PDFs and recordings never leave the computer: on
install it downloads the packages of the Audio/Video, Articles and Telegram
tabs into a private Python environment (needs internet access then; the
Image and PDF tabs work without it).${description_extra}

%install
rm -rf %{buildroot}
mkdir -p %{buildroot}
cp -a $payload/. %{buildroot}/

%files
/opt/textrium
/usr/bin/textrium
/usr/lib/textrium
/usr/share/applications/${APP_ID}.desktop
/usr/share/icons/hicolor/scalable/apps/${APP_ID}.svg

%post
gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor >/dev/null 2>&1 || :
# Only the Audio/Video, Articles and Telegram tabs need what this downloads, so a failure here
# (no internet, say) must not make the install itself fail.
if ! /usr/lib/textrium/setup-venv; then
    echo "Textrium: not everything it downloads could be set up (the messages above say what)."
    echo "The rest works. Fix the cause (internet connection?) and run:"
    echo "    sudo /usr/lib/textrium/setup-venv"
fi

%postun
# \$1 is the count of this package's installs remaining after the
# operation — 0 means a full removal, not an upgrade in progress.
if [ "\$1" = "0" ]; then
    rm -rf /opt/textrium
fi
gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor >/dev/null 2>&1 || :
SPEC

    # Two flags keep rpmbuild away from the machine's own RPM database, which
    # on Debian/Ubuntu (rpmbuild installed only to build this) is root-owned and
    # unreadable for a normal user. That is what used to print
    # "Unable to open sqlite database /var/lib/rpm/rpmdb.sqlite" on a build that
    # then succeeded anyway:
    #   --nodeps          this spec has no BuildRequires, so there is nothing to
    #                     verify; skipping the check skips the database access.
    #   _dbpath (private) any remaining database access goes to a throwaway
    #                     directory inside the work dir instead of /var/lib/rpm.
    # Output goes to a log and is only shown if the build fails: rpmbuild traces
    # every build-script command ("+ cd ...") to stderr, which is just noise.
    rpm_log="$variant_dir/rpmbuild.log"
    if rpmbuild --nodeps \
                --define "_dbpath $variant_dir/rpmdb" \
                --define "_topdir $rpm_topdir" \
                -bb "$spec_file" >"$rpm_log" 2>&1; then
        find "$rpm_topdir/RPMS" -name "*.rpm" -exec mv {} "$OUT_DIR/" \;
        ok "${pkg_name}-${VERSION}-1.x86_64.rpm"
    else
        cat "$rpm_log" >&2
        warn "rpmbuild failed — its output is shown above. The .deb (if built) is unaffected."
    fi
    fi
done

[ "$HAVE_DEB" -eq 1 ] || warn "dpkg-deb not found — skipped the .deb packages (install dpkg-dev to build them)."
[ "$HAVE_RPM" -eq 1 ] || warn "rpmbuild not found — skipped the .rpm packages (install rpm-build: 'sudo dnf install rpm-build' on Fedora/RHEL, 'sudo zypper install rpm-build' on openSUSE)."

# ==== Arch (.pkg.tar.zst) ====================================================
# build-arch.sh makes the source tarball from this checkout and runs makepkg on
# packaging/arch/PKGBUILD, leaving both packages in packaging/dist.
if [ "$HAVE_ARCH" -eq 1 ]; then
    info "Building the Arch packages (packaging/build-arch.sh)..."
    # shellcheck disable=SC2086  # MAKEPKG_FLAGS is meant to word-split
    if "$PROJECT_ROOT/packaging/build-arch.sh" --noconfirm ${MAKEPKG_FLAGS:-}; then
        ok "Arch packages built."
    else
        warn "build-arch.sh failed (see its output above) — the other packages are unaffected."
    fi
else
    warn "makepkg not usable here — skipped the Arch packages. It's Arch-specific tooling (ships with base-devel); build them on an Arch machine, either by running this script there or with ./packaging/build-arch.sh."
fi

echo
ok "Done. Output in: $OUT_DIR"
ls -la "$OUT_DIR" 2>/dev/null || true
