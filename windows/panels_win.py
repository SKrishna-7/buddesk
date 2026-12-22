"""Qt panel, tray menu and device dialogs."""
from pathlib import Path
import sys
from PySide6.QtCore import QSize, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap, QTransform
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QMenu,
    QToolButton,
    QSizePolicy,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QFormLayout,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)
from listening import MODES
from tray_win import TrayIcon


ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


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


class WindowPanels:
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
