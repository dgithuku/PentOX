#!/bin/bash
# Make the signed update repository from finished packages.
# Usage: make-repo.sh PACKAGES_FOLDER SITE_FOLDER      The private key comes from $PENTOX_SIGNING_KEY.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
DEBS=$(cd "$1" && pwd)
SITE=$(mkdir -p "$2" && cd "$2" && pwd)
[ -n "${PENTOX_SIGNING_KEY:-}" ] || { echo "PENTOX_SIGNING_KEY is empty"; exit 1; }
for tool in apt-ftparchive:apt-utils gpg:gnupg; do
  command -v "${tool%%:*}" >/dev/null || { apt-get update -qq && apt-get install -y -qq "${tool##*:}" >/dev/null; }
done
GNUPGHOME=$(mktemp -d); export GNUPGHOME
trap 'gpgconf --kill all 2>/dev/null; rm -rf "$GNUPGHOME"' EXIT
printf '%s\n' "$PENTOX_SIGNING_KEY" | gpg --batch --quiet --import
mine=$(gpg --batch --with-colons --list-secret-keys | awk -F: '/^fpr/ {print $10; exit}')
if grep -q "^${mine:-none}" "$HERE/retired-keys.txt"; then echo "This signing key is retired. Make a new one."; exit 1; fi
# The key must be the one that installed systems trust, or they would refuse every update.
known=$(gpg --batch --with-colons --show-keys "$HERE/pentox-repo.asc" | awk -F: '/^fpr/ {print $10; exit}')
[ "$mine" = "$known" ] || { echo "The signing key does not match os/pentox-repo.asc"; exit 1; }

mkdir -p "$SITE/pool"
for deb in "$DEBS"/*.deb; do
  case $deb in */pentox-live_*) ;; *) cp "$deb" "$SITE/pool/" ;; esac     # the installer stays on the disc
done
cd "$SITE"
for arch in amd64 arm64; do
  mkdir -p "dists/stable/main/binary-$arch"
  apt-ftparchive packages pool > "dists/stable/main/binary-$arch/Packages"
  gzip -9kf "dists/stable/main/binary-$arch/Packages"
done
release=$(mktemp)
apt-ftparchive -o APT::FTPArchive::Release::Origin=PentOX -o APT::FTPArchive::Release::Label=PentOX \
  -o APT::FTPArchive::Release::Suite=stable -o APT::FTPArchive::Release::Codename=stable \
  -o APT::FTPArchive::Release::Architectures="amd64 arm64" -o APT::FTPArchive::Release::Components=main \
  release dists/stable > "$release"
mv "$release" dists/stable/Release; chmod 644 dists/stable/Release
gpg --batch --yes --clearsign -o dists/stable/InRelease dists/stable/Release
gpg --batch --yes --armor --detach-sign -o dists/stable/Release.gpg dists/stable/Release
cp "$HERE/pentox-repo.asc" pentox-repo.asc
# For systems from an image that had no update address yet. It adds the same files that the pentox package brings.
part() { dpkg-deb --fsys-tarfile pool/pentox_*_all.deb | tar -xO "./$1"; }
{ echo '#!/bin/bash'
  echo '# Connect this PentOX system to its updates. You need this only once.'
  echo 'set -euo pipefail'
  echo '[ "$(id -u)" = 0 ] || exec sudo bash "$0" "$@"'
  for f in usr/share/keyrings/pentox-repo.asc etc/apt/sources.list.d/pentox.sources etc/apt/preferences.d/pentox; do
    echo "cat > /$f <<'PENTOX'"; part "$f"; echo PENTOX; echo "chmod 644 /$f"
  done
  echo 'echo "Connected. Now run: pentox-update"'; } > connect.sh
cat > index.html <<'H'
<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>PentOX updates</title>
<style>body{font:16px/1.6 system-ui,sans-serif;background:#0a141c;color:#e8f1f1;max-width:38rem;margin:15vh auto;padding:0 1.5rem}h1{color:#2dd4bf}code{background:#13242f;padding:.15em .45em;border-radius:6px}</style>
<h1>PentOX updates</h1><p>PentOX systems get their new versions from here. There is nothing to download by hand: run <code>pentox-update</code>.</p></html>
H
echo "Repository ready in $SITE"
