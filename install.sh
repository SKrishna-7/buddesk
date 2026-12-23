#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$0")"
data_dir="${XDG_DATA_HOME:-$HOME/.local/share}"
app_dir="$data_dir/bud-desk"
app_id=io.github.buddesk.Panel
install -d "$app_dir" "$data_dir/applications" "$data_dir/icons/hicolor/scalable/apps"
install -m 644 gtk_runtime.py panels_gtk.py device_actions_gtk.py devices.py listening.py airpods.py oneplus.py indicator.py panel.css bud-desk.svg "$app_dir"
install -m 644 VERSION LICENSE THIRD_PARTY_NOTICES.md "$app_dir/"
install -D -m 644 licenses/GPL-3.0.txt "$app_dir/licenses/GPL-3.0.txt"
install -d "$app_dir/artwork"
install -d "$app_dir/windows"
install -m 644 windows/updates.py windows/bud_tools.py windows/galaxy.py windows/soundcore.py "$app_dir/windows/"
install -m 644 artwork/*.svg "$app_dir/artwork"
install -m 755 bud_desk.py "$app_dir"
install -m 644 bud-desk.svg "$data_dir/icons/hicolor/scalable/apps/$app_id.svg"
/usr/bin/python3 - "$app_dir/bud_desk.py" "$data_dir/applications/$app_id.desktop" <<'PY'
from gi.repository import GLib
import sys
app, output = sys.argv[1:]
desktop = GLib.KeyFile()
executable = app.replace('%', '%%')
for ch in ('\\', '"', '$', '`'):
    executable = executable.replace(ch, '\\' + ch)
for key, value in {
    "Type": "Application", "Name": "Bud Desk", "Comment": "Wireless headphone battery and audio controls",
    "Exec": '"' + executable + '"', "Icon": "io.github.buddesk.Panel",
    "Categories": "AudioVideo;Audio;", "Keywords": "AirPods;earbuds;headphones;headset;Bluetooth;battery;",
    "StartupNotify": "true", "StartupWMClass": "io.github.buddesk.Panel"
}.items():
    desktop.set_string("Desktop Entry", key, value)
desktop.save_to_file(output)
PY
