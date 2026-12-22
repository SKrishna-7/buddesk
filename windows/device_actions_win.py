"""Device and audio actions for the Windows panel."""
import os
import sys
import threading
from PySide6.QtWidgets import QMessageBox


def open_windows_settings(page):
    uri = f"ms-settings:{page}"
    if sys.platform == "win32":
        os.startfile(uri)
    else:
        raise OSError(f"Cannot open {uri} on {sys.platform}.")


class DeviceActions:
    def receive_listening(self, session, state):
        if self.session is session:
            self.earbud_state = state
            if state.get("failed") or state.get("completed") == self.pending_change:
                self.pending_change = None
            self.refresh_all()

    def retry_session(self):
        self.stop_session()
        self.refresh_all()

    def set_setting(self, kind, value):
        if not self.syncing:
            self.change_listening(kind, bool(value))

    def change_listening(self, kind, value):
        if self.syncing or self.pending_change is not None or not self.session:
            return
        state = self.earbud_state
        if kind == "mode" and value not in state.get("modes", ()):
            return
        if state.get("ready") and state.get(kind) is not None and state[kind] != value:
            self.pending_change = state["completed"] + 1
            self.session.commands.put((kind, value))
        self.refresh_all()

    def select_device(self, index):
        if not self.syncing and index >= 0:
            self.preferred = self.selector.itemData(index)
            self.selected_endpoint_id = None
            self.refresh_all()

    def set_volume(self, value):
        if self.syncing or not self.current_endpoint:
            return
        if not self.audio.set_volume(self.current_endpoint.endpoint_id, value):
            self.show_message("Windows couldn’t change the headphone volume.")
        self.vol_text.setText(f"{value}%")

    def toggle_mute(self):
        ep = self.current_endpoint
        if not ep:
            return
        _, muted = self.audio.get_volume_and_mute(ep.endpoint_id)
        if not self.audio.set_mute(ep.endpoint_id, not muted):
            self.show_message("Windows couldn’t change the headphone mute setting.")
        self.refresh_all()

    def set_profile(self, index):
        if self.syncing or index < 0:
            return
        endpoint_id = self.profile_combo.itemData(index)
        if not endpoint_id:
            return
        self.selected_endpoint_id = endpoint_id
        ep = next((e for e in self.endpoints if e.endpoint_id == endpoint_id), None)
        if ep and not self.audio.set_default(endpoint_id, include_communications=ep.is_handsfree):
            self.show_message("Windows couldn’t switch the audio profile.")
        self.refresh_all()

    def set_default_output(self):
        ep = self.current_endpoint
        if not ep:
            return
        if not self.audio.set_default(ep.endpoint_id, include_communications=ep.is_handsfree):
            self.show_message("Windows couldn’t switch the default sound output.")
        self.refresh_all()

    def open_settings(self, page):
        try:
            open_windows_settings(page)
        except OSError as error:
            self.show_message(str(error))

    def toggle_connection(self):
        device = self.device
        if not device or not device.powered:
            self.open_settings("bluetooth")
            return
        if device.path in self.pending:
            return
        self.show_message("")
        self.pending.add(device.path)
        target_connect = not device.connected
        action_name = "Connect" if target_connect else "Disconnect"
        self.refresh_all()

        def worker():
            err = ""
            try:
                self.devices_backend.set_connected(device.address, target_connect)
            except OSError as error:
                err = f"{action_name} failed ({error}). Check that the headphones are awake and nearby."
            self.bridge.action_finished.emit(action_name, device.path, err)

        threading.Thread(target=worker, daemon=True).start()

    def remove_local(self):
        device = self.device
        if not device or device.path in self.pending:
            return
        answer = QMessageBox.question(
            self,
            "Remove headphones",
            f"Remove {device.name} from Windows?\n\n"
            f"Windows will forget the pairing with {device.address}. "
            "Pair the headphones again to reconnect.",
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if answer != QMessageBox.Yes:
            return
        self.pending.add(device.path)
        self.refresh_all()

        def worker():
            err = ""
            try:
                self.devices_backend.remove_device(device.address)
            except OSError as error:
                err = f"Couldn’t remove {device.name} from Windows ({error})."
            self.bridge.action_finished.emit("Remove", device.path, err)

        threading.Thread(target=worker, daemon=True).start()

    def on_action_finished(self, _kind, path, error):
        self.pending.discard(path)
        if error and self.device and self.device.path == path:
            self.show_message(error)
            self.show_and_focus()
        self.refresh_all()
