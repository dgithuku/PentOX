#!/bin/bash
# Build a bootable PentOX ISO for the processor type this runs on.
# Run as root on Debian, or use the Docker command in README.md.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-$HERE/out}
WORK=${WORK:-/var/tmp/pentox-build}
SUITE=${SUITE:-trixie}
MIRROR=${MIRROR:-http://deb.debian.org/debian}
SECURITY=${SECURITY-deb http://security.debian.org/debian-security $SUITE-security main}
COMPONENTS=${COMPONENTS:-main}
COMPRESS=${COMPRESS:-zstd}            # xz makes a smaller image and takes longer
export UPDATE_URL=${UPDATE_URL:-}     # where installed systems get new PentOX versions
UPDATES=${UPDATES-deb $MIRROR $SUITE-updates $COMPONENTS}
export DESKTOP=${DESKTOP:-$HERE/desktop.txt} TOOLS=${TOOLS:-$HERE/tools.txt}
ARCH=$(dpkg --print-architecture)
KERNEL=${KERNEL:-linux-image-$ARCH}

case $ARCH in
  amd64) GRUB="grub-pc-bin grub-efi-amd64-bin" TARGET_GRUB="grub-efi-amd64 grub-pc-bin" ;;
  arm64) GRUB="grub-efi-arm64-bin" TARGET_GRUB="grub-efi-arm64" ;;
  *) echo "Unsupported processor type: $ARCH"; exit 1 ;;
esac
[ "$(id -u)" = 0 ] || { echo "Run this as root"; exit 1; }

apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
  debootstrap squashfs-tools xorriso mtools grub-common $GRUB >/dev/null

ROOT=$WORK/root
ISO=$WORK/iso
unmount() { for m in dev/pts dev sys proc; do mountpoint -q "$ROOT/$m" && umount "$ROOT/$m"; done; true; }
trap unmount EXIT
unmount
rm -rf --one-file-system "$WORK"
mkdir -p "$ROOT" "$ISO/live" "$ISO/boot/grub" "$OUT"

echo "==> Base system ($SUITE, $ARCH)"
debootstrap --variant=minbase "$SUITE" "$ROOT" "$MIRROR"

echo "==> Kernel, desktop and tools"
mount -t proc proc "$ROOT/proc"
mount -t sysfs sys "$ROOT/sys"
mount --bind /dev "$ROOT/dev"
mount --bind /dev/pts "$ROOT/dev/pts"
{ echo "deb $MIRROR $SUITE $COMPONENTS"
  if [ -n "$UPDATES" ]; then echo "$UPDATES"; fi
  if [ -n "$SECURITY" ]; then echo "$SECURITY"; fi; } > "$ROOT/etc/apt/sources.list"
cp /etc/resolv.conf "$ROOT/etc/resolv.conf"
printf '#!/bin/sh\nexit 101\n' > "$ROOT/usr/sbin/policy-rc.d"   # start no services while building
chmod +x "$ROOT/usr/sbin/policy-rc.d"
echo pentox > "$ROOT/etc/hostname"
mapfile -t WANTED < <(cat "$HERE/base.txt" "$TOOLS" | sed 's/#.*//' | tr -s ' \t\r' '\n' | grep .)
in_root() { DEBIAN_FRONTEND=noninteractive LC_ALL=C chroot "$ROOT" "$@"; }
in_root apt-get update -qq
in_root apt-get upgrade -y -qq
in_root apt-get install -y -qq --no-install-recommends \
  "$KERNEL" live-boot live-config live-config-systemd user-setup systemd-sysv dbus zstd $TARGET_GRUB \
  e2fsprogs iproute2 iputils-ping "${WANTED[@]}"

echo "==> PentOX"
"$HERE/make-debs.sh" "$OUT/packages" "$SUITE"
mkdir "$ROOT/tmp/debs" && cp "$OUT"/packages/*.deb "$ROOT/tmp/debs/"
in_root sh -c 'apt-get install -y -qq --no-install-recommends /tmp/debs/*.deb'
rm -r "$ROOT/tmp/debs"
in_root systemctl enable pentox-installer.service
in_root visudo -cq
echo '[ -r /usr/share/pentox/bashrc ] && . /usr/share/pentox/bashrc' >> "$ROOT/etc/skel/.bashrc"
printf '[[ -r /usr/share/pentox/zshrc ]] && source /usr/share/pentox/zshrc\n# Your own settings go below.\n' > "$ROOT/etc/skel/.zshrc"
sed -i 's|^#\?[[:space:]]*DSHELL=.*|DSHELL=/usr/bin/zsh|' "$ROOT/etc/adduser.conf"
echo 'LANG=C.UTF-8' > "$ROOT/etc/default/locale"
printf 'ACTIVE_CONSOLES="/dev/tty[1-6]"\nCHARMAP="UTF-8"\nCODESET="Lat15"\nFONTFACE="Terminus"\nFONTSIZE="10x20"\n' \
  > "$ROOT/etc/default/console-setup"
mkdir -p "$ROOT/etc/NetworkManager/conf.d"
printf '[main]\ndns=default\n\n[keyfile]\nunmanaged-devices=none\n\n[ifupdown]\nmanaged=true\n' \
  > "$ROOT/etc/NetworkManager/conf.d/10-globally-managed-devices.conf"   # manage wired cards and DNS
in_root dpkg-query -W > "$OUT/pentox-$ARCH-packages.txt"
in_root apt-get clean
rm -rf "$ROOT"/var/lib/apt/lists/* "$ROOT/usr/sbin/policy-rc.d" "$ROOT"/etc/ssh/ssh_host_*
: > "$ROOT/etc/resolv.conf"
: > "$ROOT/etc/machine-id"
unmount

echo "==> ISO"
cp "$(ls "$ROOT"/boot/vmlinuz-* | sort -V | tail -1)" "$ISO/live/vmlinuz"
cp "$(ls "$ROOT"/boot/initrd.img-* | sort -V | tail -1)" "$ISO/live/initrd.img"
mksquashfs "$ROOT" "$ISO/live/filesystem.squashfs" -comp "$COMPRESS" -noappend -quiet -no-progress
rm -rf --one-file-system "$ROOT"       # everything is in the image now; free the space
SERIAL=ttyS0; [ "$ARCH" = arm64 ] && SERIAL=ttyAMA0
OPTS="boot=live components username=pentox user-fullname=PentOX hostname=pentox"
cat > "$ISO/boot/grub/grub.cfg" <<G
search --no-floppy --set=root --file /live/filesystem.squashfs
set timeout=10
set default=0
set menu_color_normal=light-gray/black
set menu_color_highlight=black/cyan
if [ "\$grub_cpu" = i386 ]; then
  if cpuid -l; then true; else
    clear
    echo "PentOX needs a 64-bit computer, and this one is 32-bit."
    echo
    echo "In VirtualBox: switch the machine off, then set"
    echo "Settings > General > Version to Debian (64-bit)."
    echo
    echo "Press Enter to restart."
    read answer
    reboot
  fi
fi
menuentry "Try PentOX" {
  linux /live/vmlinuz $OPTS persistence quiet
  initrd /live/initrd.img
}
menuentry "Install PentOX" {
  linux /live/vmlinuz $OPTS quiet systemd.unit=multi-user.target pentox.install
  initrd /live/initrd.img
}
menuentry "Try PentOX, command line only" {
  linux /live/vmlinuz $OPTS persistence quiet systemd.unit=multi-user.target
  initrd /live/initrd.img
}
menuentry "Try PentOX (serial console, for troubleshooting)" {
  linux /live/vmlinuz $OPTS persistence console=tty0 console=$SERIAL,115200
  initrd /live/initrd.img
}
G
NAME=pentox-$ARCH.iso
grub-mkrescue -o "$OUT/$NAME" "$ISO" -- -volid PENTOX 2>"$WORK/grub.log" || { cat "$WORK/grub.log"; exit 1; }
(cd "$OUT" && sha256sum "$NAME" > "$NAME.sha256")
rm -rf --one-file-system "$WORK"
ls -lh "$OUT"
