#!/usr/bin/env python3
"""Bud Desk for Windows — Bluetooth headphone battery, audio, and listening controls."""
import os
from pathlib import Path
import sys
import threading

from PySide6.QtCore import QObject, QSize, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap, QTransform
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QToolButton,
    QSizePolicy,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QFormLayout,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from airpods_meta import AirPodsSession
from audio_win import AudioController
from devices_win import Devices
from galaxy import GalaxySession
from bud_tools import Journal
from soundcore import SoundcoreSession, service as soundcore_service
from listening import MODES
from oneplus_win import DiscoveredSession, Session as HeyMelodySession
from tray_win import TrayIcon

DRIVERS = {"soundcore": SoundcoreSession, "galaxy": GalaxySession, "apple": AirPodsSession, "heymelody": HeyMelodySession}
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
SINGLE_INSTANCE_KEY = "BudDeskWindowsInstance"
POLL_INTERVAL_MS = 3000


def _divider():
    line = QFrame()
    line.setObjectName("divider")
    line.setFrameShape(QFrame.HLine)
    return line


def _label(text="", obj_name=None, wrap=False):
    widget = QLabel(text)
    if obj_name:
        widget.setObjectName(obj_name)
    widget.setWordWrap(wrap)
    return widget


class BatteryBar(QWidget):
    """24-segment discrete battery meter matching Bud Desk's hero card."""

    SEGMENTS = 24

    def __init__(self, parent=None):
        super().__init__(parent)
        self._value = 0
        self._low = False
        self.setFixedHeight(6)
        self.setAccessibleName("Headphone battery")

    def set_level(self, charge):
        if charge is None:
            self._value = 0
            self._low = False
        else:
            clamped = max(0, min(100, int(charge)))
            self._value = round(clamped * self.SEGMENTS / 100)
            self._low = clamped <= 20
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        gap = 2
        total_w = self.width()
        seg_w = max(2.0, (total_w - gap * (self.SEGMENTS - 1)) / self.SEGMENTS)
        h = self.height()
        empty = QColor("#424348")
        filled = QColor("#ffce87") if self._low else QColor("#ff814e")

        painter.setPen(Qt.NoPen)
        for i in range(self.SEGMENTS):
            x = i * (seg_w + gap)
            painter.setBrush(filled if i < self._value else empty)
            painter.drawRoundedRect(QRectF(x, 0, seg_w, h), 2.0, 2.0)
        painter.end()


class ToggleSwitch(QWidget):
    """Clean pill toggle switch styled to match Bud Desk's palette."""

    toggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._checked = False
        self._enabled = True
        self.setFixedSize(44, 24)
        self.setCursor(Qt.PointingHandCursor)

    def isChecked(self):
        return self._checked

    def setChecked(self, value):
        value = bool(value)
        if self._checked != value:
            self._checked = value
            self.update()

    def setEnabled(self, enabled):
        self._enabled = bool(enabled)
        self.setCursor(Qt.PointingHandCursor if self._enabled else Qt.ArrowCursor)
        super().setEnabled(enabled)
        self.update()

    def mouseReleaseEvent(self, event):
        if self._enabled and event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            self._checked = not self._checked
            self.update()
            self.toggled.emit(self._checked)
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        if not self._enabled:
            track = QColor("#333438") if not self._checked else QColor("#9e5233")
            knob = QColor("#f4f6f3")
        elif self._checked:
            track = QColor("#ff7843")
            knob = QColor("#ffffff")
        else:
            track = QColor("#505158")
            knob = QColor("#ffffff")

        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, self.width(), self.height()), 12, 12)
        painter.fillPath(path, track)

        knob_d = 18
        x = self.width() - knob_d - 3 if self._checked else 3
        painter.setPen(Qt.NoPen)
        painter.setBrush(knob)
        painter.drawEllipse(QRectF(x, 3, knob_d, knob_d))
        painter.end()


class SignalBridge(QObject):
    """Marshals background worker events safely onto the Qt UI thread."""

    listening_update = Signal(object, dict)
    action_finished = Signal(str, str, str)  # (kind, device_path, error_message)


def open_windows_settings(page):
    uri = f"ms-settings:{page}"
    if sys.platform == "win32":
        os.startfile(uri)
    else:
        raise OSError(f"Cannot open {uri} on {sys.platform}.")


class BudDeskWindow(QMainWindow):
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

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Header bar
        header = QWidget()
        header.setObjectName("header")
        hlayout = QHBoxLayout(header)
        hlayout.setContentsMargins(20, 12, 20, 12)
        hlayout.setSpacing(10)
        svg_path = ROOT / "bud-desk.svg"
        if svg_path.exists():
            logo = QSvgWidget(str(svg_path))
            logo.setFixedSize(28, 28)
            hlayout.addWidget(logo)
        hlayout.addWidget(_label("Bud Desk", "brand"))
        hlayout.addStretch(1)
        root_layout.addWidget(header)

        # Scrollable body
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("body")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(22, 20, 22, 22)
        layout.setSpacing(16)

        menu = QMenu(header)
        self.show_all_devices = menu.addAction("Show all paired Bluetooth devices")
        self.show_all_devices.setCheckable(True)
        self.show_all_devices.toggled.connect(lambda _: self.refresh_all())
        menu.addSeparator()
        for title, page in (("Bluetooth settings", "bluetooth"), ("Sound settings", "sound")):
            menu.addAction(title, lambda checked=False, p=page: self.open_settings(p))
        menu.addSeparator()
        self.forget_btn = menu.addAction("Remove from Windows…", self.remove_local)
        menu.addAction("Quit Bud Desk", self.quit_app)
        options = QPushButton("•••")
        options.setAccessibleName("Device and app settings")
        options.setObjectName("options")
        options.setMenu(menu)
        hlayout.addWidget(options)

        # Device selector (hidden when <= 1 device)
        self.selector = QComboBox()
        self.selector.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.selector.setAccessibleName("Choose headphones")
        self.selector.currentIndexChanged.connect(self.select_device)
        self.selector.setVisible(False)
        layout.addWidget(self.selector)

        # Device heading row
        head_row = QHBoxLayout()
        head_row.setSpacing(12)
        name_col = QVBoxLayout()
        name_col.setSpacing(3)
        self.name_label = _label("Your headphones", "device", wrap=True)
        self.state_label = _label("", "detail", wrap=True)
        name_col.addWidget(self.name_label)
        name_col.addWidget(self.state_label)
        head_row.addLayout(name_col, 1)

        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setObjectName("primary")
        self.connect_btn.clicked.connect(self.toggle_connection)
        head_row.addWidget(self.connect_btn, 0, Qt.AlignVCenter)
        layout.addLayout(head_row)

        # Hero battery card
        hero = QFrame()
        hero.setObjectName("hero")
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(12, 10, 12, 16)
        hero_layout.setSpacing(9)

        self.parts_row = QWidget()
        parts_layout = QHBoxLayout(self.parts_row)
        parts_layout.setContentsMargins(0, 0, 0, 0)
        self.component_widgets = {}
        assets = ROOT / "artwork"
        if not assets.exists():
            assets = ROOT.parent / "artwork"
        for key, title in (("Left", "Left bud"), ("Case", "Charging case"), ("Right", "Right bud")):
            col = QVBoxLayout()
            col.setSpacing(3)
            picture = QLabel()
            image = QPixmap(str(assets / ("case.svg" if key == "Case" else "earbud.svg")))
            if key == "Right":
                image = image.transformed(QTransform().scale(-1, 1))
            picture.setPixmap(image)
            picture.setScaledContents(True)
            picture.setFixedSize(120, 86)
            col.addWidget(picture, 0, Qt.AlignCenter)
            col.addWidget(_label(title, "detail"), 0, Qt.AlignCenter)
            reading = _label("", "part")
            col.addWidget(reading, 0, Qt.AlignCenter)
            meter = BatteryBar()
            meter.setFixedWidth(94)
            meter.setAccessibleName(title + " battery")
            col.addSpacing(4)
            col.addWidget(meter, 0, Qt.AlignCenter)
            self.component_widgets[key] = (reading, meter)
            parts_layout.addLayout(col, 1)
        hero_layout.addWidget(self.parts_row)

        self.single = QWidget()
        single_layout = QHBoxLayout(self.single)
        single_layout.setContentsMargins(14, 0, 14, 0)
        single_layout.setSpacing(26)
        self.headphone_art = QSvgWidget(str(assets / "headphones.svg"))
        self.headphone_art.setFixedSize(154, 126)
        single_layout.addWidget(self.headphone_art)
        self.bud_art = QSvgWidget(str(assets / "earbud.svg"))
        self.bud_art.setFixedSize(154, 110)
        single_layout.addWidget(self.bud_art)
        levels = QVBoxLayout()
        levels.setSpacing(6)
        levels.addWidget(_label("Headphone battery", "detail"))
        self.reading_label = _label("—", "reading")
        levels.addWidget(self.reading_label)
        self.battery_bar = BatteryBar()
        levels.addWidget(self.battery_bar)
        single_layout.addLayout(levels, 1)
        hero_layout.addWidget(self.single)
        self.caption_label = _label("", "caption", wrap=True)
        self.caption_label.setAlignment(Qt.AlignCenter)
        hero_layout.addWidget(self.caption_label)
        layout.addWidget(hero)

        # Listening controls section
        self.listening_section = QWidget()
        lsec_layout = QVBoxLayout(self.listening_section)
        lsec_layout.setContentsMargins(0, 0, 0, 0)
        lsec_layout.setSpacing(8)


        lcard = QFrame()
        lcard.setObjectName("card")
        lcard_layout = QVBoxLayout(lcard)
        lcard_layout.setContentsMargins(17, 15, 17, 15)
        lcard_layout.setSpacing(10)

        self.mode_title = _label("Noise control", "section")
        lcard_layout.addWidget(self.mode_title)
        modes_row = QHBoxLayout()
        modes_row.setSpacing(6)
        self.mode_buttons = {}
        for code, title in MODES.items():
            btn = QToolButton()
            btn.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            btn.setIcon(QIcon(str(assets / f"{code}.svg")))
            btn.setIconSize(QSize(22, 22))
            btn.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            btn.setText("ANC" if code == "anc" else title)
            btn.setAccessibleName(title)
            btn.setToolTip(title)
            btn.setObjectName("modeBtn")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _checked=False, c=code: self.change_listening("mode", c))
            self.mode_buttons[code] = btn
            modes_row.addWidget(btn, 1)
        lcard_layout.addLayout(modes_row)

        self.listening_divider = _divider()
        lcard_layout.addWidget(self.listening_divider)

        self.game_row = QWidget()
        gr_layout = QHBoxLayout(self.game_row)
        gr_layout.setContentsMargins(0, 0, 0, 0)
        gr_layout.setSpacing(10)
        gr_layout.addWidget(_label("Low-latency mode", "title"), 1)
        self.game_switch = ToggleSwitch()
        self.game_switch.setAccessibleName("Low-latency mode")
        self.game_switch.toggled.connect(lambda val: self.set_setting("game", val))
        gr_layout.addWidget(self.game_switch)
        lcard_layout.addWidget(self.game_row)

        self.dual_box = QWidget()
        db_layout = QVBoxLayout(self.dual_box)
        db_layout.setContentsMargins(0, 0, 0, 0)
        db_layout.setSpacing(6)
        dual_row = QHBoxLayout()
        dual_row.setSpacing(10)
        dual_row.addWidget(_label("Dual connection", "title"), 1)
        self.dual_switch = ToggleSwitch()
        self.dual_switch.setAccessibleName("Dual connection")
        self.dual_switch.setToolTip("Allow two devices to connect at the same time")
        self.dual_switch.toggled.connect(lambda val: self.set_setting("dual", val))
        dual_row.addWidget(self.dual_switch)
        db_layout.addLayout(dual_row)
        self.dual_hosts = _label("", "detail", wrap=True)
        db_layout.addWidget(self.dual_hosts)
        self.manage_hosts_btn = QPushButton("Manage devices…")
        self.manage_hosts_btn.clicked.connect(self.manage_devices)
        db_layout.addWidget(self.manage_hosts_btn)
        lcard_layout.addWidget(self.dual_box)

        self.listening_note = _label("", "detail", wrap=True)
        lcard_layout.addWidget(self.listening_note)
        self.retry_btn = QPushButton("Retry listening controls")
        self.retry_btn.clicked.connect(self.retry_session)
        lcard_layout.addWidget(self.retry_btn)

        lsec_layout.addWidget(lcard)
        self.listening_section.setVisible(False)
        layout.addWidget(self.listening_section)

        # Audio controls section

        acard = QFrame()
        acard.setObjectName("card")
        acard_layout = QVBoxLayout(acard)
        acard_layout.setContentsMargins(17, 15, 17, 15)
        acard_layout.setSpacing(11)

        vol_row = QHBoxLayout()
        vol_row.setSpacing(10)
        vol_row.addWidget(_label("Volume", "title"), 1)
        self.vol_text = _label("—", "detail")
        vol_row.addWidget(self.vol_text)
        self.mute_btn = QPushButton("Mute")
        self.mute_btn.setObjectName("muteBtn")
        self.mute_btn.setFixedWidth(80)
        self.mute_btn.clicked.connect(self.toggle_mute)
        vol_row.addWidget(self.mute_btn)


        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setAccessibleName("Headphone volume")
        self.volume_slider.valueChanged.connect(self.set_volume)
        vol_row.insertWidget(1, self.volume_slider, 5)
        layout.insertLayout(layout.indexOf(hero) + 1, vol_row)



        profile_row = QHBoxLayout()
        profile_row.setSpacing(12)
        profile_row.addWidget(_label("Audio profile", "title"), 1)
        self.profile_combo = QComboBox()
        self.profile_combo.setAccessibleName("Audio profile")
        self.profile_combo.currentIndexChanged.connect(self.set_profile)
        self.profile_combo.setMaximumWidth(225)
        profile_row.addWidget(self.profile_combo)
        acard_layout.addLayout(profile_row)

        acard_layout.addWidget(_divider())

        route_row = QHBoxLayout()
        route_row.setSpacing(12)
        route_row.addWidget(_label("Sound output", "title"), 1)
        self.route_btn = QPushButton("Use headphones")
        self.route_btn.clicked.connect(self.set_default_output)
        route_row.addWidget(self.route_btn)
        acard_layout.addLayout(route_row)

        layout.addWidget(acard)

        self.tools_btn = QPushButton("Device settings & battery history")
        self.tools_btn.clicked.connect(self.device_tools)
        layout.addWidget(self.tools_btn)
        # Inline issue banner
        self.issue_label = _label("", "issue", wrap=True)
        self.issue_label.setVisible(False)
        layout.addWidget(self.issue_label)

        layout.addStretch(1)
        scroll.setWidget(body)
        root_layout.addWidget(scroll, 1)
        self.setCentralWidget(root)

    def _build_tray(self):
        self.tray = None
        if not TrayIcon.isSystemTrayAvailable():
            return
        self.tray = TrayIcon(
            self.app_icon,
            {
                "open": self.show_and_focus,
                "toggle_connection": self.toggle_connection,
                "toggle_mute": self.toggle_mute,
                "set_mode": lambda code: self.change_listening("mode", code),
                "quit": self.quit_app,
            },
            parent=self,
        )
        self.tray.show()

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

    def device_tools(self):
        device, session, state = self.device, self.session, self.earbud_state
        if not device:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Device settings")
        dialog.resize(460, 450)
        layout = QVBoxLayout(dialog)
        layout.addWidget(_label("Device settings", "section"))
        form = QFormLayout()
        settings = list(self.journal.controls(state))
        setting, choice = QComboBox(), QComboBox()
        form.addRow("Control", setting)
        form.addRow("Value", choice)
        layout.addLayout(form)

        def populate(index):
            _, _, current, options = settings[index]
            choice.clear()
            for value, text in options.items():
                choice.addItem(text, value)
            choice.setCurrentIndex(list(options).index(current) if current in options else -1)

        setting.currentIndexChanged.connect(populate)
        setting.addItems([row[1] for row in settings])
        history = QPlainTextEdit()
        history.setReadOnly(True)
        history.setPlainText(self.journal.describe(device, state))
        layout.addWidget(history)
        if state.get("ready") and state.get("find") is False:
            ring = QPushButton("Find my earbuds · Play tone")
            ring.clicked.connect(lambda: dialog.done(2))
            layout.addWidget(ring)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        result = dialog.exec()
        if not result:
            return
        if result == 2:
            confirm = QMessageBox.question(self, "Find my earbuds",
                "Remove both earbuds from your ears. Play a loud tone for four seconds?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if confirm != QMessageBox.Yes:
                return
        if not self.device or device.path != self.device.path or session is not self.session:
            self.show_message("Device changed. Reopen settings.")
            return
        key = settings[setting.currentIndex()][0]
        if result == 2:
            self.change_listening("find", True)
        elif choice.currentIndex() >= 0:
            if key == "threshold":
                self.journal.set_threshold(choice.currentData())
            else:
                self.change_listening(key, choice.currentData())

    def manage_devices(self):
        session = self.session
        records = self.earbud_state.get("records") or ()
        if not records or not self.device:
            return
        headset = self.device.name

        dialog = QDialog(self)
        dialog.setWindowTitle("Manage devices")
        dialog.setMinimumWidth(380)
        v = QVBoxLayout(dialog)
        v.setContentsMargins(18, 18, 18, 18)
        v.setSpacing(10)

        picker = QComboBox()
        for h in records:
            status = "●  Connected" if h.connected else "Saved"
            picker.addItem(f"{h.name} · {h.address[:2][::-1].hex().upper()} · {status}")
        v.addWidget(picker)

        detail = _label("", "detail", wrap=True)
        v.addWidget(detail)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        remove_btn = buttons.addButton("Remove device…", QDialogButtonBox.ActionRole)
        v.addWidget(buttons)

        def on_select(idx):
            host = records[idx]
            supported = bool(self.earbud_state.get("can_forget") and not host.local)
            remove_btn.setEnabled(supported)
            if host.local:
                detail.setText(
                    "Use “Remove headphones from Windows” in the main panel to forget this computer’s pairing."
                )
            elif supported:
                detail.setText("Remove this device from the headphones’ saved pairings.")
            else:
                detail.setText(
                    f"On {host.name}, open Bluetooth settings, select {headset}, then choose Forget or Remove."
                )

        picker.currentIndexChanged.connect(on_select)
        on_select(0)

        chosen = {"remove": False}

        def do_remove():
            chosen["remove"] = True
            dialog.accept()

        remove_btn.clicked.connect(do_remove)
        buttons.rejected.connect(dialog.reject)
        dialog.exec()

        if not chosen["remove"] or session is not self.session:
            return
        host = records[picker.currentIndex()]
        if host.local:
            return
        answer = QMessageBox.question(
            self,
            "Remove device",
            f"Remove {host.name} from {headset}?\n\nThis device will need to pair with the headphones again.",
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if answer != QMessageBox.Yes:
            return
        if session is self.session and self.pending_change is None and self.earbud_state.get("ready"):
            self.pending_change = self.earbud_state["completed"] + 1
            session.commands.put(("forget", host.address))
            self.refresh_all()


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
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
