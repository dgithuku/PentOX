#!/bin/bash
# Turn os/pkg and the pentox command into .deb packages, so apt can update them.
# Usage: make-debs.sh OUTPUT_FOLDER [CODENAME]
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(mkdir -p "$1" && cd "$1" && pwd)
CODENAME=${2:-trixie}
DESKTOP=${DESKTOP:-$HERE/desktop.txt}
TOOLS=${TOOLS:-$HERE/tools.txt}
VERSION=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$HERE/../pentox/__init__.py")
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
list() { sed 's/#.*//' "$1" | tr -s ' \t\r' '\n' | grep . | paste -sd, | sed 's/,/, /g'; }

package() {   # name, description, dependency lines, diverted files...
  local name=$1 about=$2 deps=$3 dir=$STAGE/$1; shift 3
  mkdir -p "$dir/DEBIAN"
  [ -d "$HERE/pkg/$name" ] && cp -r "$HERE/pkg/$name/." "$dir/"
  if [ "$name" = pentox ]; then
    mkdir -p "$dir/usr/lib/python3/dist-packages"
    cp -r "$HERE/../pentox" "$dir/usr/lib/python3/dist-packages/"
    find "$dir" -name __pycache__ -prune -exec rm -r {} +
  fi
  if [ "$name" = pentox ]; then
    mkdir -p "$dir/usr/share/pentox"
    cp "$HERE/../CHANGELOG.md" "$dir/usr/share/pentox/news.md"
    # New versions come from our own signed repository. It may only supply PentOX's own packages.
    if [ -n "${UPDATE_URL:-}" ] && [ -f "$HERE/pentox-repo.asc" ]; then
      mkdir -p "$dir/usr/share/keyrings" "$dir/etc/apt/sources.list.d" "$dir/etc/apt/preferences.d"
      cp "$HERE/pentox-repo.asc" "$dir/usr/share/keyrings/pentox-repo.asc"
      printf 'Types: deb\nURIs: %s\nSuites: stable\nComponents: main\nSigned-By: /usr/share/keyrings/pentox-repo.asc\n' \
        "$UPDATE_URL" > "$dir/etc/apt/sources.list.d/pentox.sources"
      printf 'Package: *\nPin: release o=PentOX\nPin-Priority: -1\n\nPackage: pentox pentox-tools pentox-desktop\nPin: release o=PentOX\nPin-Priority: 500\n' \
        > "$dir/etc/apt/preferences.d/pentox"
    fi
  fi
  # Set permissions here: a copy made on Windows does not carry them.
  find "$dir" -type d -exec chmod 755 {} +
  find "$dir" -type f -exec chmod 644 {} +
  find "$dir/usr/bin" "$dir/usr/sbin" -type f -exec chmod 755 {} + 2>/dev/null || true
  if [ -d "$dir/etc/sudoers.d" ]; then chmod 440 "$dir"/etc/sudoers.d/*; fi
  if [ -f "$dir/etc/os-release" ]; then sed -i "s/@SUITE@/$CODENAME/; s/@VERSION@/$VERSION/" "$dir/etc/os-release"; fi
  if [ -d "$dir/etc/apt/apt.conf.d" ]; then sed -i "s/@SUITE@/$CODENAME/" "$dir"/etc/apt/apt.conf.d/*; fi
  printf 'Package: %s\nVersion: %s\nArchitecture: all\nMaintainer: PentOX <pentox@localhost>\nSection: admin\nPriority: optional\n%b\nDescription: %s\n' \
    "$name" "$VERSION" "$deps" "$about" > "$dir/DEBIAN/control"
  # Files that replace another package's are not settings of ours, or dpkg would stop and ask about them.
  (cd "$dir" && find etc -type f 2>/dev/null | sed 's|^|/|' | grep -vxF "$(printf '%s\n' none "$@")") > "$dir/DEBIAN/conffiles" || true
  [ -s "$dir/DEBIAN/conffiles" ] || rm -f "$dir/DEBIAN/conffiles"
  if [ $# -gt 0 ]; then
    { echo '#!/bin/sh'; echo 'set -e'; for f in "$@"; do
      echo "dpkg-divert --package $name --add --rename --divert $f.distrib $f"; done; } > "$dir/DEBIAN/preinst"
    { echo '#!/bin/sh'; echo 'set -e'; echo 'if [ "$1" = remove ]; then'; for f in "$@"; do
      echo "  dpkg-divert --package $name --remove --rename --divert $f.distrib $f"; done; echo fi; } > "$dir/DEBIAN/postrm"
    chmod 755 "$dir/DEBIAN/preinst" "$dir/DEBIAN/postrm"
  fi
  if [ "$name" = pentox ]; then
    printf '#!/bin/sh\nset -e\ncp /usr/share/pentox/motd /etc/motd\npy3compile -p pentox || true\nsystemctl enable pentox-firewall.service pentox-apps.timer || true\nif [ -d /run/systemd/system ]; then systemctl daemon-reload; systemctl restart pentox-firewall.service; sysctl -q --system || true; fi\n' > "$dir/DEBIAN/postinst"
    printf '#!/bin/sh\nset -e\npy3clean -p pentox || true\n' > "$dir/DEBIAN/prerm"
    chmod 755 "$dir/DEBIAN/postinst" "$dir/DEBIAN/prerm"
  fi
  if [ "$name" = pentox-desktop ]; then
    # Fetch new apps in the background, because apt is still busy with this package.
    printf '#!/bin/sh\nset -e\nif [ -d /run/systemd/system ]; then systemctl daemon-reload; systemctl start --no-block pentox-apps.service || true; fi\n' > "$dir/DEBIAN/postinst"
    chmod 755 "$dir/DEBIAN/postinst"
  fi
  dpkg-deb --build --root-owner-group -Zxz "$dir" "$OUT/${name}_${VERSION}_all.deb" >/dev/null
}

package pentox "PentOX command, updates and system identity" \
  "Depends: python3, sudo, nftables, gnupg, curl, ca-certificates, python3-docx, python3-openpyxl\nRecommends: $(list "$HERE/base.txt")" /etc/os-release /etc/issue
package pentox-tools "PentOX selection of penetration testing tools" \
  "Depends: pentox (= $VERSION)\nRecommends: $(list "$TOOLS")"
package pentox-desktop "PentOX desktop and login screen" \
  "Depends: pentox (= $VERSION), $(list "$DESKTOP")" \
  /etc/xdg/xfce4/panel/default.xml \
  /etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml \
  /etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfwm4.xml \
  /etc/xdg/autostart/light-locker.desktop \
  /etc/xdg/autostart/picom.desktop
package pentox-live "PentOX installer and live storage" \
  "Depends: pentox (= $VERSION), whiptail, cryptsetup, fdisk, dosfstools"
ls "$OUT"/*.deb
