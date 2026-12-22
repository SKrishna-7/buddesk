"""Native Windows system tray icon and menu using Qt QSystemTrayIcon."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from listening import MODES


def render_tray_icon(base_icon, charge):
    """Return the Bud Desk icon, or a crisp battery badge when charge is known."""
    if charge is None:
        return base_icon
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.TextAntialiasing, True)

    bg = QColor("#153d3a")
    fg = QColor("#ffce87") if charge <= 20 else QColor("#b5f2c0")
    painter.setPen(Qt.NoPen)
    painter.setBrush(bg)
    painter.drawRoundedRect(QRectF(2, 2, size - 4, size - 4), 16, 16)

    text = str(charge)
    font = QFont("Segoe UI", 24 if len(text) <= 2 else 19, QFont.Bold)
    painter.setFont(font)
    painter.setPen(fg)
    painter.drawText(QRectF(0, 0, size, size - 2), Qt.AlignCenter, text)

    # Small charge accent bar along the bottom edge
    bar_w = max(6, round((size - 20) * (charge / 100.0)))
    painter.setBrush(QColor("#3c6058"))
    painter.drawRoundedRect(QRectF(10, size - 11, size - 20, 4), 2, 2)
    painter.setBrush(fg)
    painter.drawRoundedRect(QRectF(10, size - 11, bar_w, 4), 2, 2)

    painter.end()
    return QIcon(pixmap)


class TrayIcon(QSystemTrayIcon):
    def __init__(self, base_icon, callbacks, parent=None):
        super().__init__(base_icon, parent)
        self.base_icon = base_icon
        self._last_badge = object()
        self.setToolTip("Bud Desk")

        menu = QMenu()
        self.title_action = menu.addAction("Bud Desk")
        self.title_action.setEnabled(False)
        menu.addAction("Open Bud Desk", callbacks["open"])
        self.connection_action = menu.addAction("Connect", callbacks["toggle_connection"])
        self.mute_action = menu.addAction("Mute headphones", callbacks["toggle_mute"])

        self.modes_menu = menu.addMenu("Noise control")
        self.mode_actions = {}
        for code, name in MODES.items():
            action = self.modes_menu.addAction(
                name, lambda checked=False, c=code: callbacks["set_mode"](c)
            )
            self.mode_actions[code] = action

        menu.addSeparator()
        menu.addAction("Quit Bud Desk", callbacks["quit"])
        self.setContextMenu(menu)
        self.activated.connect(self._on_activated(callbacks["open"]))

    @staticmethod
    def _on_activated(open_cb):
        def handler(reason):
            if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
                open_cb()
        return handler

    def update_state(self, title, charge, connection_label, connection_enabled,
                     mute_label, mute_enabled, modes, active_mode, modes_enabled):
        self.title_action.setText(title)
        self.setToolTip(title)
        self.connection_action.setText(connection_label)
        self.connection_action.setEnabled(connection_enabled)
        self.mute_action.setText(mute_label)
        self.mute_action.setEnabled(mute_enabled)

        has_modes = bool(modes)
        self.modes_menu.menuAction().setVisible(has_modes)
        self.modes_menu.setEnabled(modes_enabled and active_mode in modes)
        mode_suffix = f" · {MODES[active_mode]}" if active_mode in MODES else ""
        self.modes_menu.setTitle("Noise control" + mode_suffix)
        for code, action in self.mode_actions.items():
            action.setVisible(code in modes)
            action.setEnabled(modes_enabled and active_mode in modes and code != active_mode)

        if charge != self._last_badge:
            self._last_badge = charge
            self.setIcon(render_tray_icon(self.base_icon, charge))
