#!/bin/bash
# Connect this PentOX system to its updates. You need this only once.
set -euo pipefail
[ "$(id -u)" = 0 ] || exec sudo bash "$0" "$@"
cat > /usr/share/keyrings/pentox-repo.asc <<'PENTOX'
-----BEGIN PGP PUBLIC KEY BLOCK-----

mDMEazgoOhYJKwYBBAHaRw8BAQdA/fSITFBPiREMIoeIiYMrFDqvK/ThY1nxKu0E
g4/BLUm0DlBlbnRPWCB1cGRhdGVziJAEExYKADgWIQSmGOt1iyJf/xvjNCayHs9w
PPlFMAUCazgoOgIbAwULCQgHAgYVCgkICwIEFgIDAQIeAQIXgAAKCRCyHs9wPPlF
MGPWAPoD9xrw4fvtd6VSrKK47R0+aaM8OPqapf+AcphGf2zJTwEAvgCExg3N33qj
KHHqwoIt87741uNP3qKhXxg7jx3XswQ=
=IPVm
-----END PGP PUBLIC KEY BLOCK-----
PENTOX
chmod 644 /usr/share/keyrings/pentox-repo.asc
cat > /etc/apt/sources.list.d/pentox.sources <<'PENTOX'
Types: deb
URIs: https://raw.githubusercontent.com/dgithuku/PentOX/updates
Suites: stable
Components: main
Signed-By: /usr/share/keyrings/pentox-repo.asc
PENTOX
chmod 644 /etc/apt/sources.list.d/pentox.sources
cat > /etc/apt/preferences.d/pentox <<'PENTOX'
Package: *
Pin: release o=PentOX
Pin-Priority: -1

Package: pentox pentox-tools pentox-desktop
Pin: release o=PentOX
Pin-Priority: 500
PENTOX
chmod 644 /etc/apt/preferences.d/pentox
echo "Connected. Now run: pentox-update"
