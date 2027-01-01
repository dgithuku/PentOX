set -x
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq; apt-get install -y -qq --no-install-recommends curl ca-certificates gnupg xz-utils python3 xvfb xauth imagemagick x11-apps procps file dbus-x11 fonts-dejavu-core libgtk-3-0 libdbus-glib-1-2 libxt6 libasound2 >/dev/null
useradd -m -s /bin/bash tester
shot() { runuser -u tester -- env DISPLAY=:9 import -window root /tmp/$1.png; convert /tmp/$1.png -resize 900x -quality 45 /tmp/$1.jpg; echo "SHOT-$1 $(base64 -w0 /tmp/$1.jpg)"; }
Xvfb :9 -screen 0 1280x900x24 >/dev/null 2>&1 & sleep 2; chmod 1777 /tmp
install -m755 /src/os/pkg/pentox-desktop/usr/bin/pentox-tor-browser /usr/local/bin/ptb
T="runuser -u tester -- env HOME=/home/tester DISPLAY=:9"
sed 's/^maker=.*/maker=0000000000000000000000000000000000000000/' /usr/local/bin/ptb > /usr/local/bin/bad; chmod 755 /usr/local/bin/bad
$T bad < /dev/null 2>/dev/null; echo "exit with a wrong key: $?"; ls -la /home/tester/.local/share
time $T ptb < /dev/null 2>/tmp/err; echo "exit $?"; tail -c 300 /tmp/err; sleep 25; shot one
ls -la /home/tester/.local/share /home/tester/.local/share/tor-browser; du -sh /home/tester/.local/share/tor-browser; ps aux | grep -i firefox | head -2 | cut -c1-160
pkill -f firefox; sleep 4; time $T ptb; sleep 12; ps aux | grep -i firefox | head -1 | cut -c1-160
apt-get update >/dev/null; apt-get install -y zenity 2>&1 | tail -1
