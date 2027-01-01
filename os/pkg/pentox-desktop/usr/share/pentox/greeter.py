"""PentOX login screen for LightDM: clock on top, your picture, one password field."""

import math
import sys
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("LightDM", "1")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, LightDM  # noqa: E402

BACKGROUND = "/usr/share/backgrounds/pentox-login.png"
AVATAR = 112
CSS = b"""
* { font-family: "Inter", "DejaVu Sans", sans-serif; color: #f1f7f7; }
window { background-color: #0b141d; }
.clock { font-size: 84px; font-weight: 300; }
.date { font-size: 20px; opacity: 0.85; }
.name { font-size: 21px; font-weight: 600; }
.hint { font-size: 13px; opacity: 0.8; }
entry { background: rgba(255,255,255,0.16); border: 1px solid rgba(255,255,255,0.22);
  border-radius: 18px; min-height: 34px; padding: 0 16px; font-size: 14px; box-shadow: none;
  caret-color: #f1f7f7; }
entry:focus { border-color: #2dd4bf; background: rgba(255,255,255,0.22); }
button { background: transparent; border: none; box-shadow: none; text-shadow: none;
  border-radius: 14px; padding: 8px 16px; font-size: 13px; }
button:hover, button:focus { background: rgba(255,255,255,0.16); }
"""


class Avatar(Gtk.DrawingArea):
    def __init__(self):
        super().__init__()
        self.set_size_request(AVATAR, AVATAR)
        self.connect("draw", self.draw)
        self.letter, self.picture = "?", None

    def show_user(self, name, image):
        self.letter, self.picture = (name or "?")[0].upper(), None
        if image:
            try:
                p = GdkPixbuf.Pixbuf.new_from_file(image)
                side = min(p.get_width(), p.get_height())
                p = p.new_subpixbuf((p.get_width() - side) // 2, (p.get_height() - side) // 2, side, side)
                self.picture = p.scale_simple(AVATAR, AVATAR, GdkPixbuf.InterpType.BILINEAR)
            except GLib.Error:
                pass
        self.queue_draw()

    def draw(self, _widget, cr):
        r = AVATAR / 2
        cr.arc(r, r, r, 0, 2 * math.pi)
        cr.clip()
        if self.picture:
            Gdk.cairo_set_source_pixbuf(cr, self.picture, 0, 0)
            cr.paint()
            return
        cr.set_source_rgb(0.10, 0.46, 0.45)
        cr.paint()
        cr.set_source_rgb(0.95, 0.98, 0.98)
        cr.set_font_size(52)
        box = cr.text_extents(self.letter)
        cr.move_to(r - box.width / 2 - box.x_bearing, r - box.height / 2 - box.y_bearing)
        cr.show_text(self.letter)


class Login:
    def __init__(self):
        self.greeter = LightDM.Greeter()
        self.greeter.connect("show-prompt", self.on_prompt)
        self.greeter.connect("show-message", lambda g, text, kind: self.say(text))
        self.greeter.connect("authentication-complete", self.on_complete)
        self.greeter.connect_to_daemon_sync()
        self.users = LightDM.UserList.get_instance().get_users()
        self.index, self.asking_name, self.ready = 0, False, False
        last = self.greeter.get_select_user_hint()
        for i, u in enumerate(self.users):
            if u.get_name() == last:
                self.index = i
        self.build()
        self.tick()
        GLib.timeout_add_seconds(5, self.tick)
        self.pick(self.index if self.users else None)

    def build(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        screen = Gdk.Screen.get_default()
        Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        area = monitor.get_geometry()
        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL, decorated=False)
        self.window.set_default_size(area.width, area.height)
        self.window.move(area.x, area.y)

        layers = Gtk.Overlay()
        self.window.add(layers)
        try:
            p = GdkPixbuf.Pixbuf.new_from_file(BACKGROUND)
            scale = max(area.width / p.get_width(), area.height / p.get_height())
            w, h = math.ceil(p.get_width() * scale), math.ceil(p.get_height() * scale)
            p = p.scale_simple(w, h, GdkPixbuf.InterpType.BILINEAR)
            p = p.new_subpixbuf((w - area.width) // 2, (h - area.height) // 2, area.width, area.height)
            layers.add(Gtk.Image.new_from_pixbuf(p))
        except GLib.Error:
            layers.add(Gtk.Box())

        self.date, self.clock = self.label("date"), self.label("clock")
        top = self.column(Gtk.Align.START, self.date, self.clock)
        top.set_margin_top(int(area.height * 0.08))
        layers.add_overlay(top)

        self.avatar, self.name = Avatar(), self.label("name")
        self.avatar.set_halign(Gtk.Align.CENTER)
        self.entry = Gtk.Entry(halign=Gtk.Align.CENTER, width_chars=24)
        self.entry.connect("activate", self.on_enter)
        self.hint = self.label("hint")
        middle = self.column(Gtk.Align.END, self.avatar, self.name, self.entry, self.hint)
        middle.set_spacing(12)
        middle.set_margin_bottom(int(area.height * 0.19))
        layers.add_overlay(middle)

        bar = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=28)
        actions = [
            ("Other user", self.switch, True),
            ("Sleep", LightDM.suspend, LightDM.get_can_suspend()),
            ("Restart", LightDM.restart, LightDM.get_can_restart()),
            ("Shut Down", LightDM.shutdown, LightDM.get_can_shutdown()),
        ]
        for text, action, allowed in actions:
            if allowed:
                b = Gtk.Button(label=text)
                b.connect("clicked", lambda _b, act=action: act())
                bar.pack_start(b, False, False, 0)
        layers.add_overlay(bar)

        self.window.connect("map-event", self.on_map)
        self.window.show_all()
        self.window.get_window().set_cursor(Gdk.Cursor.new_from_name(display, "default"))

    @staticmethod
    def label(style):
        w = Gtk.Label()
        w.get_style_context().add_class(style)
        return w

    @staticmethod
    def column(valign, *children):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.CENTER, valign=valign)
        for c in children:
            box.pack_start(c, False, False, 0)
        return box

    def on_map(self, *_):
        # There is no window manager here, so take the keyboard ourselves.
        self.window.get_window().focus(Gdk.CURRENT_TIME)
        self.entry.grab_focus()

    def tick(self):
        now = time.localtime()
        self.date.set_text(f"{time.strftime('%A', now)}, {now.tm_mday} {time.strftime('%B', now)}")
        self.clock.set_text(time.strftime("%H:%M", now))
        return True

    def say(self, text):
        self.hint.set_text(text or "")

    def pick(self, index):
        """Show a user, or ask for a user name when index is None."""
        self.index = index
        if index is None:
            self.asking_name, self.ready = True, False
            if self.greeter.get_in_authentication():
                self.greeter.cancel_authentication()
            self.avatar.show_user("?", None)
            self.name.set_text("Other user")
            self.reset("User name", visible=True)
            return
        user = self.users[index]
        self.avatar.show_user(user.get_display_name(), user.get_image())
        self.name.set_text(user.get_display_name())
        self.start(user.get_name())

    def switch(self):
        self.say("")
        nxt = 0 if self.index is None else self.index + 1
        self.pick(nxt if nxt < len(self.users) else None)

    def start(self, username):
        self.asking_name, self.ready, self.username = False, False, username
        self.reset("Enter Password", visible=False)
        self.greeter.authenticate(username)

    def reset(self, placeholder, visible):
        self.entry.set_text("")
        self.entry.set_placeholder_text(placeholder)
        self.entry.set_visibility(visible)
        self.entry.set_sensitive(True)
        self.entry.grab_focus()

    def on_prompt(self, _greeter, _text, kind):
        self.entry.set_visibility(kind != LightDM.PromptType.SECRET)
        self.ready = True

    def on_enter(self, entry):
        text = entry.get_text()
        if self.asking_name:
            if text:
                self.name.set_text(text)
                self.start(text)
        elif self.ready:
            self.ready = False
            entry.set_sensitive(False)
            self.say("")
            self.greeter.respond(text)

    def on_complete(self, greeter):
        if greeter.get_is_authenticated():
            try:
                greeter.start_session_sync(greeter.get_default_session_hint())
                return
            except GLib.Error as e:
                print(e, file=sys.stderr)
                self.say("The desktop could not start")
        else:
            self.say("That password didn't work. Try again.")
        self.start(self.username)


if __name__ == "__main__":
    login = Login()
    Gtk.main()
