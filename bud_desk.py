#!/usr/bin/python3
import sys
import threading
import webbrowser

from gtk_runtime import Gio, GLib, Gtk, Gvc
from devices import Devices, audio_sink_matches
from airpods import AirPodsSession
from windows.galaxy import GalaxySession
from windows.bud_tools import Journal
from windows.soundcore import SoundcoreSession, service as soundcore_service
from listening import MODES
from oneplus import Session as HeyMelodySession
from panels_gtk import ROOT, WindowPanels, icon
from windows.updates import available_update, CHECK_INTERVAL_SECONDS, RELEASES_URL
from device_actions_gtk import DeviceActions


APP_ID = "io.github.buddesk.Panel"
DRIVERS = {"soundcore": SoundcoreSession, "galaxy": GalaxySession, "apple": AirPodsSession, "heymelody": HeyMelodySession}


class Panel(WindowPanels, DeviceActions, Gtk.Application):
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
        self.notified_update = None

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
            GLib.timeout_add_seconds(3, self.start_update_check, False)
            GLib.timeout_add_seconds(CHECK_INTERVAL_SECONDS, self.start_update_check, True)
        self.window.present()

    def start_update_check(self, repeat):
        def check():
            version = available_update(ROOT)
            if version:
                GLib.idle_add(self.notify_update, version)
        threading.Thread(target=check, daemon=True).start()
        return repeat

    def notify_update(self, version):
        if self.notified_update == version:
            return GLib.SOURCE_REMOVE
        self.notified_update = version
        dialog = Gtk.MessageDialog(transient_for=self.window, modal=False,
            message_type=Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.NONE,
            text=f"Bud Desk {version} is available")
        dialog.format_secondary_text("Download the update from the official GitHub releases page.")
        dialog.add_button("Later", Gtk.ResponseType.CANCEL)
        dialog.add_button("View release", Gtk.ResponseType.ACCEPT)

        def respond(widget, response):
            widget.destroy()
            if response == Gtk.ResponseType.ACCEPT:
                webbrowser.open(RELEASES_URL)
        dialog.connect("response", respond)
        dialog.show()
        return GLib.SOURCE_REMOVE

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

    def message(self, text):
        self.issue.set_text(text)
        self.issue.set_visible(bool(text))


if __name__ == "__main__":
    GLib.set_application_name("Bud Desk")
    GLib.set_prgname(APP_ID)
    sys.exit(Panel().run(sys.argv))
