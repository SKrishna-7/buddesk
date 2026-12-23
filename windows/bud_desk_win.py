#!/usr/bin/env python3
"""Bud Desk for Windows — Bluetooth headphone battery, audio, and listening controls."""
import sys
import threading
import webbrowser
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox
from airpods_meta import AirPodsSession
from audio_win import AudioController
from devices_win import Devices
from galaxy import GalaxySession
from bud_tools import Journal
from soundcore import SoundcoreSession, service as soundcore_service
from oneplus_win import DiscoveredSession, Session as HeyMelodySession
from panels_win import ROOT, WindowPanels
from device_actions_win import DeviceActions
from updates import available_update, CHECK_INTERVAL_SECONDS, RELEASES_URL


DRIVERS = {"soundcore": SoundcoreSession, "galaxy": GalaxySession, "apple": AirPodsSession, "heymelody": HeyMelodySession}
SINGLE_INSTANCE_KEY = "BudDeskWindowsInstance"
POLL_INTERVAL_MS = 3000


class SignalBridge(QObject):
    """Marshals background worker events safely onto the Qt UI thread."""

    update_available = Signal(str)
    listening_update = Signal(object, dict)
    action_finished = Signal(str, str, str)  # (kind, device_path, error_message)


class BudDeskWindow(WindowPanels, DeviceActions, QMainWindow):
    def __init__(self, devices=None, audio=None):
        super().__init__()
        self.setWindowTitle("Bud Desk")
        self.setMinimumWidth(490)
        self.resize(520, min(810, self.screen().availableGeometry().height() - 70))

        icon_path = ROOT / "bud-desk.ico"
        if not icon_path.exists():
            icon_path = ROOT / "bud-desk.svg"
        self.app_icon = QIcon(str(icon_path)) if icon_path.exists() else QIcon()
        if not self.app_icon.isNull():
            self.setWindowIcon(self.app_icon)

        self.devices_backend = devices if devices is not None else Devices()
        self.audio = audio if audio is not None else AudioController()

        self.bridge = SignalBridge()
        self.bridge.listening_update.connect(self.receive_listening)
        self.bridge.action_finished.connect(self.on_action_finished)
        self.bridge.update_available.connect(self.notify_update)
        self.notified_update = None

        self.syncing = False
        self.quitting = False
        self.journal = Journal()
        self.pending = set()
        self.preferred = None
        self.selected_endpoint_id = None
        self.selection_items = ()
        self.profile_items = ()
        self.device = None
        self.endpoints = ()
        self.current_endpoint = None
        self.session = None
        self.session_key = None
        self.earbud_state = {}
        self.pending_change = None

        self._build_ui()
        self._build_tray()

        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(POLL_INTERVAL_MS)
        self.poll_timer.timeout.connect(self.refresh_all)
        self.poll_timer.start()

        self.refresh_all()
        if not self.device:
            self.resize(self.width(), min(540, self.height()))

    def start_update_checks(self):
        QTimer.singleShot(3000, self.check_update)
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(self.check_update)
        self.update_timer.start(CHECK_INTERVAL_SECONDS * 1000)

    def check_update(self):
        def check():
            version = available_update(ROOT)
            if version and not self.quitting:
                self.bridge.update_available.emit(version)
        threading.Thread(target=check, daemon=True).start()

    def notify_update(self, version):
        if self.quitting or self.notified_update == version:
            return
        self.notified_update = version
        dialog = QMessageBox(QMessageBox.Information, "Bud Desk update",
                             f"Bud Desk {version} is available. Download it from GitHub.",
                             parent=self)
        view = dialog.addButton("View release", QMessageBox.AcceptRole)
        dialog.addButton("Later", QMessageBox.RejectRole)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.finished.connect(lambda _: webbrowser.open(RELEASES_URL)
                                if dialog.clickedButton() is view else None)
        dialog.open()

    def show_and_focus(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if self.tray and not self.quitting:
            self.hide()
            event.ignore()
            return
        self.stop_session()
        if self.tray:
            self.tray.hide()
        event.accept()

    def quit_app(self):
        self.quitting = True
        self.stop_session()
        if self.tray:
            self.tray.hide()
        QApplication.quit()

    def stop_session(self):
        if self.session:
            self.session.stopped.set()
            self.session = None
        self.session_key = None

    def show_message(self, text):
        self.issue_label.setText(text)
        self.issue_label.setVisible(bool(text))

    def refresh_all(self):
        self.syncing = True
        try:
            with self.audio.snapshot():
                self._refresh_devices()
                self._refresh_audio()
            self._refresh_listening()
        finally:
            self.syncing = False

    def _refresh_devices(self):
        devices = self.devices_backend.list(self.audio.render_endpoints(), self.show_all_devices.isChecked())
        self.apple_count = sum(d.connected and d.driver == "apple" for d in devices)
        device = next((d for d in devices if d.path == self.preferred), None)
        if device is None:
            default_id = self.audio.default_endpoint_id()
            matched_default = None
            if default_id:
                for cand in devices:
                    if not cand.connected:
                        continue
                    eps = self.audio.endpoints_for_device(cand.name, cand.address)
                    if any(ep.endpoint_id == default_id for ep in eps):
                        matched_default = cand
                        break
            device = matched_default or next(iter(devices), None)

        if (device and device.path) != (self.device and self.device.path):
            self.selected_endpoint_id = None
            self.show_message(self.devices_backend.last_error or self.audio.last_error or "")
        self.device = device
        if device is None and self.devices_backend.last_error:
            self.show_message(self.devices_backend.last_error)

        names = [d.name for d in devices]
        choices = tuple(
            (d.path, d.name if names.count(d.name) == 1 else f"{d.name} · {d.address[-5:]}")
            for d in sorted(devices, key=lambda d: (d.name.casefold(), d.path))
        )
        if choices != self.selection_items:
            self.selector.clear()
            for path, label in choices:
                self.selector.addItem(label, path)
            self.selection_items = choices
        if device:
            idx = self.selector.findData(device.path)
            if idx >= 0:
                self.selector.setCurrentIndex(idx)
        self.selector.setVisible(len(choices) > 1)

        connected = bool(device and device.connected)
        busy = bool(device and device.path in self.pending)
        charge = device.charge if device else None

        self.name_label.setText(self.name_label.fontMetrics().elidedText(
            device.name, Qt.ElideRight, max(240, self.width() - 195)
        ) if device else "Your headphones")
        self.name_label.setToolTip(device.name if device else "")
        if connected:
            status = "●  Connected"
        elif device and not device.powered:
            status = "Bluetooth is off"
        elif device:
            status = "Paired · Disconnected"
        else:
            status = "Pair a headset in Bluetooth settings"
        self.state_label.setText(status)
        self.state_label.setStyleSheet("color: #86deb0" if connected else "")

        action = (
            "Working…"
            if busy
            else "Disconnect"
            if connected
            else "Connect"
            if device and device.powered
            else "Bluetooth settings"
        )
        self.connect_btn.setText(action)
        self.connect_btn.setEnabled(not busy)
        self.forget_btn.setVisible(bool(device))
        self.forget_btn.setEnabled(bool(device) and not busy)

        self.caption_label.setText(
            "Reported by Windows Bluetooth"
            if charge is not None
            else "Battery level hasn’t been reported."
            if connected
            else "Connect your headphones to see their charge."
        )

    def _refresh_audio(self):
        device = self.device
        default_id = self.audio.default_endpoint_id()
        if device and device.connected:
            self.endpoints = tuple(self.audio.endpoints_for_device(device.name, device.address))
        else:
            self.endpoints = ()

        ep = next((e for e in self.endpoints if e.endpoint_id == self.selected_endpoint_id), None)
        if ep is None:
            ep = next((e for e in self.endpoints if e.endpoint_id == default_id), None)
        if ep is None and self.endpoints:
            ep = self.endpoints[0]
        self.current_endpoint = ep
        if ep:
            self.selected_endpoint_id = ep.endpoint_id

        choices = tuple((e.endpoint_id, e.profile_label) for e in self.endpoints)
        if choices != self.profile_items or self.profile_combo.count() == 0:
            self.profile_combo.clear()
            for ep_id, label in choices or (("", "Unavailable"),):
                self.profile_combo.addItem(label, ep_id)
            self.profile_items = choices
        if ep:
            idx = self.profile_combo.findData(ep.endpoint_id)
            if idx >= 0:
                self.profile_combo.setCurrentIndex(idx)
        else:
            self.profile_combo.setCurrentIndex(0)
        self.profile_combo.setEnabled(len(choices) > 1)

        if ep:
            level, muted = self.audio.get_volume_and_mute(ep.endpoint_id)
        else:
            level, muted = None, False

        has_audio = bool(ep and level is not None)
        self.volume_slider.setEnabled(has_audio)
        self.mute_btn.setEnabled(has_audio)
        self.volume_slider.setValue(level if has_audio else 0)
        self.vol_text.setText(("Muted" if muted else f"{level}%") if has_audio else "—")
        mute_action = "Unmute headphones" if muted else "Mute headphones"
        self.mute_btn.setText("Unmute" if muted else "Mute")
        self.mute_btn.setToolTip(mute_action)
        self.mute_btn.setAccessibleName(mute_action)

        is_default = bool(ep and default_id and ep.endpoint_id == default_id)
        self.route_btn.setText("Default output" if is_default else "Use headphones")
        self.route_btn.setEnabled(bool(ep) and not is_default)

    def _refresh_listening(self):
        driver = DRIVERS.get(self.device.driver, DiscoveredSession) if self.device and self.device.connected else None
        bridge_name = self.device.name if driver is AirPodsSession and self.apple_count == 1 else ""
        key = (self.device.path, driver, bridge_name) if driver else None
        if key != self.session_key:
            self.stop_session()
            self.session_key = key
            self.earbud_state = {}
            self.pending_change = None
            if driver:
                self.session = driver(
                    self.device.address,
                    lambda sess, st: self.bridge.listening_update.emit(sess, st),
                )
                if driver is AirPodsSession:
                    self.session.device_name = bridge_name
                if driver is SoundcoreSession:
                    self.session.service = soundcore_service(self.device.services, self.device.name)
                self.session.start()

        state = self.earbud_state
        enabled = bool(state.get("ready") and self.pending_change is None)
        mode = state.get("mode")
        modes = state.get("modes", ())
        has_modes = bool(modes)
        has_game = state.get("game") is not None
        has_dual = state.get("dual") is not None

        self.mode_title.setVisible(has_modes)
        self.listening_divider.setVisible(has_modes and (has_game or has_dual))
        self.game_row.setVisible(has_game)
        self.game_switch.setChecked(bool(state.get("game")))
        self.game_switch.setEnabled(enabled and has_game)

        self.dual_box.setVisible(has_dual)
        self.dual_switch.setChecked(bool(state.get("dual")))
        self.dual_switch.setEnabled(enabled and has_dual)
        hosts = state.get("hosts")
        if hosts is None:
            host_text = "Connected devices unavailable"
        elif not hosts:
            host_text = "No connected devices reported"
        else:
            unit = "device" if len(hosts) == 1 else "devices"
            host_text = f"{len(hosts)} {unit} connected · " + ", ".join(hosts)
        self.dual_hosts.setText(host_text)
        self.manage_hosts_btn.setVisible(bool(state.get("records")))
        self.manage_hosts_btn.setEnabled(enabled)

        for code, btn in self.mode_buttons.items():
            btn.setVisible(code in modes)
            btn.setChecked(code == mode)
            btn.setEnabled(enabled and mode in modes)

        self.retry_btn.setVisible(bool(state.get("failed")))
        note = state.get("note", "Reading headphone controls…" if driver else "")
        if self.pending_change is not None:
            note = "Waiting for the headphones to confirm…"
        self.listening_note.setText(note)
        self.listening_note.setVisible(bool(note))
        self.listening_section.setVisible(bool(driver and (note or has_modes or has_game or has_dual)))

        charge = self.device.charge if self.device else None
        parts = state.get("parts", {})
        separate = any(key in parts for key in self.component_widgets)
        if charge is None and "Headphones" in parts:
            charge = parts["Headphones"]
        self.single.setVisible(not separate)
        name = self.device.name.casefold() if self.device else ""
        buds = "airpods max" not in name and any(
            tag in name for tag in ("buds", "airpods", "earphones", "enco air", "enco free", "wf-"))
        self.headphone_art.setVisible(not buds)
        self.bud_art.setVisible(buds)
        self.parts_row.setVisible(separate)
        self.caption_label.setVisible(charge is None and not separate)
        if separate:
            for key, (label, meter) in self.component_widgets.items():
                level = parts.get(key)
                label.setText(f"{level}%" if level is not None else "—")
                meter.set_level(level)
            if charge is None:
                charge = min((parts[k] for k in ("Left", "Right", "Headphones")
                              if parts.get(k) is not None), default=None)
            elif not any(key in parts for key in ("Left", "Right")):
                self.caption_label.setText(f"Headphones · {charge}%")
                self.caption_label.show()

        self.tools_btn.setVisible(bool(self.device))
        alert = self.journal.record(self.device, state)
        if alert:
            if self.tray:
                self.tray.showMessage(self.device.name + " · Low battery", alert)
            else:
                self.show_message("Low battery · " + alert)
        self._display_charge(charge, modes, mode, enabled)

    def _display_charge(self, charge, modes, active_mode, modes_enabled):
        text = f"{charge}%" if charge is not None else "—"
        self.reading_label.setText(text)
        self.battery_bar.set_level(charge)
        if self.tray:
            title_head = self.device.name if self.device else "Bud Desk"
            suffix = text if charge is not None else self.state_label.text()
            self.tray.update_state(
                title=f"{title_head} · {suffix}",
                charge=charge,
                connection_label=self.connect_btn.text(),
                connection_enabled=self.connect_btn.isEnabled(),
                mute_label=self.mute_btn.toolTip() or "Mute headphones",
                mute_enabled=self.mute_btn.isEnabled(),
                modes=modes,
                active_mode=active_mode,
                modes_enabled=modes_enabled,
            )


def _notify_existing_instance():
    sock = QLocalSocket()
    sock.connectToServer(SINGLE_INSTANCE_KEY)
    if sock.waitForConnected(250):
        sock.write(b"SHOW")
        sock.flush()
        sock.waitForBytesWritten(250)
        sock.disconnectFromServer()
        return True
    return False


def main(argv=None):
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("io.github.buddesk.Panel")
        except Exception:
            pass
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Bud Desk")
    app.setQuitOnLastWindowClosed(False)

    if _notify_existing_instance():
        return 0

    qss_path = ROOT / "style.qss"
    if qss_path.exists():
        app.setStyleSheet(qss_path.read_text(encoding="utf-8"))

    window = BudDeskWindow()

    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
    server = QLocalServer()
    if server.listen(SINGLE_INSTANCE_KEY):
        def on_new_connection():
            conn = server.nextPendingConnection()
            if conn:
                conn.readAll()
                conn.disconnectFromServer()
            window.show_and_focus()
        server.newConnection.connect(on_new_connection)

    window.show()
    window.start_update_checks()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
