"""Check how well this PentOX system is protected. It reads the real state and changes nothing."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from pentox import PentoxError, Workspace, guard_state, home

GOOD, WARN, BAD = "good", "warn", "bad"
SYSCTL = Path("/usr/lib/sysctl.d/99-zz-pentox.conf")


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def output(*command):
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=8, env={**os.environ, "LC_ALL": "C"})
        return done.stdout if done.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def live():
    return Path("/run/live/medium").exists()


def update_ready():
    """The newer PentOX version that apt already knows about, or ''."""
    found = {}
    for line in output("apt-cache", "policy", "pentox").splitlines():
        key, _, value = line.strip().partition(": ")
        found.setdefault(key, value.strip())
    new, old = found.get("Candidate", ""), found.get("Installed", "")
    return new if new and old and "(none)" not in (new, old) and new != old else ""


def check_disk():
    if live():
        return WARN, "You are on the live system", "Install PentOX with encryption: sudo pentox-install"
    source = output("findmnt", "-no", "SOURCE", "/").strip()
    if "crypt" in output("lsblk", "-sno", "TYPE", source).split():
        return GOOD, "Encrypted. Your data is unreadable when the computer is off", ""
    return BAD, "Not encrypted. Anyone with the disk can read client data", "Reinstall and choose encryption"


def check_incoming():
    rules = output("sudo", "-n", "/usr/sbin/nft", "list", "table", "inet", "pentox_in")
    if "policy drop" not in rules:
        return BAD, "Other machines can reach open ports on this one", "sudo systemctl restart pentox-firewall"
    if "elements = {" in rules:
        return WARN, "Blocked, except for ports that you opened", "See them: pentox-port"
    return GOOD, "Incoming connections are blocked", ""


def listening():
    """Programs' ports that accept connections from the network."""
    found = set()
    for kind, state in (("tcp", "0A"), ("tcp6", "0A"), ("udp", "07"), ("udp6", "07")):
        for line in read(f"/proc/net/{kind}").splitlines()[1:]:
            part = line.split()
            address, port = part[1].split(":")
            remote = part[2].split(":")[1]
            loopback = address.endswith("7F") and len(address) == 8 or address == "0" * 24 + "01000000"
            if part[3] == state and remote == "0000" and not loopback:
                found.add((kind.rstrip("6"), int(port, 16)))
    return sorted(found - {("udp", 68), ("udp", 546)})  # DHCP client


def check_ports():
    ports = listening()
    if not ports:
        return GOOD, "No program is waiting for connections from the network", ""
    return WARN, "Waiting for connections: " + ", ".join(f"{k} {p}" for k, p in ports[:6]), "See which: sudo ss -tulnp"


def check_guard():
    try:
        ws = Workspace.active()
    except PentoxError:
        return GOOD, "Not needed until you start an engagement", ""
    return {
        "on": (GOOD, "On. Only your scope is reachable", ""),
        "off": (WARN, "Off. Only the pentox command is checking your targets", "pentox guard on"),
        "outdated": (BAD, "Out of date. Your scope changed after it was turned on", "pentox guard on"),
    }.get(guard_state(ws), (WARN, "Its state could not be read", "pentox status"))


def check_apparmor():
    if read("/sys/module/apparmor/parameters/enabled") == "Y":
        return GOOD, "AppArmor limits what protected programs can touch", ""
    return BAD, "AppArmor is off", "sudo apt install apparmor, then restart"


def check_kernel():
    if not SYSCTL.exists():
        return BAD, "The protected settings are missing", "sudo apt install --reinstall pentox"
    wrong = []
    for line in SYSCTL.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and not line.startswith("#"):
            now = read("/proc/sys/" + key.strip().replace(".", "/"))
            if now and now.split() != value.split():
                wrong.append(key.strip())
    if wrong:
        return WARN, f"{len(wrong)} protected settings differ, such as {wrong[0]}", "sudo sysctl --system"
    return GOOD, "Protected settings are active", ""


def check_updates():
    if live():
        return WARN, "The live system does not update", "Install PentOX"
    if 'Unattended-Upgrade "1"' not in output("apt-config", "dump") or not shutil.which("unattended-upgrade"):
        return BAD, "Security fixes are not installed automatically", "sudo apt install unattended-upgrades"
    stamp = Path("/var/lib/apt/periodic/update-success-stamp")
    lists = Path("/var/lib/apt/lists/partial")
    when = max((p.stat().st_mtime for p in (stamp, lists) if p.exists()), default=0)
    days = int((time.time() - when) / 86400)
    if not any(Path("/var/lib/apt/lists").glob("*_Packages*")):
        return WARN, "Automatic, but the first update has not run yet", "pentox-update"
    new = update_ready()
    if new:
        return WARN, f"PentOX {new} is ready to install", "pentox-update"
    if days > 7:
        return WARN, f"Automatic, but the last check was {days} days ago", "pentox-update"
    return GOOD, "Security fixes install every day", ""


def check_lock():
    if not os.environ.get("DISPLAY"):
        return None
    if output("pgrep", "-u", str(os.getuid()), "-x", "light-locker"):
        return GOOD, "The screen locks when you leave it", ""
    return WARN, "The screen does not lock by itself", "Sign out and in again"


def check_secure_boot():
    if not Path("/sys/firmware/efi").exists():
        return WARN, "This computer started in the older BIOS mode", "Use UEFI mode if the computer offers it"
    for f in Path("/sys/firmware/efi/efivars").glob("SecureBoot-*"):
        try:
            if f.read_bytes()[-1:] == b"\x01":
                return GOOD, "Secure Boot is on", ""
        except OSError:
            pass
    return WARN, "Off. PentOX does not support it yet", ""


def check_home():
    loose = [p for p in (Path.home(), home()) if p.exists() and p.stat().st_mode & 0o077]
    if loose:
        return WARN, f"Other users of this computer can look into {loose[0]}", f"chmod 700 {loose[0]}"
    return GOOD, "Only you can open your files", ""


def check_password():
    if live():
        return BAD, "The live user's password is public", "Set your own: passwd"
    return None


CHECKS = [
    ("Disk", check_disk),
    ("Incoming connections", check_incoming),
    ("Open ports", check_ports),
    ("Scope guard", check_guard),
    ("Program limits", check_apparmor),
    ("Kernel", check_kernel),
    ("Updates", check_updates),
    ("Screen lock", check_lock),
    ("Secure Boot", check_secure_boot),
    ("Your files", check_home),
    ("Password", check_password),
]


def results():
    if not sys.platform.startswith("linux"):
        raise PentoxError("the security check is for the PentOX system")
    found = []
    for name, check in CHECKS:
        result = check()
        if result:
            found.append((name, *result))
    return found


def command(a):
    rows = results()
    colour = {GOOD: "32", WARN: "33", BAD: "31"} if sys.stdout.isatty() else {}
    word = {GOOD: "GOOD ", WARN: "CHECK", BAD: "FIX  "}
    for name, state, text, fix in rows:
        mark = f"\x1b[{colour[state]}m{word[state]}\x1b[0m" if colour else word[state]
        print(f"  {mark}  {name:<21} {text}")
        if fix:
            print(f"         {'':<21} -> {fix}")
    good = sum(r[1] == GOOD for r in rows)
    print(f"\n{good} of {len(rows)} good")
    return 1 if any(r[1] == BAD for r in rows) else 0
