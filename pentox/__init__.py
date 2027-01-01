#!/usr/bin/env python3
"""PentOX: engagement workspaces, scope guard, evidence log and reports.

Only test systems you own or have written permission to test.
"""

import argparse
import datetime as dt
import hashlib
import importlib
import ipaddress
import os
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

try:
    import pty
except ImportError:  # Windows
    pty = None

VERSION = "0.5.2"
SEVERITIES = ["critical", "high", "medium", "low", "info"]
STATUSES = ["open", "fixed", "accepted"]  # accepted: the client chose to live with the risk
# Words ending in these are treated as file names, not hosts. None is a real TLD.
FILE_EXTS = {
    "txt",
    "xml",
    "json",
    "csv",
    "log",
    "html",
    "nmap",
    "gnmap",
    "pcap",
    "lst",
    "cfg",
    "conf",
    "yaml",
    "yml",
    "php",
    "nse",
    "out",
    "db",
}
HOST_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$", re.I)
URL_RE = re.compile(r"[a-z][a-z0-9+.-]*://[^\s'\"<>]+", re.I)
IP4_RE = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2}|-\d{1,3}(?:\.\d{1,3}){0,3})?(?![\d.])")
OCTET_RE = re.compile(r"^[\d*,-]+(\.[\d*,-]+){3}$")
ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*\x07|[@-Z\\-_])")

SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE scope(id INTEGER PRIMARY KEY, value TEXT UNIQUE, excluded INTEGER);
CREATE TABLE runs(id INTEGER PRIMARY KEY, command TEXT, targets TEXT, started TEXT,
  ended TEXT, exit_code INTEGER, status TEXT, reason TEXT, file TEXT, sha256 TEXT);
CREATE TABLE notes(id INTEGER PRIMARY KEY, created TEXT, lesson INTEGER, text TEXT);
CREATE TABLE findings(id INTEGER PRIMARY KEY, created TEXT, title TEXT, severity TEXT,
  target TEXT, description TEXT, fix TEXT, run_id INTEGER);
"""


# Changes made since the first release, applied to older engagements when they are opened.
UPGRADES = [
    """
CREATE TABLE steps(mission TEXT, step TEXT, done TEXT, PRIMARY KEY(mission, step));
ALTER TABLE findings ADD COLUMN status TEXT NOT NULL DEFAULT 'open';
ALTER TABLE findings ADD COLUMN retested TEXT;
"""
]


class PentoxError(Exception):
    pass


def home():
    return Path(os.environ.get("PENTOX_HOME", Path.home() / "pentox"))


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- workspace


class Workspace:
    opened = []

    def __init__(self, path):
        self.path = path
        self.db = sqlite3.connect(str(path / "pentox.db"))
        self.db.row_factory = sqlite3.Row
        Workspace.opened.append(self.db)
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone():
            self.upgrade()

    def upgrade(self):
        done = self.db.execute("PRAGMA user_version").fetchone()[0]
        for n, script in enumerate(UPGRADES[done:], done + 1):
            self.db.executescript(f"BEGIN; {script} PRAGMA user_version={n}; COMMIT;")

    def close(self):
        if self.db in Workspace.opened:
            Workspace.opened.remove(self.db)
        self.db.close()

    @classmethod
    def create(cls, name, meta):
        check_name(name)
        path = home() / name
        if path.exists():
            raise PentoxError(f"'{name}' already exists")
        (path / "evidence").mkdir(parents=True)
        (path / "loot").mkdir()
        ws = cls(path)
        ws.db.executescript(SCHEMA)
        ws.upgrade()
        with ws.db:
            ws.db.executemany("INSERT INTO meta VALUES(?,?)", list(meta.items()) + [("name", name)])
        set_active(name)
        return ws

    @classmethod
    def active(cls):
        name = active_name()
        if not name or not (home() / name / "pentox.db").exists():
            raise PentoxError("no active engagement. Start with: pentox new my-lab")
        return cls(home() / name)

    def meta(self, key):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else ""

    def scope(self, excluded):
        return [
            r["value"]
            for r in self.db.execute("SELECT value FROM scope WHERE excluded=? ORDER BY id", (int(excluded),))
        ]


def check_name(name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name):
        raise PentoxError("names use lowercase letters, digits, - and _")
    if name == "closed":
        raise PentoxError("'closed' is reserved for archives")


def active_name():
    marker = home() / ".active"
    return marker.read_text().strip() if marker.exists() else ""


def set_active(name):
    (home() / ".active").write_text(name)


# -------------------------------------------------------------------- scope


def as_net(value):
    try:
        return ipaddress.ip_network(value, strict=False)
    except ValueError:
        return None


def normalise(value):
    """Return a canonical scope entry: a network, a host name or *.domain."""
    value = value.strip().lower().rstrip(".")
    net = as_net(value)
    if net:
        return str(net)
    if HOST_RE.match(value[2:] if value.startswith("*.") else value):
        return value
    raise PentoxError(f"'{value}' is not an IP, CIDR range or host name")


def friendly(value):
    """Show 10.0.0.5 rather than 10.0.0.5/32."""
    net = as_net(value)
    return str(net.network_address) if net and net.num_addresses == 1 else value


def resolve(host):
    try:
        return {ipaddress.ip_address(i[4][0].split("%")[0]) for i in socket.getaddrinfo(host, None)}
    except (socket.gaierror, UnicodeError):
        return set()


def host_matches(host, entries):
    for e in entries:
        if e == host or (e.startswith("*.") and host.endswith(e[1:])):
            return True
    return False


def nets(entries):
    return [n for n in map(as_net, entries) if n]


def within(net, allowed):
    """True if net is fully covered by the allowed networks, taken together."""
    same = [a for a in allowed if a.version == net.version]
    return any(net.subnet_of(a) for a in ipaddress.collapse_addresses(same))


def check_target(target, allow, deny, skipped=()):
    """Return None if the target may be tested, otherwise the reason it may not."""
    deny_nets, allow_nets, skip_nets = nets(deny), nets(allow), nets(skipped)
    net = as_net(target)
    if net:
        for d in deny_nets:
            if d.version == net.version and d.overlaps(net) and not within(d, skip_nets):
                return f"{target} touches excluded {d}"
        return None if within(net, allow_nets) else f"{target} is not in scope"

    host = target.lower().rstrip(".")
    if host_matches(host, deny):
        return f"{host} is excluded"
    ips = resolve(host)
    for ip in ips:
        if any(ip in d for d in deny_nets):
            return f"{host} resolves to excluded address {ip}"
    if host_matches(host, allow):
        return None
    if ips and all(any(ip in a for a in allow_nets) for ip in ips):
        return None
    return f"{host} is not in scope"


def expand_ip(text):
    """Turn '10.0.0.5', '10.0.0.0/24' or '10.0.0.1-50' into networks."""
    try:
        if "-" not in text:
            return [str(ipaddress.ip_network(text, strict=False))]
        start, end = text.split("-")
        if "." not in end:
            end = start.rsplit(".", 1)[0] + "." + end
        return [
            str(n) for n in ipaddress.summarize_address_range(ipaddress.ip_address(start), ipaddress.ip_address(end))
        ]
    except (ValueError, TypeError):
        raise PentoxError(f"cannot read target '{text}'. Use an IP or CIDR range") from None


def targets_in(word):
    """Best-effort list of network targets mentioned in one command word."""
    found = []
    for url in URL_RE.findall(word):
        try:
            host = urlsplit(url).hostname
        except ValueError:
            host = None
        if not host:
            if url.lower().startswith("file:"):
                continue
            raise PentoxError(f"cannot read the host in '{url}'")
        found += expand_ip(host) if IP4_RE.fullmatch(host) else [host]
    rest = URL_RE.sub(" ", word)
    if re.match(r"[A-Za-z]:[\\/]", rest):
        return found  # a Windows path such as C:\\tools\\list.txt
    for piece in re.split(r"[\s=@\"'()<>|;&\\]+", rest):
        if OCTET_RE.match(piece) and not IP4_RE.fullmatch(piece):
            raise PentoxError(f"cannot read target '{piece}'. Use an IP or CIDR range")
        ips = IP4_RE.findall(piece)
        if ips:
            for ip in ips:
                found += expand_ip(ip)
            continue
        if piece.count(":") >= 2 and as_net(piece.strip("[]")):
            found.append(str(as_net(piece.strip("[]"))))
            continue
        for part in piece.split(","):
            if part.startswith(("/", "./", "../", "~")) and not part.startswith("//"):
                continue  # a file path
            host = part.lstrip("/").split("/")[0].split(":")[0].rstrip(".")
            if HOST_RE.match(host) and host.rsplit(".", 1)[1].lower() not in FILE_EXTS:
                found.append(host.lower())
    return found


def extract_targets(command):
    """Return (targets, addresses the command itself skips through --exclude)."""
    targets, skipped = [], []
    words = iter(command[1:])
    for word in words:
        if word == "--exclude" or word.startswith("--exclude="):
            skipped += targets_in(word.partition("=")[2] if "=" in word else next(words, ""))
        elif word in ("-iL", "--target-file"):
            name = next(words, "")
            try:
                for line in Path(name).read_text(encoding="utf-8-sig").splitlines():
                    line = line.split("#")[0].strip()
                    if line:
                        hit = targets_in(line)
                        if not hit:
                            raise PentoxError(f"cannot read target '{line}' in {name}")
                        targets += hit
            except OSError as e:
                raise PentoxError(f"cannot read target file: {e}") from None
        else:
            targets += targets_in(word)
    return list(dict.fromkeys(targets)), skipped


def gate(ws, targets, skipped=()):
    """Every rule a command must pass before it runs. Returns a reason or None."""
    until = ws.meta("until")
    if until and dt.date.today() > dt.date.fromisoformat(until):
        return f"the testing window ended on {until}"
    allow, deny = ws.scope(False), ws.scope(True)
    for t in targets:
        reason = check_target(t, allow, deny, skipped)
        if reason:
            return reason
    return None


# ----------------------------------------------------------------- firewall


def nft_rules(ws, extra=()):
    allow = nets(ws.scope(False)) + nets(extra)
    deny = nets(ws.scope(True))
    for host in [h for h in ws.scope(False) if not as_net(h)]:
        if host.startswith("*."):
            print(f"warning: {host} cannot be a firewall rule; add its hosts or IPs", file=sys.stderr)
            continue
        ips = resolve(host)
        if not ips:
            print(f"warning: {host} did not resolve, so it stays blocked", file=sys.stderr)
        allow += [ipaddress.ip_network(ip) for ip in ips]
    for host in [h for h in ws.scope(True) if not as_net(h) and not h.startswith("*.")]:
        deny += [ipaddress.ip_network(ip) for ip in resolve(host)]
    dns = []
    try:
        for line in Path("/etc/resolv.conf").read_text().splitlines():
            parts = line.split()
            if len(parts) > 1 and parts[0] == "nameserver" and as_net(parts[1].split("%")[0]):
                dns.append(as_net(parts[1].split("%")[0]))
    except OSError:
        pass

    def match(items, tail):
        out = []
        for version, family in ((4, "ip"), (6, "ip6")):
            group = [str(n) for n in ipaddress.collapse_addresses([i for i in items if i.version == version])]
            if group:
                out.append(f"    {family} daddr {{ {', '.join(group)} }} {tail}")
        return out

    body = ['    oifname "lo" accept'] + match(deny, "counter drop")
    body += [
        "    ct state established,related accept",
        "    meta l4proto ipv6-icmp icmpv6 type { nd-neighbor-solicit, nd-neighbor-advert, nd-router-solicit } accept",
        "    udp dport 67 accept",
    ]
    body += match(dns, "meta l4proto { tcp, udp } th dport 53 accept") + match(allow, "accept")
    body += ["    counter drop"]
    chains = "\n".join(
        f"  chain {hook} {{\n    type filter hook {hook} priority 0; policy drop;\n" + "\n".join(body) + "\n  }"
        for hook in ("output", "forward")
    )
    # Declare, delete, recreate: replaces our table in one atomic step.
    return f'table inet pentox\ndelete table inet pentox\ntable inet pentox {{\n  comment "{guard_tag(ws)}"\n{chains}\n}}\n'


def guard_tag(ws):
    """Identify the engagement and scope that a set of firewall rules was made from."""
    scope = "\n".join(sorted(ws.scope(False)) + ["--"] + sorted(ws.scope(True)))
    return f"{ws.meta('name')} {hashlib.sha256(scope.encode()).hexdigest()[:12]}"


def guard_state(ws):
    """Return 'on', 'off', 'outdated' or 'unknown', as read from the firewall itself."""
    if not sys.platform.startswith("linux") or not shutil.which("nft"):
        return "unknown"
    cmd = ([] if os.geteuid() == 0 else ["sudo", "-n"]) + [shutil.which("nft"), "list", "table", "inet", "pentox"]
    try:
        got = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if got.returncode:
        return "off" if "No such file" in got.stderr else "unknown"
    return "on" if f'comment "{guard_tag(ws)}"' in got.stdout else "outdated"


def nft(args, rules=None):
    if not sys.platform.startswith("linux") or not shutil.which("nft"):
        raise PentoxError("the firewall needs Linux with nftables installed")
    cmd = ([] if os.geteuid() == 0 else ["sudo"]) + ["nft"] + args
    if subprocess.run(cmd, input=rules, text=True).returncode:
        raise PentoxError("nft failed; the firewall was not changed")


# ----------------------------------------------------------------- commands


def cmd_new(a):
    meta = {"mode": "pro" if a.pro else "lab", "created": now()}
    if a.pro:
        missing = [f for f in ("client", "auth", "until") if not getattr(a, f)]
        if missing:
            raise PentoxError("pro mode also needs " + ", ".join("--" + m for m in missing))
    if a.until:
        try:
            a.until = dt.date.fromisoformat(a.until).isoformat()
        except ValueError:
            raise PentoxError("--until must look like 2027-01-31") from None
    meta.update(client=a.client or "", auth=a.auth or "", until=a.until or "")
    ws = Workspace.create(a.name, meta)
    print(f"Created {meta['mode']} engagement '{a.name}' in {ws.path}")
    print("Next: pentox scope add <ip, range or host>")


def cmd_list(a):
    active = active_name()
    for db in sorted(home().glob("*/pentox.db")):
        ws = Workspace(db.parent)
        print(f"{'*' if db.parent.name == active else ' '} {db.parent.name}  ({ws.meta('mode')})")


def cmd_use(a):
    check_name(a.name)
    if not (home() / a.name / "pentox.db").exists():
        raise PentoxError(f"no engagement called '{a.name}'")
    set_active(a.name)
    print(f"Now using {a.name}")


def cmd_status(a):
    ws = Workspace.active()
    print(f"{ws.meta('name')} ({ws.meta('mode')})  {ws.path}")
    for label, key in (("Client", "client"), ("Authorisation", "auth"), ("Valid until", "until")):
        if ws.meta(key):
            print(f"{label}: {ws.meta(key)}")
    print("In scope: " + (", ".join(ws.scope(False)) or "nothing yet"))
    print("Excluded: " + (", ".join(ws.scope(True)) or "nothing"))
    state = guard_state(ws)
    print(
        "Firewall guard: "
        + {"outdated": "OUT OF DATE, run: pentox guard on", "unknown": "not available"}.get(state, state)
    )
    for table in ("runs", "notes", "findings"):
        print(f"{table.capitalize()}: {ws.db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]}")


def cmd_scope(a):
    ws = Workspace.active()
    if a.action == "list":
        for r in ws.db.execute("SELECT * FROM scope ORDER BY excluded, id"):
            print(("exclude  " if r["excluded"] else "allow    ") + r["value"])
        return
    if not a.values:
        raise PentoxError(f"scope {a.action} needs at least one value")
    values = [normalise(v) for v in a.values]
    if a.action == "check":
        bad = 0
        for v in values:
            reason = gate(ws, [v])
            bad += bool(reason)
            print(f"{'BLOCKED' if reason else 'OK':8}{reason or v}")
        return 1 if bad else 0
    if a.action == "add" and ws.meta("mode") == "lab":
        for v in values:
            net = as_net(v)
            if net and not (net.is_private or net.is_loopback):
                raise PentoxError(
                    f"{v} is a public address. Lab mode is for private ranges; "
                    "use a --pro engagement for authorised public targets"
                )
            if net is None and not v.startswith("*."):
                public = [str(ip) for ip in resolve(v) if not ip.is_private]
                if public:
                    raise PentoxError(f"{v} resolves to public address {public[0]}; use a --pro engagement")
    with ws.db:
        for v in values:
            if a.action == "remove":
                if not ws.db.execute("DELETE FROM scope WHERE value=?", (v,)).rowcount:
                    raise PentoxError(f"{v} is not in the scope list")
            else:
                ws.db.execute(
                    "INSERT OR REPLACE INTO scope(value, excluded) VALUES(?,?)", (v, int(a.action == "exclude"))
                )
    done = {"add": "Added", "exclude": "Excluded", "remove": "Removed"}[a.action]
    print(f"{done}: {', '.join(values)}")


def execute(command, path):
    """Run a command, showing its output live and saving a copy to path."""
    with open(path, "wb") as log:
        if pty and sys.stdin.isatty() and sys.stdout.isatty():

            def read(fd):
                data = os.read(fd, 4096)
                log.write(data)
                return data

            return os.waitstatus_to_exitcode(pty.spawn(command, read))
        with subprocess.Popen(
            [shutil.which(command[0])] + command[1:], stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        ) as p:
            for chunk in iter(lambda: p.stdout.read1(4096), b""):
                log.write(chunk)
                sys.stdout.buffer.write(chunk)
                sys.stdout.flush()
        return p.returncode


def cmd_run(a):
    ws = Workspace.active()
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not command:
        raise PentoxError("nothing to run. Example: pentox run nmap -sV 10.10.10.5")
    if not shutil.which(command[0]):
        raise PentoxError(f"{command[0]} is not installed")
    skipped, reason, targets = [], None, []
    try:
        targets, skipped = extract_targets(command)
        ignore = {normalise(i) for i in a.ignore}
        targets = [t for t in targets if t not in ignore and normalise(t) not in ignore]
        targets += [normalise(t) for t in a.target if normalise(t) not in targets]
        if not targets and not a.local:
            reason = "no target found. Name it with --target, or use --local if nothing is contacted"
        else:
            reason = gate(ws, targets, skipped)
    except PentoxError as e:
        reason = str(e)
    line = " ".join(shlex.quote(c) for c in command)
    if a.ignore:
        line += f"  # ignored: {', '.join(a.ignore)}"
    with ws.db:
        rid = ws.db.execute(
            "INSERT INTO runs(command, targets, started, status, reason) VALUES(?,?,?,?,?)",
            (line, ", ".join(targets), now(), "blocked" if reason else "running", reason),
        ).lastrowid
    if reason:
        print(f"BLOCKED: {reason}", file=sys.stderr)
        return 3
    name = command[1] if command[0] == "sudo" and len(command) > 1 else command[0]
    tool = re.sub(r"[^A-Za-z0-9_-]", "_", Path(name).stem)
    path = ws.path / "evidence" / f"{rid:04d}-{tool}.log"
    code, status = None, "interrupted"
    try:
        code = execute(command, path)
        status = "done"
    except KeyboardInterrupt:
        pass
    finally:
        digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        with ws.db:
            ws.db.execute(
                "UPDATE runs SET ended=?, exit_code=?, status=?, file=?, sha256=? WHERE id=?",
                (now(), code, status, f"evidence/{path.name}", digest, rid),
            )
    print(f"[pentox] run {rid} saved to {path}", file=sys.stderr)
    return 130 if code is None else code if code >= 0 else 128 - code


def cmd_log(a):
    for r in Workspace.active().db.execute("SELECT * FROM runs ORDER BY id"):
        print(f"{r['id']:>4}  {r['started']}  {r['status']:<11} {r['command']}")
        if r["reason"]:
            print(f"      {r['reason']}")


def cmd_verify(a):
    ws, bad, count = Workspace.active(), 0, 0
    for r in ws.db.execute("SELECT * FROM runs WHERE sha256 IS NOT NULL"):
        count += 1
        path = ws.path / r["file"]
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != r["sha256"]:
            bad += 1
            print(f"CHANGED or missing: {r['file']}")
    print(f"{count - bad} of {count} evidence files intact")
    return 1 if bad else 0


def cmd_note(a):
    ws = Workspace.active()
    with ws.db:
        ws.db.execute(
            "INSERT INTO notes(created, lesson, text) VALUES(?,?,?)", (now(), int(a.lesson), " ".join(a.text))
        )
    print("Lesson saved" if a.lesson else "Note saved")


def cmd_finding(a):
    ws = Workspace.active()
    if a.run and not ws.db.execute("SELECT 1 FROM runs WHERE id=? AND status!='blocked'", (a.run,)).fetchone():
        raise PentoxError(f"there is no completed run {a.run}")
    with ws.db:
        fid = ws.db.execute(
            "INSERT INTO findings(created,title,severity,target,description,fix,run_id) VALUES(?,?,?,?,?,?,?)",
            (now(), a.title, a.severity, a.target, a.desc, a.fix, a.run),
        ).lastrowid
    print(f"Finding {fid} saved")


def findings(ws):
    """Findings, most serious first."""
    return sorted(ws.db.execute("SELECT * FROM findings"), key=lambda f: (SEVERITIES.index(f["severity"]), f["id"]))


def cmd_findings(a):
    rows = findings(Workspace.active())
    for f in rows:
        proof = f"run {f['run_id']}" if f["run_id"] else "no evidence"
        print(
            f"{f['id']:>4}  {f['severity']:<9} {f['status']:<9} {f['title']}  ({f['target'] or 'no target'}, {proof})"
        )
    if not rows:
        print("No findings yet")


def cmd_edit(a):
    ws = Workspace.active()
    if not ws.db.execute("SELECT 1 FROM findings WHERE id=?", (a.id,)).fetchone():
        raise PentoxError(f"there is no finding {a.id}")
    if a.delete:
        with ws.db:
            ws.db.execute("DELETE FROM findings WHERE id=?", (a.id,))
        print(f"Finding {a.id} deleted")
        return
    new = {
        "title": a.title,
        "severity": a.severity,
        "target": a.target,
        "description": a.desc,
        "fix": a.fix,
        "run_id": a.run,
        "status": a.status,
    }
    new = {k: v for k, v in new.items() if v is not None}
    if not new:
        raise PentoxError("say what to change, for example --status fixed")
    if new.get("title") == "":
        raise PentoxError("a finding needs a title")
    if a.run == 0:
        new["run_id"] = None
    elif a.run and not ws.db.execute("SELECT 1 FROM runs WHERE id=? AND status!='blocked'", (a.run,)).fetchone():
        raise PentoxError(f"there is no completed run {a.run}")
    if a.status:
        new["retested"] = None if a.status == "open" else now()
    with ws.db:
        ws.db.execute(f"UPDATE findings SET {', '.join(k + '=?' for k in new)} WHERE id=?", (*new.values(), a.id))
    print(f"Finding {a.id} updated")


def excerpt(ws, run, limit, keep_secrets=False):
    """The start of a run's saved output, ready for a report: (text, kinds of secret hidden)."""
    path = ws.path / (run["file"] or "")
    text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else "(evidence file missing)"
    text = ANSI_RE.sub("", text).replace("\r\n", "\n").strip()
    text = "$ " + run["command"] + "\n" + text
    hidden = []
    if not keep_secrets:
        from pentox.redact import hide

        text, hidden = hide(text)
    lines = text.splitlines()
    if len(lines) > limit:
        lines = lines[:limit] + [f"... {len(lines) - limit} more lines in {run['file']}"]
    return "\n".join(lines), hidden


def fence(text):
    ticks = max([2] + [len(t) for t in re.findall(r"`+", text)]) + 1
    return f"{'`' * ticks}text\n{text}\n{'`' * ticks}"


def cmd_report(a):
    from pentox.redact import hide

    ws = Workspace.active()
    pro = ws.meta("mode") == "pro"
    out = [
        f"# {'Penetration Test Report' if pro else 'Lab Write-up'}: {ws.meta('client') or ws.meta('name')}",
        "",
        "DRAFT. Review every finding before sharing.",
        "",
    ]
    if pro:
        out += [f"- Authorisation: {ws.meta('auth')}", f"- Testing window ends: {ws.meta('until')}", ""]
    rows = findings(ws)
    out += ["## Summary", "", "| Severity | Findings |", "|---|---|"]
    out += [f"| {s.capitalize()} | {sum(f['severity'] == s for f in rows)} |" for s in SEVERITIES]
    out += ["", "## Scope", ""] + [f"- In scope: `{s}`" for s in ws.scope(False)]
    out += [f"- Excluded: `{s}`" for s in ws.scope(True)] + ["", "## Findings", ""]
    for n, f in enumerate(rows, 1):
        out += [
            f"### {n}. {f['title']} ({f['severity'].capitalize()})",
            "",
            f"**Affected:** {f['target'] or 'TODO'}",
            "",
            f["description"] or "TODO: describe the issue and its impact.",
            "",
            f"**Fix:** {f['fix'] or 'TODO'}",
            "",
        ]
        r = f["run_id"] and ws.db.execute("SELECT * FROM runs WHERE id=?", (f["run_id"],)).fetchone()
        if r and r["file"]:
            text, _ = excerpt(ws, r, 40, a.keep_secrets)
            out += [f"**Evidence** (run {r['id']}, SHA-256 `{r['sha256']}`)", "", fence(text), ""]
    if not rows:
        out += ["None recorded.", ""]
    notes = list(ws.db.execute("SELECT * FROM notes WHERE lesson=1 ORDER BY id"))
    if notes and not pro:
        out += ["## What I learned", ""] + [f"- {n['text']}" for n in notes] + [""]
    out += ["## Activity log", "", "| Run | Started (UTC) | Result | Command |", "|---|---|---|---|"]
    for r in ws.db.execute("SELECT * FROM runs WHERE status!='blocked' ORDER BY id"):
        shown = (
            (r["command"] if a.keep_secrets else hide(r["command"])[0])
            .replace("|", "\\|")
            .replace("\n", " ")
            .replace("`", "'")
        )
        out.append(f"| {r['id']} | {r['started']} | {r['status']} | `{shown}` |")
    path = ws.path / "report.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Report written to {path}")


def cmd_guard(a):
    if a.action == "off":
        nft(["delete", "table", "inet", "pentox"])
        print("Firewall guard is off")
        return
    ws = Workspace.active()
    extra = [normalise(x) for x in a.allow]
    if any(as_net(x) is None for x in extra):
        raise PentoxError("--allow takes an IP or range")
    rules = nft_rules(ws, extra)
    if a.action == "show":
        print(rules, end="")
        return
    if not ws.scope(False):
        raise PentoxError("add something to the scope first")
    nft(["-f", "-"], rules)
    print("Firewall guard is on: only in-scope addresses and DNS are reachable. Undo with: pentox guard off")


def cmd_panel(a):
    """Status text for the desktop's top bar (XFCE generic monitor format)."""
    try:
        ws = Workspace.active()
    except PentoxError:
        print("<txt> No engagement </txt><tool>Start one with: pentox new my-lab</tool>")
        return
    state, until = guard_state(ws), ws.meta("until")
    label, colour = {
        "on": ("firewall on", "#4ade80"),
        "off": ("firewall off", "#fbbf24"),
        "outdated": ("firewall OUT OF DATE", "#f87171"),
    }.get(state, ("firewall ?", "#fbbf24"))
    if until and dt.date.today() > dt.date.fromisoformat(until):
        label, colour = "testing window ENDED", "#f87171"
    print(f"<txt> {ws.meta('name')} ({ws.meta('mode')}) <span foreground='{colour}'>{label}</span> </txt>")
    print("<tool>In scope: " + (", ".join(ws.scope(False)) or "nothing yet") + "</tool>")
    print("<txtclick>xfce4-terminal --hold -x pentox status</txtclick>")


def later(module, function):
    """Load a module only when its command is used, which keeps the others fast."""
    return lambda a: getattr(importlib.import_module(f"pentox.{module}"), function)(a)


def parser():
    p = argparse.ArgumentParser(
        prog="pentox",
        description="Pentest engagements with a scope guard.",
        epilog="Only test systems you own or have written permission to test.",
    )
    p.add_argument("--version", action="version", version=VERSION)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, text):
        s = sub.add_parser(name, help=text, description=text)
        s.set_defaults(fn=fn)
        return s

    s = add("new", cmd_new, "start an engagement")
    s.add_argument("name")
    s.add_argument("--pro", action="store_true", help="client work; needs --client, --auth and --until")
    s.add_argument("--client")
    s.add_argument("--auth", help="reference of the signed authorisation")
    s.add_argument("--until", help="last day of testing, YYYY-MM-DD")
    add("list", cmd_list, "list engagements")
    add("use", cmd_use, "switch engagement").add_argument("name")
    add("status", cmd_status, "show the active engagement")
    s = add("scope", cmd_scope, "manage what may be tested")
    s.add_argument("action", choices=["add", "exclude", "remove", "list", "check"])
    s.add_argument("values", nargs="*")
    s = add("run", cmd_run, "run a tool if its targets are in scope, and record it")
    s.add_argument("--target", action="append", default=[], help="name a target pentox cannot detect")
    s.add_argument("--ignore", action="append", default=[], help="value that is not a target, such as your own IP")
    s.add_argument("--local", action="store_true", help="the command contacts nothing")
    s.add_argument("command", nargs=argparse.REMAINDER)
    add("log", cmd_log, "show every run, including blocked ones")
    add("verify", cmd_verify, "check that evidence files are unchanged")
    s = add("note", cmd_note, "save a note")
    s.add_argument("--lesson", action="store_true", help="include it under 'What I learned'")
    s.add_argument("text", nargs="+")
    s = add("finding", cmd_finding, "record a finding")
    s.add_argument("title")
    s.add_argument("-s", "--severity", choices=SEVERITIES, required=True)
    s.add_argument("--target")
    s.add_argument("--desc")
    s.add_argument("--fix")
    s.add_argument("--run", type=int, help="run number that proves it")
    add("findings", cmd_findings, "list findings, most serious first")
    s = add("edit", cmd_edit, "change a finding, for example after a retest")
    s.add_argument("id", type=int)
    s.add_argument("--title")
    s.add_argument("-s", "--severity", choices=SEVERITIES)
    s.add_argument("--target")
    s.add_argument("--desc")
    s.add_argument("--fix")
    s.add_argument("--run", type=int, help="run number that proves it; 0 for none")
    s.add_argument("--status", choices=STATUSES)
    s.add_argument("--delete", action="store_true")
    s = add("report", cmd_report, "write a quick report.md")
    s.add_argument("--keep-secrets", action="store_true", help="do not hide passwords found in evidence")
    s = add("office", later("office", "command"), "make a Word report, Excel sheet or PowerPoint slides")
    s.add_argument("what", choices=["check", "report", "sheet", "slides"])
    s.add_argument("--pdf", action="store_true", help="also save the report as PDF")
    s.add_argument("--anyway", action="store_true", help="export even if the check finds a serious problem")
    s.add_argument("--keep-secrets", action="store_true", help="do not hide passwords found in evidence")
    s = add("mission", later("missions", "command"), "follow a guided mission")
    s.add_argument("name", nargs="?", help="mission name, or 'add'")
    s.add_argument("action", nargs="?", help="done, undo, or the file to add")
    s.add_argument("step", nargs="?", type=int)
    s = add("close", later("archive", "close_command"), "lock an engagement in an encrypted archive")
    s.add_argument("name", nargs="?")
    add("reopen", later("archive", "reopen_command"), "open an encrypted archive").add_argument("file")
    add("home", later("terminal", "home_command"), "full-screen home for the command line")
    add("hello", later("terminal", "hello_command"), "welcome screen with the state of this machine")
    s = add("line", later("terminal", "line_command"), "one-line status for prompts")
    s.add_argument("--tmux", action="store_true", help="add colours for tmux")
    add("security", later("security", "command"), "check how well this system is protected")
    add("panel", cmd_panel, "status text for the desktop panel")
    s = add("guard", cmd_guard, "enforce scope with the Linux firewall")
    s.add_argument("action", choices=["show", "on", "off"])
    s.add_argument("--allow", action="append", default=[], help="extra IP to permit, such as your VPN server")
    return p


def main(argv=None):
    os.umask(0o077)  # engagement data is private to the user
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # Windows cannot write every character to a file or a pipe
            stream.reconfigure(errors="replace")
    a = parser().parse_args(argv)
    try:
        home().mkdir(parents=True, exist_ok=True)
        return a.fn(a) or 0
    except PentoxError as e:
        print(f"pentox: {e}", file=sys.stderr)
        return 2
    except BrokenPipeError:  # the reader, such as head, had enough
        sys.stdout = None
        return 0
    finally:
        while Workspace.opened:
            Workspace.opened.pop().close()


if __name__ == "__main__":
    sys.exit(main())
