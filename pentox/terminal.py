"""The welcome screen, the status line, and a full-screen Home for the command line."""

import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

from pentox import VERSION, PentoxError, Workspace, active_name, dt, findings, friendly, guard_state, home, missions
from pentox.security import update_ready

try:
    import curses
except ImportError:  # Windows
    curses = None

LOGO = ["█▀█ █▀▀ █▄ █ ▀█▀ █▀█ ▀▄▀", "█▀▀ ██▄ █ ▀█  █  █▄█ █ █"]

HINTS = {
    "system": (
        ("home", "full screen"),
        ("deck", "split screen"),
        ("keys", "shortcuts"),
        ("pentox-update", "update"),
    ),
    "app": (("pentox status", "scope and progress"), ("pentox mission", "guided work"), ("pentox -h", "everything")),
}


def logo():
    """The plain console font has no half blocks, so draw each half as a full line there."""
    if os.environ.get("TERM") != "linux" and not os.environ.get("PENTOX_CONSOLE"):
        return LOGO
    return ["".join("█" if c in half else " " for c in row) for row in LOGO for half in ("▀█", "▄█")]


def status():
    """(engagement, mode, firewall words, state) or None."""
    try:
        ws = Workspace.active()
    except PentoxError:
        return None
    state, until = guard_state(ws), ws.meta("until")
    words = {"on": "firewall on", "off": "firewall off", "outdated": "firewall OUT OF DATE"}.get(state, "firewall ?")
    if until and dt.date.today() > dt.date.fromisoformat(until):
        words, state = "testing window ENDED", "outdated"
    return ws.meta("name"), ws.meta("mode"), words, state


def line_command(a):
    s = status()
    if not s:
        print("" if a.tmux else "||")
        return
    if a.tmux:
        colour = {"on": "#4ade80", "outdated": "#f98080"}.get(s[3], "#fbbf24")
        print(f"#[fg=#2dd4bf]{s[0]} #[fg={colour}]{s[2]}")
    else:
        print("|".join(s[:3]))


def read(path):
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def machine():
    """Facts about this machine. Windows and macOS do not offer them all without extra software."""
    system = {"Darwin": "macOS"}.get(platform.system(), platform.system())
    release = platform.mac_ver()[0] if system == "macOS" else platform.release().split("-")[0]
    disk = shutil.disk_usage(Path.home().anchor)
    out = [
        ("System", f"PentOX {VERSION}, {system} {release}"),
        ("Disk", f"{disk.free / 1e9:.0f} GB free of {disk.total / 1e9:.0f}"),
    ]
    if system != "Linux":
        return out
    memory = {k: int(v.split()[0]) for k, v in (x.split(":") for x in read("/proc/meminfo").splitlines() if "kB" in x)}
    used = (memory.get("MemTotal", 0) - memory.get("MemAvailable", 0)) / 1048576
    up = int(float((read("/proc/uptime") or "0").split()[0]))
    address = ""
    if shutil.which("ip"):
        found = subprocess.run(
            ["ip", "-br", "-4", "addr", "show", "scope", "global"], capture_output=True, text=True
        ).stdout
        address = ", ".join(
            f"{x.split()[2].split('/')[0]} ({x.split()[0]})" for x in found.splitlines() if len(x.split()) > 2
        )
    return out + [
        ("Memory", f"{used:.1f} of {memory.get('MemTotal', 0) / 1048576:.1f} GB"),
        ("Up for", f"{up // 3600} h {up % 3600 // 60} min"),
        ("Address", address or "Not connected"),
    ]


def hello_command(a):
    tty = sys.stdout.isatty()
    c = (lambda code, text: f"\x1b[{code}m{text}\x1b[0m") if tty else (lambda code, text: text)
    print()
    for row in logo():
        print("  " + c("1;36", row))
    print("  " + c("90", "Scope first. Prove everything.") + "\n")
    for key, value in machine():
        print(f"  {c('36', f'{key:<12}')}{value}")
    s = status()
    if s:
        colour = {"on": "32", "outdated": "31"}.get(s[3], "33")
        print(f"  {c('36', 'Engagement  ')}{s[0]} ({s[1]}), {c(colour, s[2])}")
    else:
        print(f"  {c('36', 'Engagement  ')}None yet. Start one: {c('1', 'pentox new my-lab')}")
    new = update_ready()
    if new:
        print(f"  {c('36', 'Update      ')}{c('32', f'PentOX {new} is ready')}: {c('1', 'pentox-update')}")
    print(
        "\n  "
        + "   ".join(f"{c('1;36', k)} {v}" for k, v in HINTS["system" if shutil.which("pentox-update") else "app"])
        + "\n"
    )


# ------------------------------------------------------------- full screen


class Screen:
    PAGES = ["Overview", "Scope", "Missions", "Findings", "Documents", "Engagements", "Security"]

    def __init__(self, window):
        self.w = window
        self.page, self.row, self.top, self.mission, self.note = 0, 0, 0, None, ""
        self.security = self.update = None
        curses.curs_set(0)
        curses.use_default_colors()
        accent = 43 if curses.COLORS >= 256 else curses.COLOR_CYAN
        for n, colour in enumerate((accent, curses.COLOR_GREEN, curses.COLOR_YELLOW, curses.COLOR_RED), 1):
            curses.init_pair(n, colour, -1)
        curses.init_pair(
            5, 255 if curses.COLORS >= 256 else curses.COLOR_WHITE, 23 if curses.COLORS >= 256 else curses.COLOR_BLUE
        )
        self.accent, self.good, self.warn, self.bad = (curses.color_pair(n) for n in (1, 2, 3, 4))
        self.soft = curses.A_DIM
        self.w.timeout(5000)
        self.load()

    def load(self):
        while Workspace.opened:
            Workspace.opened.pop().close()
        try:
            self.ws = Workspace.active()
        except PentoxError:
            self.ws = None

    def put(self, y, x, text, style=0):
        h, w = self.w.getmaxyx()
        if 0 <= y < h and x < w - 1:
            try:
                self.w.addnstr(y, x, text, w - x - 1, style)
            except curses.error:
                pass

    # Each page returns rows: (text, style, action or None). Rows with an action can be selected.
    def rows(self):
        name = self.PAGES[self.page]
        if not self.ws and name not in ("Overview", "Engagements", "Security"):
            return [("Start an engagement first.", self.warn, None), ("", 0, None), ("New engagement", 0, self.new)]
        return getattr(self, name.lower())()

    def overview(self):
        ws, out = self.ws, []
        if Path("/run/live/medium").exists():
            out += [
                ("You are trying PentOX. Files are lost at shutdown.", self.warn, None),
                ("Install PentOX", 0, lambda: self.shell("sudo pentox-install")),
                ("", 0, None),
            ]
        if self.update is None:
            self.update = update_ready()
        if self.update:
            out += [(f"Install PentOX {self.update}", self.good, lambda: self.shell("pentox-update")), ("", 0, None)]
        if not ws:
            return out + [
                ("Welcome. An engagement keeps the scope, evidence and findings of one job together.", 0, None),
                ("", 0, None),
                ("New engagement", 0, self.new),
            ]
        s = status()
        count = lambda sql: ws.db.execute(sql).fetchone()[0]
        runs = count("SELECT count(*) FROM runs WHERE status!='blocked'")
        found = count("SELECT count(*) FROM findings WHERE status='open'")
        kind = f"Client work for {ws.meta('client')}, until {ws.meta('until')}" if ws.meta("mode") == "pro" else "Lab"
        out += [
            (ws.meta("name"), curses.A_BOLD, None),
            (kind, self.soft, None),
            ("", 0, None),
            (f"{s[2].capitalize()}", {"on": self.good, "outdated": self.bad}.get(s[3], self.warn), None),
            (f"{len(ws.scope(False))} in scope    {runs} tests run    {found} open findings", 0, None),
            ("", 0, None),
            ("Next step", self.accent | curses.A_BOLD, None),
        ]
        if not ws.scope(False):
            out.append(("Set your scope", 0, lambda: self.go(1)))
        elif s[3] != "on":
            out.append(("Turn on the firewall guard", 0, lambda: self.shell("pentox guard on")))
        if ws.scope(False):
            out.append(("Follow a mission", 0, lambda: self.go(2)))
        if found:
            out.append(("Make your documents", 0, lambda: self.go(4)))
        recent = list(ws.db.execute("SELECT command, status FROM runs ORDER BY id DESC LIMIT 5"))
        if recent:
            from pentox.redact import hide

            out += [("", 0, None), ("Latest tests", self.accent | curses.A_BOLD, None)]
            out += [
                (f"{r['status']:<12}{hide(r['command'])[0]}", self.bad if r["status"] == "blocked" else 0, None)
                for r in recent
            ]
        return out

    def scope(self):
        out = [
            ("Add a machine you may test", 0, lambda: self.fill("pentox scope add ")),
            ("Add one you must never touch", 0, lambda: self.fill("pentox scope exclude ")),
            ("", 0, None),
        ]
        for excluded, title in ((False, "Allowed"), (True, "Never touch")):
            out.append((title, self.accent | curses.A_BOLD, None))
            entries = self.ws.scope(excluded)
            out += [
                (f"{friendly(e)}    (Enter to remove)", 0, lambda e=e: self.fill(f"pentox scope remove {e}"))
                for e in entries
            ] or [("Nothing yet", self.soft, None)]
            out.append(("", 0, None))
        return out

    def missions(self):
        everything = missions.load_all()
        if self.mission not in everything:
            out = []
            for m in everything.values():
                done = len(missions.progress(self.ws, m["name"]) & {s["title"] for s in m["steps"]})
                out.append((f"{m['title']:<26} {done} of {len(m['steps'])} done", 0, lambda n=m["name"]: self.open(n)))
            return out
        m = everything[self.mission]
        done = missions.progress(self.ws, m["name"])
        out = [("Back to all missions", 0, lambda: self.open(None)), ("", 0, None), (m["title"], curses.A_BOLD, None)]
        for n, s in enumerate(m["steps"], 1):
            ticked = s["title"] in done
            out.append(
                (
                    f"[{'x' if ticked else ' '}] {n}. {s['title']}",
                    self.good if ticked else 0,
                    lambda s=s, t=ticked: self.step(m, s, t),
                )
            )
            out.append(("       " + s["why"], self.soft, None))
        return out

    def findings(self):
        out = [
            ("Add a finding", 0, lambda: self.fill('pentox finding "What is wrong" -s medium --target ')),
            ("", 0, None),
        ]
        for f in findings(self.ws):
            style = {"critical": self.bad | curses.A_BOLD, "high": self.bad, "medium": self.warn}.get(f["severity"], 0)
            out.append(
                (
                    f"{f['id']:>3}  {f['severity']:<9} {f['status']:<9} {f['title']}",
                    style,
                    lambda i=f["id"]: self.fill(f"pentox edit {i} --status fixed"),
                )
            )
        return out

    def documents(self):
        out = [("Check for gaps and secrets", 0, lambda: self.shell("pentox office check"))]
        for what, label in (
            ("report", "Pent Report (Word)"),
            ("sheet", "Pent Sheet (Excel)"),
            ("slides", "Pent Slides (PowerPoint)"),
        ):
            out.append((f"Make {label}", 0, lambda w=what: self.shell(f"pentox office {w}")))
        files = sorted((self.ws.path / "documents").glob("*.*"))
        return (
            out
            + [("", 0, None), ("Your documents", self.accent | curses.A_BOLD, None)]
            + ([(str(f), 0, None) for f in files] or [("None yet", self.soft, None)])
        )

    def engagements(self):
        out = [("New engagement", 0, self.new), ("", 0, None)]
        for db in sorted(home().glob("*/pentox.db")):
            name = db.parent.name
            here = name == active_name()
            out.append(
                (
                    f"{name}{'    (open now)' if here else ''}",
                    self.good if here else 0,
                    lambda n=name: self.run("use", n),
                )
            )
        return out

    def security_rows(self):
        from pentox import security

        if self.security is None:
            try:
                self.security = security.results()
            except PentoxError as e:
                return [(str(e), self.warn, None)]
        style = {"good": self.good, "warn": self.warn, "bad": self.bad}
        good = sum(r[1] == "good" for r in self.security)
        out = [(f"{good} of {len(self.security)} good", curses.A_BOLD, None), ("", 0, None)]
        for name, state, text, fix in self.security:
            word = {"good": "Good", "warn": "Check", "bad": "Fix"}[state]
            can = fix and fix.split()[0] in ("sudo", "pentox", "pentox-update", "pentox-port", "chmod", "passwd")
            out.append((f"{word:<6} {name:<21} {text}", style[state], (lambda f=fix: self.fill(f)) if can else None))
        return out

    # ------------------------------------------------------------- actions

    def go(self, page):
        self.page, self.row, self.top, self.security = page, 0, 0, None

    def open(self, mission):
        self.mission, self.row, self.top = mission, 0, 0

    def outside(self, work):
        """Leave full screen, do something in the normal terminal, and come back."""
        curses.def_prog_mode()
        curses.endwin()
        print("\x1b[2J\x1b[H", end="")
        try:
            work()
        except (KeyboardInterrupt, EOFError):
            print()
        try:
            input("\nPress Enter to go back. ")
        except (KeyboardInterrupt, EOFError):
            pass
        curses.reset_prog_mode()
        self.w.clear()
        self.security = self.update = None
        self.load()

    def shell(self, command):
        def work():
            print(f"$ {command}\n")
            subprocess.run(shlex.split(command))

        self.outside(work)

    def fill(self, command):
        """Let the user finish or change a command, then run it."""

        def work():
            import readline

            readline.set_startup_hook(lambda: readline.insert_text(command))
            try:
                print("Finish the command and press Enter. Ctrl+C cancels.\n")
                text = input("> ")
            finally:
                readline.set_startup_hook(None)
            print()
            if text.strip():
                subprocess.run(["/bin/bash", "-c", text])

        self.outside(work)

    def run(self, *args):
        done = subprocess.run([sys.executable, "-m", "pentox", *args], capture_output=True, text=True)
        self.note = (
            (done.stdout + done.stderr).strip().splitlines()[0][:200] if (done.stdout + done.stderr).strip() else ""
        )
        self.load()

    def new(self):
        self.fill("pentox new my-lab")

    def step(self, m, s, ticked):
        if s["run"] and not ticked:
            self.fill(missions.fill(s["run"], self.ws))
        missions.mark(self.ws, m, s["title"], not ticked)

    # ---------------------------------------------------------------- draw

    def draw(self):
        self.w.erase()
        h, w = self.w.getmaxyx()
        if h < 12 or w < 30:
            self.put(0, 0, "Make this part bigger to use PentOX Home")
            self.w.refresh()
            return [], []
        narrow = w < 64
        side = 0 if narrow else 17
        big = logo() if w >= 100 else []
        for i, row in enumerate(big if len(big) == 2 else ["PentOX"]):
            self.put(1 + i, 2, row, self.accent | curses.A_BOLD)
        s = status()
        if s:
            text = f"{s[0]}  {s[2]}"
            self.put(
                1,
                max(10 if narrow else 30, w - len(text) - 3),
                text,
                {"on": self.good, "outdated": self.bad}.get(s[3], self.warn),
            )
        if narrow:
            self.put(2, 2, f"{self.page + 1} {self.PAGES[self.page]}   (1-7)", curses.A_BOLD)
        for i, name in enumerate([] if narrow else self.PAGES):
            chosen = i == self.page
            self.put(5 + i, 1, f" {i + 1} {name:<{side - 5}}", curses.color_pair(5) | curses.A_BOLD if chosen else 0)
        for y in range(4, 4 if narrow else h - 2):
            self.put(y, side, "│", self.accent | curses.A_DIM)
        rows = self.security_rows() if self.PAGES[self.page] == "Security" else self.rows()
        flat = []  # wrapped lines: (text, style, index of the row or None)
        for n, (text, style, action) in enumerate(rows):
            column = (
                re.match(r"(?:\w+ +){1,2}[\w ]+?  +(?=\S)", text)
                if self.PAGES[self.page] == "Security" and w >= 90
                else None
            )
            indent = " " * (column.end() if column else len(text) - len(text.lstrip()))
            for k, part in enumerate(
                textwrap.wrap(
                    text, w - side - 8, subsequent_indent=indent, drop_whitespace=True, replace_whitespace=False
                )
                or [""]
            ):
                flat.append((part, style, n if action else None, k == 0))
        choices = [n for n, r in enumerate(rows) if r[2]]
        self.row = max(0, min(self.row, len(choices) - 1))
        current = choices[self.row] if choices else None
        room = h - 7
        where = next((i for i, f in enumerate(flat) if f[2] == current and current is not None), 0)
        if where < self.top + 1:
            self.top = max(0, where - 2)
        if where >= self.top + room - 2:
            self.top = where - room + 3
        for y, (text, style, n, first) in enumerate(flat[self.top : self.top + room]):
            chosen = n is not None and n == current
            mark = "> " if chosen and first else "  "
            self.put(4 + y, side + 3, mark + text, (curses.color_pair(5) | curses.A_BOLD) if chosen else style)
        if self.top + room < len(flat):
            self.put(h - 3, side + 3, "more below", self.soft)
        self.put(
            h - 1,
            2,
            self.note
            or ("Arrows, Enter, q" if narrow else "Arrows: move    Enter: choose    1-7 or click: page    q: quit"),
            self.soft,
        )
        self.w.refresh()
        return rows, choices

    def loop(self):
        curses.mousemask(curses.BUTTON1_CLICKED | curses.BUTTON1_PRESSED)
        while True:
            rows, choices = self.draw()
            key = self.w.getch()
            if key == -1:
                self.load()
                continue
            self.note = ""
            if key in (ord("q"), 27):
                return
            if ord("1") <= key <= ord("7"):
                self.go(key - ord("1"))
            elif key in (curses.KEY_RIGHT, 9):
                self.go((self.page + 1) % 7)
            elif key in (curses.KEY_LEFT, curses.KEY_BTAB):
                self.go((self.page - 1) % 7)
            elif key in (curses.KEY_DOWN, ord("j")):
                self.row += 1
            elif key in (curses.KEY_UP, ord("k")):
                self.row -= 1
            elif key == curses.KEY_RESIZE:
                self.w.clear()
            elif key == curses.KEY_MOUSE:
                try:
                    _, x, y, _, _ = curses.getmouse()
                except curses.error:
                    continue
                if x < 17 and 5 <= y < 12:
                    self.go(y - 5)
            elif key in (10, 13, curses.KEY_ENTER) and choices:
                rows[choices[self.row]][2]()


def home_command(a):
    if curses is None:
        raise PentoxError("the full-screen Home does not work in Windows. Use pentox status and pentox mission instead")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise PentoxError("PentOX Home needs a terminal")
    os.environ.setdefault("ESCDELAY", "25")
    import locale

    locale.setlocale(locale.LC_ALL, "")
    curses.wrapper(lambda window: Screen(window).loop())
