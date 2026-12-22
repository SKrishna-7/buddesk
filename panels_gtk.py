"""GTK panel, indicator menu and device dialogs."""
from pathlib import Path
from gtk_runtime import Gdk, GdkPixbuf, Gtk, Pango
from indicator import Indicator
from listening import MODES


ROOT = Path(__file__).resolve().parent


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


class WindowPanels:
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
