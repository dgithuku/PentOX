#!/bin/bash
# Make the key that signs PentOX updates. Do this once, on your own computer: bash os/make-key.sh
# Without Linux:
#   docker run --rm -it -v "${PWD}:/src" debian:trixie bash /src/os/make-key.sh
# Whoever has the private part can send software to every PentOX system, so never commit or share it.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PUBLIC=$ROOT/os/pentox-repo.asc
PRIVATE=$ROOT/PRIVATE-signing-key.txt
if [ -e "$PUBLIC" ] && [ "${1:-}" != --replace ]; then
  echo "There is a key already: os/pentox-repo.asc"
  echo "Systems that trust it would refuse updates signed by a new one. To replace it anyway, add --replace"
  exit 1
fi
command -v gpg >/dev/null || { apt-get update -qq && apt-get install -y -qq gnupg >/dev/null; }
GNUPGHOME=$(mktemp -d); export GNUPGHOME
trap 'gpgconf --kill all 2>/dev/null; rm -rf "$GNUPGHOME"' EXIT
gpg --batch --quiet --pinentry-mode loopback --passphrase '' --quick-generate-key "PentOX updates" ed25519 sign never
gpg --batch --quiet --armor --export > "$PUBLIC"
(umask 077; gpg --batch --quiet --pinentry-mode loopback --passphrase '' --armor --export-secret-keys > "$PRIVATE")
echo
echo "1. On GitHub: Settings > Secrets and variables > Actions > New repository secret"
echo "   Name:   PENTOX_SIGNING_KEY"
echo "   Secret: everything in PRIVATE-signing-key.txt"
echo "2. Keep a copy somewhere safe and offline, then delete PRIVATE-signing-key.txt"
echo "3. Commit os/pentox-repo.asc. That one is public, and says PUBLIC KEY in its first line."
