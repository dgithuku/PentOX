#!/bin/bash
# Test an update from start to finish on a throwaway Debian system, with the real app makers:
#   docker run --rm -v "$PWD:/src:ro" debian:trixie bash /src/tests/update.sh
set -euo pipefail
[ -f /.dockerenv ] || { echo "Run this in a container: it changes the system."; exit 1; }
export DEBIAN_FRONTEND=noninteractive UPDATE_URL=http://127.0.0.1:8001
fail() { echo "FAILED: $*"; exit 1; }
step() { echo; echo "==> $*"; }
apt-get update -qq
apt-get install -y -qq --no-install-recommends gnupg apt-utils python3 curl ca-certificates > /dev/null
cp -r /src /work
echo xz-utils > /work/desktop.txt     # the real desktop is large, and not what this tests
export DESKTOP=/work/desktop.txt
version() { sed -i "s/^VERSION = .*/VERSION = \"$1\"/" /work/pentox/__init__.py; }

step "An installed system that has no update address"
version 0.0.1
UPDATE_URL='' /work/os/make-debs.sh /tmp/old > /dev/null
rm /tmp/old/pentox-live_*.deb
apt-get install -y -qq --no-install-recommends /tmp/old/*.deb > /dev/null
[ ! -e /etc/apt/sources.list.d/pentox.sources ] || fail "it has an update address already"

step "A newer version, signed with a key made for this test"
rm -f /work/os/pentox-repo.asc
bash /work/os/make-key.sh > /dev/null
version 0.0.2
/work/os/make-debs.sh /tmp/new > /dev/null
PENTOX_SIGNING_KEY=$(cat /work/PRIVATE-signing-key.txt) /work/os/make-repo.sh /tmp/new /tmp/site
python3 -m http.server -b 127.0.0.1 -d /tmp/site 8001 > /dev/null 2>&1 &
sleep 2

step "Connect and update"
curl -fsS "$UPDATE_URL/connect.sh" -o /tmp/connect.sh
bash /tmp/connect.sh
pentox-update -y
[ "$(dpkg-query -W -f '${Version}' pentox-desktop)" = 0.0.2 ] || fail "the update did not arrive"

step "Apps from their own makers"
pentox-apps
useradd -m tester
for file in /usr/share/pentox/apps/*.app; do
  package=$(sed -n 's/^Package: *//p' "$file") folder=$(sed -n 's/^Folder: *//p' "$file")
  if [ -n "$package" ]; then dpkg-query -W "$package" || fail "$package is missing"; fi
  if [ -n "$folder" ]; then du -sh "$folder" || fail "$folder is missing"; fi
done
runuser -u tester -- code --version || fail "VS Code does not start"
runuser -u tester -- test -x /opt/BurpSuite/BurpSuite || fail "Burp Suite cannot be started by users"
ls /usr/share/applications | grep -i burp
[ -z "$(pentox-apps)" ] || fail "a finished app is installed again"

step "Tor Browser"
runuser -l tester -c 'pentox-tor-browser < /dev/null' 2> /tmp/tor.log || true     # there is no screen to show it on
[ -x /home/tester/.local/share/tor-browser/Browser/start-tor-browser ] || { tail -n 5 /tmp/tor.log; fail "Tor Browser is missing"; }

step "Later updates still work"
apt-get update 2>&1 | tee /tmp/update.log
! grep -E '^(W|E|Warning|Error):' /tmp/update.log || fail "a source has a problem"
pentox-update -y > /dev/null
echo; echo "All good."
