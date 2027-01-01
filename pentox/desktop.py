"""PentOX Home: the desktop app that takes an engagement from scope to report.

Everything that changes data goes through the pentox command, so the same rules apply here and in a terminal.
"""

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from pentox import (  # noqa: E402
    SEVERITIES,
    STATUSES,
    PentoxError,
    Workspace,
    active_name,
    findings,
    friendly,
    guard_state,
    home,
    missions,
    security,
)
from pentox.redact import hide  # noqa: E402

SETTINGS = Path.home() / ".config" / "pentox"
CSS = b"""
window, .page, viewport { background-color: #0d1a24; color: #e8f1f1; }
.side { background-color: #0a141c; }
.side button { background: transparent; border: none; box-shadow: none; border-radius: 8px; padding: 10px 14px; }
.side button:hover { background: #13242f; }
.side button:checked { background: #15414a; color: #ffffff; font-weight: bold; }
.brand { font-size: 20px; font-weight: bold; color: #2dd4bf; }
.h1 { font-size: 24px; font-weight: bold; }
.h2 { font-size: 15px; font-weight: bold; }
.soft { color: #9db4b8; }
.card { background-color: #13242f; border: 1px solid #1e3644; border-radius: 12px; padding: 16px; }
.next { background-color: #113f45; border: 1px solid #1d6a70; border-radius: 12px; padding: 18px; }
.big { font-size: 22px; font-weight: bold; }
.main { background: #2dd4bf; color: #06231f; border: none; box-shadow: none; text-shadow: none; font-weight: bold;
  border-radius: 8px; padding: 8px 18px; }
.main:hover { background: #5eead4; }
.main label { color: #06231f; }
.plain { background: #1c3340; color: #e8f1f1; border: none; box-shadow: none; text-shadow: none; border-radius: 8px;
  padding: 8px 14px; }
.plain:hover { background: #26475a; }
.code { font-family: "DejaVu Sans Mono", monospace; font-size: 12px; background: #081018; border-radius: 6px;
  padding: 8px 10px; }
.good { color: #4ade80; } .warn { color: #fbbf24; } .bad { color: #f98080; }
entry, textview text, combobox button { background: #0a141c; color: #e8f1f1; border: 1px solid #2b4a5a; border-radius: 8px; box-shadow: none; }
entry { padding: 6px 10px; }
entry:focus { border-color: #2dd4bf; }
entry:disabled { background: #101d27; color: #5f7a80; }
progressbar trough { background: #0a141c; border: none; min-height: 6px; border-radius: 3px; }
progressbar progress { background: #2dd4bf; border: none; min-height: 6px; border-radius: 3px; }
check { border-radius: 4px; }
.critical, .high, .medium, .low, .info { color: #ffffff; border-radius: 6px; padding: 2px 10px; font-weight: bold; font-size: 12px; }
.critical { background: #7f1d1d; } .high { background: #b42318; } .medium { background: #a15c07; }
.low { background: #175cd3; } .info { background: #475467; }
"""


def styled(widget, *names):
    for n in names:
        widget.get_style_context().add_class(n)
    return widget


def label(text, *names, wrap=True, select=False):
    w = styled(Gtk.Label(label=text, xalign=0, wrap=wrap, selectable=select), *names)
    w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    w.set_can_focus(False)
    return w


def button(text, action, style="plain"):
    b = styled(Gtk.Button(label=text, valign=Gtk.Align.CENTER), style)
    b.connect("clicked", lambda _b: action())
    return b


def box(*children, vertical=True, gap=10, style=None):
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=gap)
    if style:
        styled(b, style)
    for c in children:
        if c:
            b.pack_start(c, False, False, 0)
    return b


def spread(left, *right):
    """left text that fills the row, with controls on the right."""
    b = Gtk.Box(spacing=10)
    b.pack_start(left, True, True, 0)
    for r in right:
        b.pack_start(r, False, False, 0)
    return b


def pentox(*args):
    """Run the pentox command and return (worked, everything it printed)."""
    done = subprocess.run([sys.executable, "-m", "pentox", *args], capture_output=True, text=True)
    return done.returncode == 0, (done.stdout + done.stderr).strip().replace("pentox: ", "")


class Home(Gtk.Window):
    PAGES = [
        ("overview", "Overview"),
        ("scope", "1  Scope"),
        ("missions", "2  Missions"),
        ("findings", "3  Findings"),
        ("documents", "4  Documents"),
        ("engagements", "Engagements"),
        ("security", "Security"),
    ]

    def __init__(self, page="overview"):
        super().__init__(title="PentOX Home", icon_name="pentox")
        self.set_default_size(1040, 680)
        self.set_position(Gtk.WindowPosition.CENTER)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.ws, self.page, self.mission, self.seen, self.update = None, page, None, None, None
        side = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4), "side")
        side.set_size_request(190, -1)
        brand = label("PentOX", "brand")
        brand.set_margin_start(18), brand.set_margin_top(18), brand.set_margin_bottom(14)
        side.pack_start(brand, False, False, 0)
        self.tabs, group = {}, None
        for key, text in self.PAGES:
            b = Gtk.RadioButton.new_with_label_from_widget(group, text)
            b.set_mode(False)
            b.get_child().set_xalign(0)
            b.set_margin_start(8), b.set_margin_end(8)
            group = group or b
            b.connect("toggled", lambda w, k=key: w.get_active() and self.show_page(k))
            side.pack_start(b, False, False, 0)
            self.tabs[key] = b
        show = Gtk.CheckButton(label="Open at login", active=not (SETTINGS / "no-home").exists())
        show.set_margin_start(14), show.set_margin_bottom(12)
        show.connect("toggled", self.on_autostart)
        side.pack_end(show, False, False, 0)
        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        row = Gtk.Box()
        row.pack_start(side, False, False, 0)
        row.pack_start(self.scroll, True, True, 0)
        self.add(row)
        self.connect("destroy", Gtk.main_quit)
        # Work done in a terminal shows up when the user comes back to this window.
        self.connect("focus-in-event", lambda *_: self.refresh_if_changed())
        GLib.timeout_add_seconds(5, self.refresh_if_changed)
        self.tabs[page].set_active(True)
        self.show_page(page)

    # ------------------------------------------------------------- plumbing

    def load(self):
        if self.ws:
            self.ws.close()
        try:
            self.ws = Workspace.active()
        except PentoxError:
            self.ws = None

    def fingerprint(self):
        if not self.ws:
            return active_name()
        tables = ("scope", "runs", "notes", "findings", "steps")
        return (
            active_name(),
            guard_state(self.ws),
            *(str([tuple(r) for r in self.ws.db.execute(f"SELECT * FROM {t}")]) for t in tables),
            *(str(f) for f in sorted((self.ws.path / "documents").glob("*"))),
        )

    def refresh_if_changed(self):
        focus = self.get_focus()
        typing = isinstance(focus, (Gtk.Entry, Gtk.TextView)) and focus.is_focus()
        if not typing and not any(
            w.get_modal() and w.get_visible() for w in Gtk.Window.list_toplevels() if w is not self
        ):
            if (self.ws and not (self.ws.path / "pentox.db").exists()) or (
                self.ws and self.ws.path.name != active_name()
            ):
                self.load()
            if self.fingerprint() != self.seen:
                self.show_page(self.page)
        return True

    def go(self, key):
        if self.tabs[key].get_active():
            self.show_page(key)
        self.tabs[key].set_active(True)

    def show_page(self, key):
        place = self.scroll.get_vadjustment().get_value() if key == self.page else 0
        self.page = key
        self.load()
        for child in self.scroll.get_children():
            child.destroy()
        body = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14), "page")
        for side in ("top", "bottom", "start", "end"):
            getattr(body, f"set_margin_{side}")(26)
        if not self.ws and key not in ("overview", "engagements", "security"):
            body.pack_start(label("Start an engagement first", "h1"), False, False, 0)
            body.pack_start(
                label("An engagement keeps the scope, evidence and findings of one job together.", "soft"),
                False,
                False,
                0,
            )
            body.pack_start(box(button("New engagement", self.new_engagement, "main"), vertical=False), False, False, 0)
        else:
            for w in getattr(self, "page_" + key)():
                if w:
                    body.pack_start(w, False, False, 0)
        page = styled(Gtk.EventBox(), "page")  # paints the margins too
        page.add(body)
        self.scroll.add(page)
        self.scroll.show_all()
        self.seen = self.fingerprint()
        GLib.idle_add(lambda: self.scroll.get_vadjustment().set_value(place) and False)

    def on_autostart(self, check):
        SETTINGS.mkdir(parents=True, exist_ok=True)
        if check.get_active():
            (SETTINGS / "no-home").unlink(missing_ok=True)
        else:
            (SETTINGS / "no-home").touch()

    def message(self, title, text, bad=False):
        d = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            text=title,
            secondary_text=text,
            buttons=Gtk.ButtonsType.OK,
            message_type=Gtk.MessageType.WARNING if bad else Gtk.MessageType.INFO,
        )
        d.run()
        d.destroy()

    def sure(self, title, text, action):
        d = Gtk.MessageDialog(
            transient_for=self, modal=True, text=title, secondary_text=text, message_type=Gtk.MessageType.QUESTION
        )
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, action, Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.CANCEL)
        answer = d.run()
        d.destroy()
        return answer == Gtk.ResponseType.OK

    def do(self, *args):
        worked, text = pentox(*args)
        if not worked:
            self.message("That did not work", text, bad=True)
        self.show_page(self.page)
        return worked

    def terminal(self, command):
        """Show a command in a terminal, where the user can change it before pressing Enter."""
        try:
            subprocess.Popen(
                ["xfce4-terminal", "--title", "PentOX", "-x", "pentox-step", command], start_new_session=True
            )
        except OSError as e:
            self.message("The terminal could not open", str(e), bad=True)

    def form(self, title, fields, action):
        """fields: (key, label, widget). Returns {key: text} or None."""
        d = Gtk.Dialog(title=title, transient_for=self, modal=True, resizable=False)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, action, Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        area = d.get_content_area()
        area.set_spacing(8)
        for side in ("top", "bottom", "start", "end"):
            getattr(area, f"set_margin_{side}")(16)
        for _key, text, widget in fields:
            if text:
                area.add(label(text, "soft"))
            area.add(widget)
        area.set_size_request(520, -1)
        d.show_all()
        if d.run() != Gtk.ResponseType.OK:
            d.destroy()
            return None
        values = {}
        for key, _text, w in fields:
            if isinstance(w, Gtk.Entry):
                values[key] = w.get_text().strip()
            elif isinstance(w, Gtk.ComboBoxText):
                values[key] = w.get_active_id()
            elif isinstance(w, Gtk.ScrolledWindow):
                b = w.get_child().get_buffer()
                values[key] = b.get_text(b.get_start_iter(), b.get_end_iter(), False).strip()
        d.destroy()
        return values

    @staticmethod
    def entry(text="", hint=""):
        return Gtk.Entry(text=text or "", placeholder_text=hint, activates_default=True)

    @staticmethod
    def area(text=""):
        view = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            accepts_tab=False,
            left_margin=8,
            right_margin=8,
            top_margin=6,
            bottom_margin=6,
        )
        view.get_buffer().set_text(text or "")
        scroll = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
        scroll.set_size_request(-1, 90)
        scroll.add(view)
        return scroll

    @staticmethod
    def combo(items, active):
        c = Gtk.ComboBoxText()
        for key, text in items:
            c.append(key, text)
        c.set_active_id(active)
        return c

    # ---------------------------------------------------------------- pages

    def next_step(self):
        ws = self.ws
        if not ws:
            return (
                "Start your first engagement",
                "Use lab mode for machines you own, and pro mode for client work.",
                "New engagement",
                self.new_engagement,
            )
        count = lambda t: ws.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        if not ws.scope(False):
            return (
                "Set your scope",
                "Add the machines you are allowed to test. PentOX blocks the rest.",
                "Open scope",
                lambda: self.go("scope"),
            )
        if not count("runs"):
            return (
                "Start a mission",
                "Follow clear steps, and see why each one matters.",
                "Choose a mission",
                lambda: self.go("missions"),
            )
        if not count("findings"):
            return (
                "Record what you find",
                "Write each weakness down while it is fresh, with the run that proves it.",
                "Add a finding",
                lambda: (self.go("findings"), self.edit_finding()),
            )
        return (
            "Make your documents",
            "Turn your findings into a Word report, a tracker and slides.",
            "Open documents",
            lambda: self.go("documents"),
        )

    def page_overview(self):
        ws = self.ws
        if Path("/run/live/medium").exists():
            yield spread(
                label("You are trying PentOX. Files are lost at shutdown unless you install it.", "warn"),
                button("Install PentOX", lambda: self.terminal("sudo pentox-install")),
            )
        if self.update is None:
            self.update = security.update_ready()
        if self.update:
            yield styled(
                spread(
                    label(f"PentOX {self.update} is ready to install.", "good"),
                    button("Update", lambda: self.terminal("pentox-update"), "main"),
                ),
                "card",
            )
        if ws:
            mode = (
                f"Client work for {ws.meta('client')}, until {ws.meta('until')}" if ws.meta("mode") == "pro" else "Lab"
            )
            yield box(label(ws.meta("name"), "h1"), label(mode, "soft"), gap=2)
        else:
            yield box(
                label("Welcome to PentOX", "h1"), label("From scope to report, one step at a time.", "soft"), gap=2
            )
        title, why, text, action = self.next_step()
        yield styled(
            spread(
                box(label("Next step", "soft"), label(title, "big"), label(why), gap=4), button(text, action, "main")
            ),
            "next",
        )
        if not ws:
            return
        state = guard_state(ws)
        words = {"on": ("On", "good"), "off": ("Off", "warn"), "outdated": ("Out of date", "bad")}.get(
            state, ("Unknown", "warn")
        )
        number = lambda sql: str(ws.db.execute(sql).fetchone()[0])
        cards = Gtk.Box(spacing=12, homogeneous=True)
        for name, value, style, page in (
            ("Firewall", *words, "scope"),
            ("In scope", str(len(ws.scope(False))), "", "scope"),
            ("Tests run", number("SELECT count(*) FROM runs WHERE status!='blocked'"), "", "missions"),
            ("Open findings", number("SELECT count(*) FROM findings WHERE status='open'"), "", "findings"),
        ):
            click = Gtk.EventBox()
            click.add(
                box(label(name, "soft"), styled(label(value, "big"), *filter(None, [style])), gap=4, style="card")
            )
            click.connect("button-release-event", lambda *_a, p=page: self.go(p))
            cards.pack_start(click, True, True, 0)
        yield cards
        recent = list(ws.db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 5"))
        if recent:
            rows = [label("Latest tests", "h2")]
            for r in recent:
                style = {"done": "good", "blocked": "bad"}.get(r["status"], "warn")
                command = label(hide(r["command"])[0], wrap=False)
                command.set_ellipsize(Pango.EllipsizeMode.END)
                rows.append(spread(command, label(r["status"].capitalize(), style)))
            yield box(*rows, gap=8, style="card")
        yield box(
            button("Open a terminal", lambda: subprocess.Popen(["xfce4-terminal"], start_new_session=True)),
            button("Save a lesson or note", self.add_note),
            vertical=False,
        )

    def page_scope(self):
        ws = self.ws
        yield box(
            label("Scope", "h1"),
            label("The machines you may test. Commands aimed anywhere else are blocked.", "soft"),
            gap=2,
        )
        state = guard_state(ws)
        text, style = {
            "on": ("The firewall guard is on. Only your scope is reachable.", "good"),
            "off": ("The firewall guard is off. Turn it on before real work.", "warn"),
            "outdated": ("Your scope changed after the guard was turned on. Update it now.", "bad"),
        }.get(state, ("The firewall guard is not available here.", "warn"))
        controls = (
            [
                button(
                    {"on": "Turn on again", "outdated": "Update guard"}.get(state, "Turn on"),
                    lambda: self.terminal("pentox guard on"),
                    "plain" if state == "on" else "main",
                )
            ]
            if ws.scope(False)
            else []
        )
        if state in ("on", "outdated"):
            controls.append(button("Turn off", lambda: self.terminal("pentox guard off")))
        yield styled(spread(label(text, style), *controls), "card")
        value = self.entry(hint="192.168.56.101, 10.10.10.0/24 or web.lab.local")
        add = lambda action: (
            value.get_text().strip() and self.do("scope", action, *re.split(r"[\s,]+", value.get_text().strip()))
        )
        value.connect("activate", lambda _e: add("add"))
        yield styled(
            spread(value, button("Allow", lambda: add("add"), "main"), button("Exclude", lambda: add("exclude"))),
            "card",
        )
        for excluded, name in ((False, "Allowed"), (True, "Never touch")):
            items = ws.scope(excluded)
            rows = [label(name, "h2")] + [
                spread(label(friendly(v), select=True), button("Remove", lambda v=v: self.do("scope", "remove", v)))
                for v in items
            ]
            if not items:
                rows.append(label("Nothing yet. Add a machine above." if not excluded else "No exclusions.", "soft"))
            yield box(*rows, style="card")

    def page_missions(self):
        everything = missions.load_all()
        if self.mission not in everything:
            yield box(
                label("Missions", "h1"), label("Step-by-step guides. Each step says why it matters.", "soft"), gap=2
            )
            for m in everything.values():
                done = len(missions.progress(self.ws, m["name"]) & {s["title"] for s in m["steps"]})
                count = len(m["steps"])
                bar = Gtk.ProgressBar(fraction=done / count)
                open_it = lambda n=m["name"]: (setattr(self, "mission", n), self.show_page("missions"))
                yield box(
                    spread(
                        box(label(m["title"], "h2"), label(m["about"], "soft"), gap=3),
                        button("Continue" if done else "Start", open_it, "main"),
                    ),
                    bar,
                    label(f"{m['level']}   {done} of {count} steps done", "soft"),
                    style="card",
                )
            return
        m = everything[self.mission]
        done = missions.progress(self.ws, m["name"])
        yield box(
            button("All missions", lambda: (setattr(self, "mission", None), self.show_page("missions"))), vertical=False
        )
        yield box(label(m["title"], "h1"), label(m["about"], "soft"), gap=2)
        for n, s in enumerate(m["steps"], 1):
            tick = Gtk.CheckButton(active=s["title"] in done, valign=Gtk.Align.START)
            tick.get_accessible().set_name(f"Step {n} done")
            tick.connect(
                "toggled", lambda c, n=n: self.do("mission", m["name"], "done" if c.get_active() else "undo", str(n))
            )
            parts = [label(f"{n}. {s['title']}", "h2"), label(s["why"])]
            if s["run"]:
                command = missions.fill(s["run"], self.ws)
                parts.append(
                    spread(
                        label(command, "code", select=True), button("Open", lambda c=command: self.terminal(c), "main")
                    )
                )
                if "TARGET" in command:
                    parts.append(label("Replace TARGET with one machine from your scope.", "warn"))
            row = Gtk.Box(spacing=12)
            row.pack_start(tick, False, False, 0)
            row.pack_start(box(*parts, gap=8), True, True, 0)
            yield styled(row, "card")

    def page_findings(self):
        yield spread(
            box(label("Findings", "h1"), label("The weaknesses you found, most serious first.", "soft"), gap=2),
            button("Add a finding", self.edit_finding, "main"),
        )
        rows = findings(self.ws)
        if not rows:
            yield box(
                label("Nothing recorded yet", "h2"),
                label(
                    "A good finding says what you did, what happened, what an attacker could do, and how to fix it.",
                    "soft",
                ),
                style="card",
            )
        for f in rows:
            missing = [
                n
                for n, k in (
                    ("affected system", "target"),
                    ("description", "description"),
                    ("fix", "fix"),
                    ("evidence", "run_id"),
                )
                if not f[k]
            ]
            facts = [f["target"] or "", f["status"].capitalize(), f"Run {f['run_id']}" if f["run_id"] else ""]
            badge = styled(Gtk.Label(label=f["severity"].capitalize(), valign=Gtk.Align.START), f["severity"])
            badge.set_size_request(80, -1)
            row = Gtk.Box(spacing=14)
            row.pack_start(badge, False, False, 0)
            row.pack_start(
                box(
                    label(f["title"], "h2"),
                    label("   ".join(filter(None, facts)), "soft"),
                    label("Still missing: " + ", ".join(missing), "warn") if missing else None,
                    gap=3,
                ),
                True,
                True,
                0,
            )
            row.pack_start(button("Edit", lambda f=f: self.edit_finding(f)), False, False, 0)
            yield styled(row, "card")

    def page_documents(self):
        yield box(
            label("Documents", "h1"),
            label("Made from your scope, findings and evidence. Passwords found in evidence are hidden.", "soft"),
            gap=2,
        )
        worked, text = pentox("office", "check")
        lines = []
        for line in text.splitlines():
            kind, _, rest = line.partition("  ")
            lines.append(label(rest or line, {"STOP": "bad", "Note": "warn"}.get(kind, "good")))
        yield box(label("Before you send" if worked else "Fix this first", "h2"), *lines, gap=6, style="card")
        for name, about, args in (
            (
                "Pent Report",
                "The full report as a Word document. Yellow notes mark what only you can write.",
                ("report",),
            ),
            (
                "Pent Report as PDF",
                "Also saves a PDF. Finish the yellow notes in Word first if it is going to a client.",
                ("report", "--pdf"),
            ),
            ("Pent Sheet", "An Excel tracker where the client follows each fix.", ("sheet",)),
            ("Pent Slides", "PowerPoint slides for the closing meeting.", ("slides",)),
        ):
            yield styled(
                spread(
                    box(label(name, "h2"), label(about, "soft"), gap=3),
                    button("Make", lambda a=args: self.make(a), "main"),
                ),
                "card",
            )
        files = sorted((self.ws.path / "documents").glob("*.*"), key=lambda f: f.stat().st_mtime, reverse=True)
        if files:
            yield box(
                label("Your documents", "h2"),
                *[spread(label(f.name), button("Open", lambda f=f: self.open_file(f))) for f in files[:12]],
                style="card",
            )

    def page_engagements(self):
        yield spread(
            box(label("Engagements", "h1"), label("One per client or lab, kept apart.", "soft"), gap=2),
            button("New engagement", self.new_engagement, "main"),
        )
        for db in sorted(home().glob("*/pentox.db")):
            ws = Workspace(db.parent)
            name, client, mode = db.parent.name, ws.meta("client"), ws.meta("mode")
            ws.close()
            current = name == active_name()
            about = f"{client}   Pro" if mode == "pro" else "Lab"
            yield styled(
                spread(
                    box(
                        label(name, "h2"),
                        label(about + ("   Open now" if current else ""), "good" if current else "soft"),
                        gap=3,
                    ),
                    *([] if current else [button("Switch to this", lambda n=name: self.do("use", n), "main")]),
                    button("Close and encrypt", lambda n=name: self.terminal(f"pentox close {n}")),
                ),
                "card",
            )
        closed = sorted((home() / "closed").glob("*.gpg"), reverse=True)
        if closed:
            yield box(
                label("Encrypted archives", "h2"),
                *[
                    spread(
                        label(f.name),
                        button("Open again", lambda f=f: self.terminal(f"pentox reopen {shlex.quote(str(f))}")),
                    )
                    for f in closed
                ],
                style="card",
            )

    def page_security(self):
        rows = security.results()
        good = sum(r[1] == "good" for r in rows)
        yield box(label("Security", "h1"), label("How well this computer itself is protected.", "soft"), gap=2)
        bar = Gtk.ProgressBar(fraction=good / len(rows))
        yield styled(box(label(f"{good} of {len(rows)} good", "big"), bar, gap=10), "next")
        words = {"good": "Good", "warn": "Check", "bad": "Fix"}
        for name, state, text, fix in rows:
            mark = label(words[state], state, "h2")
            mark.set_size_request(60, -1)
            row = Gtk.Box(spacing=12)
            row.pack_start(mark, False, False, 0)
            row.pack_start(box(label(name, "h2"), label(text, "soft"), gap=2), True, True, 0)
            if fix and fix.split()[0] in ("sudo", "pentox", "pentox-update", "pentox-port", "chmod", "passwd"):
                row.pack_start(button("Show fix", lambda f=fix: self.terminal(f)), False, False, 0)
            elif fix:
                row.pack_start(label(fix, "soft"), False, False, 0)
            yield styled(row, "card")

    # -------------------------------------------------------------- actions

    def new_engagement(self):
        name = self.entry(hint="my-first-lab")
        mode = self.combo([("lab", "Lab: my own machines"), ("pro", "Pro: client work with written permission")], "lab")
        client, auth, until = (
            self.entry(),
            self.entry(hint="Contract or letter reference"),
            self.entry(hint="2027-01-31"),
        )
        for w in (client, auth, until):
            mode.connect("changed", lambda m, w=w: w.set_sensitive(m.get_active_id() == "pro"))
            w.set_sensitive(False)
        v = self.form(
            "New engagement",
            [
                ("name", "Short name", name),
                ("mode", "What kind of work is it?", mode),
                ("client", "Client (pro only)", client),
                ("auth", "Signed permission (pro only)", auth),
                ("until", "Last day of testing (pro only)", until),
            ],
            "Create",
        )
        if not v:
            return
        slug = re.sub(r"[^a-z0-9_-]+", "-", v["name"].lower()).strip("-")
        args = ["new", slug or "-"]
        if not slug:
            self.message("Give it a short name", "For example: my-first-lab", bad=True)
            return
        if v["mode"] == "pro":
            args += ["--pro"] + [x for k in ("client", "auth", "until") if v[k] for x in (f"--{k}={v[k]}",)]
        if self.do(*args):
            self.mission = None
            self.go("scope")

    def edit_finding(self, f=None):
        ws = self.ws
        get = lambda k: (f[k] if f else "") or ""
        runs = [("0", "None yet")] + [
            (str(r["id"]), f"Run {r['id']}: {r['command'][:60]}")
            for r in ws.db.execute("SELECT id, command FROM runs WHERE status!='blocked' ORDER BY id DESC")
        ]
        only = [friendly(s) for s in ws.scope(False)]
        fields = [
            ("title", "Title", self.entry(get("title"), "Telnet is enabled")),
            (
                "severity",
                "Severity",
                self.combo([(s, s.capitalize()) for s in SEVERITIES], get("severity") or "medium"),
            ),
            (
                "target",
                "Affected system",
                self.entry(get("target") or (only[0] if not f and len(only) == 1 and "/" not in only[0] else "")),
            ),
            ("desc", "What you did, what happened, and what an attacker could do", self.area(get("description"))),
            ("fix", "How to fix it", self.area(get("fix"))),
            ("run", "Evidence", self.combo(runs, str(get("run_id") or (runs[1][0] if not f and len(runs) > 1 else 0)))),
        ]
        if f:
            fields.append(
                (
                    "status",
                    "Status",
                    self.combo(
                        [(s, {"accepted": "Risk accepted"}.get(s, s.capitalize())) for s in STATUSES], f["status"]
                    ),
                )
            )
        v = self.form("Edit finding" if f else "Add a finding", fields, "Save")
        if not v:
            return
        if not v["title"]:
            self.message("A finding needs a title", "Say what is wrong in a few words.", bad=True)
            return
        # --name=value keeps text that starts with a dash from being read as an option.
        args = [f"--severity={v['severity']}", f"--target={v['target']}", f"--desc={v['desc']}", f"--fix={v['fix']}"]
        if f:
            if v["status"] != f["status"]:
                args.append(f"--status={v['status']}")
            self.do("edit", str(f["id"]), f"--title={v['title']}", f"--run={v['run']}", *args)
        else:
            self.do("finding", *args, *([f"--run={v['run']}"] if v["run"] != "0" else []), "--", v["title"])

    def add_note(self):
        v = self.form(
            "Save a lesson or note",
            [
                (
                    "kind",
                    "Kind",
                    self.combo([("lesson", "Lesson: goes in my lab write-up"), ("note", "Private note")], "lesson"),
                ),
                ("text", "Text", self.area()),
            ],
            "Save",
        )
        if v and v["text"]:
            self.do("note", *(["--lesson"] if v["kind"] == "lesson" else []), "--", v["text"])

    def make(self, args):
        self.get_window().set_cursor(Gdk.Cursor.new_from_name(self.get_display(), "wait"))
        while Gtk.events_pending():
            Gtk.main_iteration()
        worked, text = pentox("office", *args)
        if (
            not worked
            and "STOP" in text
            and self.sure(
                "Make it anyway?", text.replace("STOP  ", "- ").split("\nnothing was made")[0], "Make it anyway"
            )
        ):
            worked, text = pentox("office", *args, "--anyway")
        elif not worked and "STOP" in text:
            text = ""
        self.get_window().set_cursor(None)
        saved = re.findall(r"^Saved (.+)$", text, re.M)
        self.show_page("documents")
        if not worked and text:
            self.message("The document was not made", text, bad=True)
        elif saved:
            self.open_file(Path(saved[-1]))

    def open_file(self, path):
        try:
            Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)
        except GLib.Error:
            self.message("Saved", f"{path}\n\nNo app is set to open this kind of file.")


def main():
    if "--login" in sys.argv and (SETTINGS / "no-home").exists():
        return 0
    pages = [k for k, _ in Home.PAGES]
    wanted = sys.argv[-1] if sys.argv[-1] in pages else "overview"
    os.umask(0o077)  # engagement data is private to the user
    home().mkdir(parents=True, exist_ok=True)
    Home(wanted).show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
