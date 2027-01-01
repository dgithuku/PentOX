set -x
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq; apt-get install -y -qq --no-install-recommends curl ca-certificates xvfb xauth imagemagick x11-apps procps file dbus-x11 xdg-utils fontconfig fonts-dejavu-core libxi6 libxtst6 libxrender1 >/dev/null
useradd -m -s /bin/bash tester
shot() { runuser -u tester -- env DISPLAY=:9 import -window root /tmp/$1.png; convert /tmp/$1.png -resize 900x -quality 45 /tmp/$1.jpg; echo "SHOT-$1 $(base64 -w0 /tmp/$1.jpg)"; }
Xvfb :9 -screen 0 1280x900x24 >/dev/null 2>&1 & sleep 2; chmod 1777 /tmp
if [ "$1" = burp ]; then
  time curl -fsSL --proto =https -o /tmp/burp.sh "https://portswigger.net/burp/releases/startdownload?product=desktop&version=2026.12.4&type=linux"
  ls -l /tmp/burp.sh; file /tmp/burp.sh; sha256sum /tmp/burp.sh; head -c 3000 /tmp/burp.sh | strings | head -20
  time sh /tmp/burp.sh -q -dir /opt/BurpSuite < /dev/null; echo "exit $?"
  ls -la /opt /opt/BurpSuite /opt/BurpSuite/.install4j | head -60; cat /opt/BurpSuite/.install4j/response.varfile; du -sh /opt/BurpSuite
  find / -xdev -name '*urp*' -not -path '/proc/*' -not -path '/opt/BurpSuite/*' 2>/dev/null; find / -xdev -name '*urp*.desktop' -exec cat {} \;
  B=$(find /opt/BurpSuite -maxdepth 1 -name 'Burp*' -type f | head -1); echo "launcher $B"
  (runuser -u tester -- env HOME=/home/tester DISPLAY=:9 "$B" > /tmp/b.log 2>&1 &) ; sleep 45; tail -20 /tmp/b.log; shot one; ps aux | grep -i burp | head -3 | cut -c1-200
else
  printf 'Types: deb\nURIs: http://deb.debian.org/debian\nSuites: trixie\nComponents: contrib\nSigned-By: /usr/share/keyrings/debian-archive-keyring.gpg\n' > /etc/apt/sources.list.d/c.sources
  apt-get update -qq; apt-get install -y --no-install-recommends torbrowser-launcher 2>&1 | tail -5; dpkg -L torbrowser-launcher | grep -E "desktop$|bin/|apparmor|asc|gpg"; apt-cache show torbrowser-launcher | grep -E "Version|Depends|Recommends"
  (runuser -u tester -- env HOME=/home/tester DISPLAY=:9 dbus-run-session torbrowser-launcher > /tmp/t.log 2>&1 &) ; sleep 40; shot one; sleep 80; shot two; cat /tmp/t.log | tail -40; find /home/tester/.local/share/torbrowser -maxdepth 5 | head -30; ps aux | grep -iE "firefox|tor" | head -5 | cut -c1-200
fi
