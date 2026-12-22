"""Device, audio and player actions for the GTK panel."""
from gtk_runtime import Gio, GLib
from devices import DEVICE, ADAPTER, prop


class DeviceActions:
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

    def select_device(self, combo):
        if not self.syncing:
            self.preferred = combo.get_active_id()
            self.render()

    def settings(self, panel):
        try:
            Gio.Subprocess.new(["gnome-control-center", panel], Gio.SubprocessFlags.NONE)
        except GLib.Error as error:
            self.message(error.message)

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
