#!/usr/bin/python3
import sys
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GIRepository", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GIRepository, GLib, Gtk, Pango

GIRepository.Repository.prepend_search_path("/usr/lib/gnome-shell")
GIRepository.Repository.prepend_library_path("/usr/lib/gnome-shell")
gi.require_version("Gvc", "1.0")
from gi.repository import Gvc

from devices import Devices, DEVICE, ADAPTER, prop, audio_sink_matches
from indicator import Indicator
from airpods import AirPodsSession
from windows.galaxy import GalaxySession
from windows.bud_tools import Journal
from windows.soundcore import SoundcoreSession, service as soundcore_service
from listening import MODES
from oneplus import Session as HeyMelodySession

DRIVERS = {"soundcore": SoundcoreSession, "galaxy": GalaxySession, "apple": AirPodsSession, "heymelody": HeyMelodySession}

ROOT = Path(__file__).resolve().parent
APP_ID = "io.github.buddesk.Panel"


def style(widget, name):
    widget.get_style_context().add_class(name)
    return widget


def column(spacing=0):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def label(text="", css=None):
    widget = Gtk.Label(label=text, xalign=0)
    if css:
        style(widget, css)
    return widget


def icon(name):
    return Gtk.Image.new_from_icon_name(name, Gtk.IconSize.BUTTON)


def add(box, widget, expand=False):
    box.pack_start(widget, expand, expand, 0)
    return widget


def button(text, callback):
    widget = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
    widget.connect("clicked", callback)
    return widget


class Panel(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.window = None
        self.refresh_id = 0
        self.syncing = False
        self.journal = Journal()
        self.paused_player = None
        self.pending = set()
        self.preferred = None
        self.selection_items = self.profile_items = ()
        self.device = self.sink = self.card = None
        self.indicator = None
        self.watched_sink = None
        self.sink_handler = None
        self.session = None
        self.session_key = None
        self.earbud_state = {}
        self.pending_change = None

    def do_activate(self):
        if not self.window:
            self.build()
            self.devices = Devices(self.schedule)
            self.mixer = Gvc.MixerControl.new("Bud Desk")
            for signal in ("state-changed", "stream-added", "stream-removed",
                           "stream-changed", "card-added", "card-removed", "default-sink-changed"):
                self.mixer.connect(signal, self.schedule)
            self.mixer.open()
            self.build_menu()
            self.window.get_child().show_all()
            head = self.window.get_titlebar()
            head.show_all()
            self.render()
            self.window.show()
        self.window.present()

    def build(self):
        css = Gtk.CssProvider()
        css.load_from_path(str(ROOT / "panel.css"))
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, 700)
        self.window = style(Gtk.ApplicationWindow(application=self, title="Bud Desk"), "buddesk")
        self.window.set_default_size(520, -1)
        self.window.set_icon_from_file(str(ROOT / "bud-desk.svg"))
        self.window.connect("delete-event", self.close_window)
        head = style(Gtk.HeaderBar(show_close_button=True), "chrome")
        brand = Gtk.Box(spacing=9)
        mark = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(ROOT / "bud-desk.svg"), 28, 28, True)
        add(brand, Gtk.Image.new_from_pixbuf(mark))
        add(brand, label("Bud Desk", "brand"))
        head.pack_start(brand)
        options = Gtk.MenuButton()
        options.set_image(icon("view-more-symbolic"))
        options.set_tooltip_text("Device and app settings")
        menu = Gtk.Menu()
        for title, panel in (("Bluetooth settings", "bluetooth"), ("Sound settings", "sound")):
            item = Gtk.MenuItem(label=title)
            item.connect("activate", lambda _, p=panel: self.settings(p))
            menu.append(item)
        menu.append(Gtk.SeparatorMenuItem())
        self.forget_btn = Gtk.MenuItem(label="Remove from Ubuntu…")
        self.forget_btn.connect("activate", self.remove_local)
        menu.append(self.forget_btn)
        quit_item = Gtk.MenuItem(label="Quit Bud Desk")
        quit_item.connect("activate", lambda _: self.quit())
        menu.append(quit_item)
        menu.show_all()
        options.set_popup(menu)
        head.pack_end(options)
        self.window.set_titlebar(head)

        body = column(16)
        body.set_border_width(22)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        screen = Gdk.Display.get_default().get_primary_monitor()
        scroll.set_max_content_height(max(320, screen.get_workarea().height - 100) if screen else 720)
        scroll.set_propagate_natural_height(True)
        scroll.add(body)
        self.window.add(scroll)
        self.selector = Gtk.ComboBoxText()
        self.selector.get_accessible().set_name("Choose headphones")
        self.selector.set_no_show_all(True)
        self.selector.connect("changed", self.select_device)
        add(body, self.selector)
        row = add(body, Gtk.Box(spacing=10))
        names = add(row, column(3), True)
        self.name = add(names, label("", "device"))
        self.name.set_ellipsize(Pango.EllipsizeMode.END)
        self.state = add(names, label("", "detail"))
        self.connect_btn = add(row, style(button("Connect", self.toggle_connection), "primary"))

        battery = add(body, style(column(12), "hero"))

        self.components = add(battery, Gtk.Box(spacing=8, homogeneous=True))
        self.part_widgets = {}
        for key, title in (("Left", "Left bud"), ("Case", "Charging case"), ("Right", "Right bud")):
            tile = add(self.components, style(column(3), "component"), True)
            asset = "case.svg" if key == "Case" else "earbud.svg"
            art = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(ROOT / "artwork" / asset), 120, 86, True)
            if key == "Right":
                art = art.flip(True)
            add(tile, Gtk.Image.new_from_pixbuf(art))
            add(tile, label(title, "overline")).set_xalign(0.5)
            reading = add(tile, label("", "component-value"))
            reading.set_xalign(0.5)
            gauge = add(tile, style(Gtk.ProgressBar(), "component-gauge"))
            gauge.get_accessible().set_name(title + " battery")
            self.part_widgets[key] = (tile, reading, gauge)
        self.single = add(battery, Gtk.Box(spacing=24))
        headphones = GdkPixbuf.Pixbuf.new_from_file_at_scale(
            str(ROOT / "artwork" / "headphones.svg"), 154, 126, True)
        self.headphone_art = add(self.single, Gtk.Image.new_from_pixbuf(headphones))
        bud = GdkPixbuf.Pixbuf.new_from_file_at_scale(
            str(ROOT / "artwork" / "earbud.svg"), 154, 126, True)
        self.bud_art = add(self.single, Gtk.Image.new_from_pixbuf(bud))
        levels = add(self.single, column(6), True)
        levels.set_valign(Gtk.Align.CENTER)
        add(levels, label("Headphone battery", "detail"))
        self.reading = add(levels, label("", "reading"))
        self.meter = add(levels, Gtk.LevelBar.new_for_interval(0, 24))
        self.meter.set_mode(Gtk.LevelBarMode.DISCRETE)
        self.meter.get_accessible().set_name("Headphone battery")
        self.caption = add(battery, label("", "caption"))
        self.caption.set_xalign(0.5)

        volrow = add(body, Gtk.Box(spacing=10))
        add(volrow, label("Volume", "title"))
        self.voltext = add(volrow, label("", "detail"))
        self.mute = add(volrow, Gtk.Button())
        self.mute.connect("clicked", self.toggle_mute)
        self.volume = add(volrow, Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1), True)
        volrow.reorder_child(self.volume, 1)
        self.volume.set_draw_value(False)
        self.volume.get_accessible().set_name("Headphone volume")
        self.volume.connect("value-changed", self.set_volume)

        self.listening = add(body, column(8))

        box = add(self.listening, style(column(9), "card"))
        self.mode_title = add(box, label("Noise control", "section"))
        modes = add(box, Gtk.Box(spacing=4))
        self.mode_buttons = {}
        for code, name in MODES.items():
            widget = Gtk.ToggleButton(label="ANC" if code == "anc" else name)
            widget.set_tooltip_text(name)
            widget.get_accessible().set_name(name)
            widget.set_image(Gtk.Image.new_from_file(str(ROOT / "artwork" / f"{code}.svg")))
            widget.set_image_position(Gtk.PositionType.TOP)
            widget.set_always_show_image(True)
            widget.connect("clicked", lambda _, c=code: self.change_listening("mode", c))
            self.mode_buttons[code] = add(modes, widget, True)
        self.listening_divider = add(box, Gtk.Separator())
        game_row = add(box, Gtk.Box(spacing=10))
        self.game_row = game_row
        add(game_row, label("Low-latency mode", "title"), True)
        self.game_switch = add(game_row, Gtk.Switch(valign=Gtk.Align.CENTER))
        self.game_switch.get_accessible().set_name("Low-latency mode")
        self.game_switch.connect("state-set", self.set_setting, "game")
        self.dual_box = add(box, column(4))
        row = add(self.dual_box, Gtk.Box(spacing=10))
        add(row, label("Dual connection", "title"), True)
        self.dual_switch = add(row, Gtk.Switch(valign=Gtk.Align.CENTER))
        self.dual_switch.get_accessible().set_name("Dual connection")
        self.dual_switch.set_tooltip_text("Allow two devices to connect at the same time")
        self.dual_switch.connect("state-set", self.set_setting, "dual")
        self.dual_hosts = add(self.dual_box, label("", "detail"))
        self.dual_hosts.set_line_wrap(True)
        self.dual_hosts.set_max_width_chars(44)
        self.manage_hosts = add(self.dual_box, button("Manage devices…", self.manage_devices))
        self.listening_note = add(box, label("", "detail"))
        self.listening_note.set_line_wrap(True)
        self.retry = add(box, button("Retry listening controls", self.retry_session))
        audio = add(body, column(8))

        card = add(audio, style(column(10), "card"))
        profile_row = add(card, Gtk.Box(spacing=12))
        add(profile_row, label("Audio profile", "title"), True)
        self.profile = add(profile_row, Gtk.ComboBoxText())
        for renderer in self.profile.get_cells():
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            renderer.set_property("max-width-chars", 26)
        self.profile.get_accessible().set_name("Audio profile")
        self.profile.connect("changed", self.set_profile)
        add(card, Gtk.Separator())
        route = add(card, Gtk.Box(spacing=12))
        add(route, label("Sound output", "title"), True)
        self.route = add(route, button("Use headphones", self.set_default))
        self.tools_btn = add(body, button("Device settings & battery history", self.device_tools))
        self.issue = add(body, label("", "issue"))
        self.issue.set_no_show_all(True)
        self.issue.set_line_wrap(True)

    def build_menu(self):
        menu = Gtk.Menu()
        def item(name, callback=None):
            entry = Gtk.MenuItem(label=name)
            if callback:
                entry.connect("activate", callback)
            menu.append(entry)
            return entry
        self.menu_title = item("Bud Desk")
        self.menu_title.set_sensitive(False)
        item("Open Bud Desk", lambda *_: self.window.present())
        self.menu_connection = item("Connect", self.toggle_connection)
        self.menu_mute = item("Mute headphones", self.toggle_mute)
        self.menu_modes = item("Noise control")
        submenu = Gtk.Menu()
        self.mode_items = {}
        for code, name in MODES.items():
            entry = Gtk.MenuItem(label=name)
            entry.connect("activate", lambda _, c=code: self.change_listening("mode", c))
            submenu.append(entry)
            self.mode_items[code] = entry
        self.menu_modes.set_submenu(submenu)
        menu.append(Gtk.SeparatorMenuItem())
        item("Quit Bud Desk", lambda *_: self.quit())
        menu.show_all()
        try:
            self.indicator = Indicator(menu)
        except OSError:
            self.indicator = None

    def close_window(self, *_):
        if self.indicator:
            self.window.hide()
            return True
        return False

    def schedule(self, *_):
        if not self.refresh_id:
            self.refresh_id = GLib.idle_add(self.render)

    def render(self):
        self.refresh_id = 0
        self.syncing = True
        try:
            self.refresh_devices()
            self.refresh_audio()
            self.refresh_listening()
        finally:
            self.syncing = False
        return GLib.SOURCE_REMOVE

    def refresh_devices(self):
        devices = self.devices.list()
        device = next((d for d in devices if d.path == self.preferred), None)
        if device is None:
            default = self.mixer.get_default_sink()
            active_name = default.get_name() if default else ""
            device = next((d for d in devices if d.connected and audio_sink_matches(active_name, d.address)),
                          next(iter(devices), None))
        if (device and device.path) != (self.device and self.device.path):
            self.message("")
        self.device = device
        names = [d.name for d in devices]
        choices = tuple((d.path, d.name if names.count(d.name) == 1 else f"{d.name} · {d.address[-5:]}")
                        for d in sorted(devices, key=lambda d: (d.name.casefold(), d.path)))
        if choices != self.selection_items:
            self.selector.remove_all()
            for path, name in choices:
                self.selector.append(path, name)
            self.selection_items = choices
        if device:
            self.selector.set_active_id(device.path)
        self.selector.set_visible(len(choices) > 1)
        connected = device and device.connected
        charge = device.charge if device else None
        busy = device and device.path in self.pending
        self.name.set_text(device.name if device else "Your headphones")
        self.name.set_tooltip_text(device.name if device else None)
        context = self.state.get_style_context()
        (context.add_class if connected else context.remove_class)("connected")
        self.state.set_text("●  Connected" if connected else "Bluetooth is off" if device and
                            not device.powered else "Paired · Disconnected" if device else
                            "Pair a headset in Bluetooth settings")
        action = ("Working…" if busy else "Disconnect" if connected else
                  "Connect" if device and device.powered else "Bluetooth settings")
        self.forget_btn.set_visible(bool(device))
        self.forget_btn.set_sensitive(bool(device) and not busy)
        self.connect_btn.set_label(action)
        self.connect_btn.set_sensitive(not busy)
        self.menu_connection.set_label(action)
        self.menu_connection.set_sensitive(not busy)
        self.caption.set_text("Reported by your headphones" if charge is not None else
                              "Battery level hasn’t been reported." if connected else
                              "Connect your headphones to see their charge.")

    def display_charge(self, charge):
        value = f"{charge}%" if charge is not None else ""
        self.reading.set_text(value or "—")
        self.meter.set_value(round(charge * 24 / 100) if value else 0)
        context = self.meter.get_style_context()
        (context.add_class if value and charge <= 20 else context.remove_class)("lowcharge")
        title = self.device.name if self.device else "Bud Desk"
        self.menu_title.set_label(title + " · " + (value or self.state.get_text()))
        if self.indicator:
            self.indicator.update(value)

    def refresh_listening(self):
        driver = DRIVERS.get(self.device.driver) if self.device and self.device.connected else None
        key = (self.device.path, driver) if driver else None
        if key != self.session_key:
            if self.session:
                self.session.stopped.set()
            self.paused_player = None
            self.session_key = key
            self.session = None
            self.earbud_state = {}
            self.pending_change = None
            if driver:
                self.session = driver(self.device.address, lambda session, state:
                                      GLib.idle_add(self.receive_listening, session, state))
                if driver is SoundcoreSession:
                    self.session.service = soundcore_service(self.device.services, self.device.name)
                self.session.start()
        state = self.earbud_state
        enabled = bool(state.get("ready") and self.pending_change is None)
        mode = state.get("mode")
        modes = state.get("modes", ())
        has_modes = bool(modes)
        has_game = state.get("game") is not None
        self.mode_title.set_visible(has_modes)
        self.listening_divider.set_visible(has_modes and has_game)
        self.game_row.set_visible(has_game)
        has_dual = state.get("dual") is not None
        self.dual_box.set_visible(has_dual)
        self.dual_switch.set_active(bool(state.get("dual")))
        self.dual_switch.set_sensitive(enabled and has_dual)
        hosts = state.get("hosts")
        if hosts is None:
            status = "Connected devices unavailable"
        elif not hosts:
            status = "No connected devices reported"
        else:
            count = "device" if len(hosts) == 1 else "devices"
            status = f"{len(hosts)} {count} connected · " + ", ".join(hosts)
        self.dual_hosts.set_text(status)
        self.manage_hosts.set_visible(bool(state.get("records")))
        self.manage_hosts.set_sensitive(enabled)
        self.menu_modes.set_visible(has_modes)
        for code, widget in self.mode_buttons.items():
            widget.set_visible(code in modes)
            widget.set_active(code == mode)
            widget.set_sensitive(enabled and mode in modes)
            self.mode_items[code].set_visible(code in modes)
            self.mode_items[code].set_sensitive(enabled and mode in modes and code != mode)
        self.menu_modes.set_sensitive(enabled and mode in modes)
        self.menu_modes.set_label("Noise control" + (" · " + MODES[mode] if mode in MODES else ""))
        self.game_switch.set_active(bool(state.get("game")))
        self.game_switch.set_sensitive(enabled and state.get("game") is not None)
        self.retry.set_visible(bool(state.get("failed")))
        note = state.get("note", "Reading headphone controls…" if driver else "")
        if self.pending_change is not None:
            note = "Waiting for the headphones to confirm…"
        self.listening.set_visible(bool(driver and (note or has_modes or has_game or has_dual)))
        self.listening_note.set_text(note)
        self.listening_note.set_visible(bool(note))
        charge = self.device.charge if self.device else None
        parts = state.get("parts", {})
        levels = [parts[key] for key in ("Left", "Right", "Headphones") if key in parts]
        if charge is None and levels:
            charge = min(levels)
        self.display_charge(charge)
        self.tools_btn.set_visible(bool(self.device))
        alert = self.journal.record(self.device, state)
        if alert:
            notice = Gio.Notification.new(self.device.name + " · Low battery")
            notice.set_body(alert)
            self.send_notification("low-charge", notice)
        self.show_components(parts, charge)

    def show_components(self, parts, charge):
        separate = bool({"Left", "Right", "Case"} & parts.keys())
        self.components.set_visible(separate)
        self.single.set_visible(not separate)
        name = self.device.name.casefold() if self.device else ""
        buds = "airpods max" not in name and any(
            tag in name for tag in ("buds", "airpods", "earphones", "enco air", "enco free", "wf-"))
        self.headphone_art.set_visible(not buds)
        self.bud_art.set_visible(buds)
        self.caption.set_visible(charge is None or separate)
        if not separate:
            return
        for key, (tile, reading, gauge) in self.part_widgets.items():
            value = parts.get(key)
            text = f"{value}%" if value is not None else "—"
            reading.set_text(text)
            gauge.set_fraction(value / 100 if value is not None else 0)
            css = gauge.get_style_context()
            if value is not None and value <= 20:
                css.add_class("lowcharge")
            else:
                css.remove_class("lowcharge")
            status = text if value is not None else "Not reported"
            tile.set_tooltip_text(f"{key} battery: {status}")
            gauge.get_accessible().set_description(status)
        if "Left" in parts or "Right" in parts:
            self.caption.set_visible(False)
        elif charge is not None:
            self.caption.set_text(f"Headphones · {charge}%")

    def pause_player(self):
        self.paused_player = None
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            names = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                  "org.freedesktop.DBus", "ListNames", None, None,
                                  Gio.DBusCallFlags.NONE, 500, None).unpack()[0]
            for name in names:
                if not name.startswith("org.mpris.MediaPlayer2."):
                    continue
                player = Gio.DBusProxy.new_sync(bus, Gio.DBusProxyFlags.DO_NOT_AUTO_START,
                    None, name, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", None)
                status = player.get_cached_property("PlaybackStatus")
                if status and status.unpack() == "Playing":
                    player.call_sync("Pause", None, Gio.DBusCallFlags.NONE, 500, None)
                    self.paused_player = player
                    break
        except GLib.Error:
            self.paused_player = None

    def resume_player(self):
        player, self.paused_player = self.paused_player, None
        status = player.get_cached_property("PlaybackStatus")
        if status and status.unpack() == "Paused":
            player.call("Play", None, Gio.DBusCallFlags.NONE, 500, None, None)

    def receive_listening(self, session, state):
        if self.session is session:
            if (self.journal.auto_pause and self.device and self.sink and
                    self.sink == self.mixer.get_default_sink() and "worn" in state):
                previous = self.earbud_state.get("worn")
                if previous and not state["worn"]:
                    self.pause_player()
                elif previous == 0 and state["worn"] and self.paused_player:
                    self.resume_player()
            self.earbud_state = state
            if state["failed"] or state["completed"] == self.pending_change:
                self.pending_change = None
            self.schedule()
        return GLib.SOURCE_REMOVE

    def retry_session(self, *_):
        if self.session:
            self.session.stopped.set()
        self.session_key = None
        self.session = None
        self.schedule()

    def set_setting(self, widget, value, kind):
        if self.syncing:
            return False
        self.change_listening(kind, value)
        return True

    def change_listening(self, kind, value):
        if self.syncing or self.pending_change is not None or not self.session:
            return
        state = self.earbud_state
        if kind == "mode" and value not in state.get("modes", ()):
            return
        if state.get("ready") and state.get(kind) is not None and state[kind] != value:
            self.pending_change = state["completed"] + 1
            self.session.commands.put((kind, value))
        self.render()

    def refresh_audio(self):
        device = self.device
        self.sink = None
        if device and device.connected:
            sinks = [s for s in self.mixer.get_sinks() if audio_sink_matches(s.get_name(), device.address)]
            default = self.mixer.get_default_sink()
            self.sink = default if default in sinks else next(iter(sinks), None)
        sink = self.sink
        if sink != self.watched_sink:
            if self.watched_sink:
                self.watched_sink.disconnect(self.sink_handler)
            self.watched_sink = sink
            if sink:
                self.sink_handler = sink.connect("notify", self.schedule)
        self.card = next((card for card in self.mixer.get_cards()
                          if sink and card.get_index() == sink.get_card_index()), None)
        self.volume.set_sensitive(bool(sink))
        self.mute.set_sensitive(bool(sink))
        muted = sink and sink.get_is_muted()
        mute_action = "Unmute headphones" if muted else "Mute headphones"
        self.mute.set_tooltip_text(mute_action)
        self.mute.get_accessible().set_name(mute_action)
        self.mute.set_image(icon("audio-volume-muted-symbolic" if muted else "audio-volume-high-symbolic"))
        self.menu_mute.set_label(mute_action)
        self.menu_mute.set_sensitive(bool(sink))
        volume = round(100 * sink.get_volume() / self.mixer.get_vol_max_norm()) if sink else 0
        self.volume.set_value(min(volume, 100))
        self.voltext.set_text(("Muted" if muted else f"{volume}%") if sink else "—")
        is_default = bool(sink and self.mixer.get_default_sink() == sink)
        self.route.set_label("Default output" if is_default else "Use headphones")
        self.route.set_sensitive(bool(sink) and not is_default)
        choices = tuple((p.profile, p.human_profile or p.profile)
                        for p in self.card.get_profiles() if p.n_sinks > 0) if self.card else ()
        if choices != self.profile_items or not self.profile.get_model().iter_n_children(None):
            self.profile.remove_all()
            for key, description in choices or (("", "Unavailable"),):
                self.profile.append(key, description)
            self.profile_items = choices
        if choices:
            self.profile.set_active_id(self.card.props.profile)
        else:
            self.profile.set_active(0)
        self.profile.set_sensitive(len(choices) > 1)

    def select_device(self, combo):
        if not self.syncing:
            self.preferred = combo.get_active_id()
            self.render()

    def message(self, text):
        self.issue.set_text(text)
        self.issue.set_visible(bool(text))

    def settings(self, panel):
        try:
            Gio.Subprocess.new(["gnome-control-center", panel], Gio.SubprocessFlags.NONE)
        except GLib.Error as error:
            self.message(error.message)

    def confirm_remove(self, question, detail):
        dialog = Gtk.MessageDialog(transient_for=self.window, modal=True,
                                   message_type=Gtk.MessageType.QUESTION, text=question)
        dialog.format_secondary_text(detail)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        action = dialog.add_button("Remove", Gtk.ResponseType.ACCEPT)
        action.get_style_context().add_class("destructive-action")
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.ACCEPT

    def remove_local(self, *_):
        device = self.device
        if not device or device.path in self.pending:
            return
        if not self.confirm_remove(f"Remove {device.name} from Ubuntu?",
                                   f"Ubuntu will forget the pairing with {device.address}. "
                                   "Pair the headphones again to reconnect."):
            return
        if not self.device or self.device.path != device.path or device.path in self.pending:
            return
        proxy = self.devices.manager.get_interface(device.path, DEVICE)
        adapter_path = prop(proxy, "Adapter")
        if not adapter_path:
            self.schedule()
            return
        adapter = self.devices.manager.get_interface(adapter_path, ADAPTER)
        if adapter:
            self.pending.add(device.path)
            adapter.call("RemoveDevice", GLib.Variant("(o)", (device.path,)),
                         Gio.DBusCallFlags.NONE, 15000, None, self.removal_done, device)
            self.schedule()

    def removal_done(self, proxy, result, device):
        self.pending.discard(device.path)
        try:
            proxy.call_finish(result)
        except GLib.Error as error:
            Gio.DBusError.strip_remote_error(error)
            self.message(f"Couldn’t remove {device.name} from Ubuntu ({error.message}).")
        self.schedule()

    def device_tools(self, *_):
        device, session, state = self.device, self.session, self.earbud_state
        if not device:
            return
        dialog = Gtk.Dialog(title="Device settings", transient_for=self.window, modal=True)
        dialog.set_default_size(460, 450)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Save", Gtk.ResponseType.ACCEPT)
        body = dialog.get_content_area()
        body.set_border_width(16)
        body.set_spacing(10)
        settings = list(self.journal.controls(state))
        setting = add(body, Gtk.ComboBoxText())
        choice = add(body, Gtk.ComboBoxText())
        setting.get_accessible().set_name("Control")
        choice.get_accessible().set_name("Value")
        for _, title, _, _ in settings:
            setting.append_text(title)

        def populate(combo):
            _, _, current, options = settings[combo.get_active()]
            choice.remove_all()
            for text in options.values():
                choice.append_text(text)
            if current in options:
                choice.set_active(list(options).index(current))

        setting.connect("changed", populate)
        setting.set_active(0)
        scroll = add(body, Gtk.ScrolledWindow(), True)
        history = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        history.get_buffer().set_text(self.journal.describe(device, state))
        scroll.add(history)
        if state.get("ready") and state.get("find") is False:
            add(body, button("Find my earbuds · Play tone", lambda *_: dialog.response(2)))
        dialog.show_all()
        result = dialog.run()
        key, _, _, options = settings[setting.get_active()]
        index = choice.get_active()
        dialog.destroy()
        if result == 2:
            question = Gtk.MessageDialog(transient_for=self.window, modal=True,
                message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.YES_NO,
                text="Remove both earbuds from your ears. Play a loud tone for four seconds?")
            question.set_default_response(Gtk.ResponseType.NO)
            confirmed = question.run() == Gtk.ResponseType.YES
            question.destroy()
            if not confirmed:
                return
        elif result != Gtk.ResponseType.ACCEPT or index < 0:
            return
        if not self.device or device.path != self.device.path or session is not self.session:
            self.message("Device changed. Reopen settings.")
            return
        if result == 2:
            self.change_listening("find", True)
        elif key == "auto_pause":
            self.paused_player = None
            self.journal.auto_pause = list(options)[index]
            self.journal.save()
        elif key == "threshold":
            self.journal.set_threshold(list(options)[index])
        else:
            self.change_listening(key, list(options)[index])

    def manage_devices(self, *_):
        session = self.session
        records = self.earbud_state.get("records") or ()
        if not records or not self.device:
            return
        headset = self.device.name
        dialog = Gtk.Dialog(title="Manage devices", transient_for=self.window, modal=True)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        box = dialog.get_content_area()
        box.set_border_width(16)
        box.set_spacing(8)
        picker = add(box, Gtk.ComboBoxText())
        picker.get_accessible().set_name("Paired device")
        for h in records:
            status = "Connected" if h.connected else "Saved"
            picker.append_text(f"{h.name} · {h.address[:2][::-1].hex().upper()} · {status}")
        detail = add(box, label("", "detail"))
        detail.set_line_wrap(True)
        detail.set_max_width_chars(48)
        remove = dialog.add_button("Remove device…", Gtk.ResponseType.ACCEPT)
        def select(*_):
            h = records[picker.get_active()]
            supported = self.earbud_state.get("can_forget") and not h.local
            remove.set_sensitive(bool(supported))
            if h.local:
                text = "Use “Remove headphones from Ubuntu” in the main panel to forget this computer’s pairing."
            elif supported:
                text = "Remove this device from the headphones’ saved pairings."
            else:
                text = f"On {h.name}, open Bluetooth settings, select {headset}, then choose Forget or Remove."
            detail.set_text(text)
        picker.connect("changed", select)
        picker.set_active(0)
        dialog.show_all()
        result = dialog.run()
        host = records[picker.get_active()]
        dialog.destroy()
        if result != Gtk.ResponseType.ACCEPT or session is not self.session or host.local:
            return
        if not self.confirm_remove(f"Remove {host.name} from {headset}?",
                                   "This device will need to pair with the headphones again."):
            return
        if session is self.session and self.pending_change is None and self.earbud_state.get("ready"):
            self.pending_change = self.earbud_state["completed"] + 1
            session.commands.put(("forget", host.address))
            self.render()

    def toggle_connection(self, *_):
        device = self.device
        if not device or not device.powered:
            self.settings("bluetooth")
            return
        if device.path in self.pending:
            return
        proxy = self.devices.manager.get_interface(device.path, DEVICE)
        if not proxy:
            self.schedule()
            return
        self.message("")
        self.pending.add(device.path)
        method = "Disconnect" if device.connected else "Connect"
        proxy.call(method, None, Gio.DBusCallFlags.NONE, 45000, None,
                   self.connection_done, (device.path, method))
        self.schedule()

    def connection_done(self, proxy, result, action):
        path, method = action
        self.pending.discard(path)
        try:
            proxy.call_finish(result)
        except GLib.Error as error:
            if self.device and self.device.path == path:
                Gio.DBusError.strip_remote_error(error)
                self.message(f"{method} failed ({error.message}). Check that the headphones are awake and nearby.")
                self.window.present()
        self.schedule()

    def toggle_mute(self, *_):
        if self.sink and not self.sink.change_is_muted(not self.sink.get_is_muted()):
            self.message("Ubuntu couldn’t change the headphone mute setting.")
        self.schedule()

    def set_volume(self, scale):
        if not self.syncing and self.sink:
            target = round(scale.get_value() * self.mixer.get_vol_max_norm() / 100)
            if self.sink.set_volume(target) and not self.sink.push_volume():
                self.message("Ubuntu couldn’t change the headphone volume.")
            self.schedule()

    def set_profile(self, combo):
        if not self.syncing and self.card and combo.get_active_id():
            if not self.card.change_profile(combo.get_active_id()):
                self.message("Ubuntu couldn’t switch the audio profile.")
            self.schedule()

    def set_default(self, *_):
        if self.sink and not self.mixer.set_default_sink(self.sink):
            self.message("Ubuntu couldn’t switch the sound output.")
        self.schedule()


if __name__ == "__main__":
    GLib.set_application_name("Bud Desk")
    GLib.set_prgname(APP_ID)
    sys.exit(Panel().run(sys.argv))
