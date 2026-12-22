"""Device-local history, diagnostics and capability-driven controls for both desktops."""
import hashlib
import json
import os
from pathlib import Path
import time

ON_OFF = {False: "Off", True: "On"}
APPLE = {"conversation": (0x28, "Conversation awareness"), "swipe": (0x25, "Volume swipe"),
         "one_anc": (0x1B, "ANC with one earbud"), "adaptive_volume": (0x26, "Adaptive volume")}
SWITCHES = {"wear": (4, "Auto play / pause"), "quality": (24, "High-quality audio"),
            "spatial": (27, "Spatial audio"), "boost": (29, "Bass boost"),
            "wind": (26, "Wind noise reduction")}
THRESHOLDS = {0: "Off", 10: "10%", 15: "15%", 20: "20%", 25: "25%", 30: "30%"}
FUNCTIONS = {0: "None", 1: "Play / pause", 3: "Voice assistant", 5: "Previous track",
             6: "Next track", 8: "Noise control", 11: "Volume up", 12: "Volume down",
             13: "Switch devices", 17: "Game mode"}
TAPS = {1: "Single tap", 2: "Double tap", 3: "Triple tap", 4: "Hold", 6: "Long hold"}


class Journal:
    def __init__(self):
        base = os.getenv("LOCALAPPDATA") or os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state"
        self.root = Path(base) / "BudDesk"
        self.address = None
        self.error = ""

    def select(self, address):
        if self.address == address:
            return
        self.address = address
        self.path = self.root / (hashlib.sha256(address.encode()).hexdigest() + ".json")
        self.rows = []
        self.threshold = 20
        self.warned = set()
        self.auto_pause = False
        self.error = ""
        try:
            data = json.loads(self.path.read_text())
            if data["threshold"] in THRESHOLDS:
                self.threshold = data["threshold"]
            self.rows = [[int(t), dict(values)] for t, values in data["rows"][-500:]]
            self.auto_pause = data.get("auto_pause") is True
            self.warned = set(data.get("warned", []))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError):
            self.error = "Could not read battery history."

    def save(self):
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(dict(threshold=self.threshold, rows=self.rows, auto_pause=self.auto_pause, warned=list(self.warned))))
            temp.replace(self.path)
            self.error = ""
        except OSError:
            self.error = "Could not save battery history."

    def record(self, device, state):
        if not device:
            return
        self.select(device.address)
        if not device.connected:
            return
        levels = dict(state.get("parts", {}))
        if device.charge is not None and not levels.keys() & {"Left", "Right", "Headphones"}:
            levels["Headphones"] = device.charge
        if not levels:
            return
        now = int(time.time())
        duplicate = self.rows and self.rows[-1][1] == levels and now - self.rows[-1][0] < 900
        alerts = []
        for part, level in levels.items():
            if level >= self.threshold + 5:
                self.warned.discard(part)
            elif self.threshold and level <= self.threshold and part not in self.warned:
                alerts.append(f"{part} {level}%")
                self.warned.add(part)
        if duplicate and not alerts:
            return
        self.rows.append([now, levels])
        self.rows = self.rows[-500:]
        self.save()
        return " · ".join(alerts)

    def describe(self, device, state):
        lines = [device.name, "Connected" if device.connected else "Disconnected"]
        for key in ("model", "firmware", "codec", "placement", "fit_result", "note"):
            if state.get(key):
                lines.append(str(state[key]))
        if self.error:
            lines.append(self.error)
        lines += ["", "Battery history · local time"]
        recent = [values for stamp, values in self.rows if stamp >= time.time() - 86400]
        for part in ("Headphones", "Left", "Right", "Case"):
            levels = [row[part] for row in recent if part in row]
            if levels and min(levels) != max(levels):
                lines.append(f"{part} · last 24 h   {min(levels)}–{max(levels)}%")
        lines.append("")
        for stamp, values in reversed(self.rows):
            line = "   ".join(f"{k} {v}%" for k, v in values.items())
            lines.append(time.strftime("%d %b %H:%M", time.localtime(stamp)) + "   " + line)
        if not self.rows:
            lines.append("Waiting for a battery reading.")
        return "\n".join(lines)

    def controls(self, state):
        yield "threshold", "Low battery alert", self.threshold, THRESHOLDS
        if not state.get("ready"):
            return
        if state.get("fit") is False:
            yield "fit", "Ear tip fit test", False, {False: "Idle", True: "Run with both earbuds in"}
        if state.get("host_target") is not None:
            targets = {"": "Select a saved device"}
            for host in state.get("records") or ():
                if not host.connected and not host.local:
                    targets[host.address.hex()] = host.name
            if len(targets) > 1:
                yield "host_target", "Connect saved device", "", targets
        if "worn" in state:
            yield "auto_pause", "Pause when both buds are out", self.auto_pause, ON_OFF
        for key, (_, title) in {**APPLE, **SWITCHES}.items():
            if state.get(key) is not None:
                yield key, title, state[key], ON_OFF
        for index in range(8):
            key = f"band_{index}"
            if key in state:
                gains = {v: f"{v/10:+g} dB" for v in range(-120, 121, 10)}
                gains[state[key]] = f"{state[key]/10:+g} dB"
                yield key, f"Custom EQ · {100 << index} Hz", state[key], gains
        if state.get("space") is not None:
            options = {0: "Off", 1: "Fixed"}
            if state.get("tracking"):
                options[2] = "Head tracking"
            yield "space", "Spatial audio", state["space"], options
        if state.get("eq") is not None and state.get("presets"):
            yield "eq", "Equalizer", state["eq"], state["presets"]
        if state.get("bass") is not None:
            yield "bass", "Bass level", state["bass"], {i: f"{i:+d}" for i in range(-5, 6)}
        for key, (title, choices) in state.get("taps", {}).items():
            yield key, title, state[key], choices

    def set_threshold(self, value):
        if value == self.threshold:
            return
        self.threshold = value
        self.warned.clear()
        self.save()


# HeyMelody command bitmap and model-specific slot numbers documented in
# QuickBuds docs/OPPO-PROTOCOL.md, sections 5 and 13–18.
PRO = {"063c14", "064014", "064414", "065414", "066814", "067014", "067814"}
DUAL = PRO | {"065014", "062010", "050812", "065452", "065852"}
WEAR = PRO | {"061014", "062010", "063810", "050812"}
FIND = PRO | {"065014", "062010", "063810", "061014", "062014", "063414",
              "062414", "062412", "065452", "050c14"}
REALME = {"050812", "062412", "065452", "065852"}


def presets(product):
    if product in REALME:
        return dict(enumerate(("Balanced", "Bass boost", "Clear vocals", "Clear bass")))
    if product in {"065414", "067014"}:
        return {0: "Balanced", 1: "Clear vocals", 2: "Bass"}
    slots = (0, 1, 2, 3)
    if product in {"064414", "065014", "064c14"}:
        slots = (3, 4, 5)
    elif product in {"064014", "067814"}:
        slots = (0, 1, 2, 3, 7)
    elif product in {"062814", "063810", "063c14", "066414", "066814", "067414"}:
        slots = (0, 1, 2)
    return {slot: f"Preset {n}" for n, slot in enumerate(slots, 1)}


def wear_text(data):
    if data[:1] == b"\0":
        data = data[1:]
    if not data or len(data) != 1 + data[0] * 2:
        return ""
    values = dict(zip(data[1::2], data[2::2]))
    def placement(v):
        if v & 2:
            return "in ear"
        return "out" if v & 1 else "in case"
    return " · ".join(f"{name} {placement(values[i])}" for i, name in ((1, "Left"), (2, "Right")) if i in values)


def gestures(data):
    if len(data) < 2 or data[0] or not 0 < data[1] <= 60 or len(data) != 2 + 4 * data[1]:
        return {}
    result = {}
    taps = {}
    rows = [data[i:i+4] for i in range(2, len(data), 4)]
    for side, group, action, fn in rows:
        if group != 1 or side not in (1, 2) or action not in TAPS or fn not in FUNCTIONS:
            continue
        # Offer only mappings already in use for the same kind of input.
        category = (1, 2, 3) if action <= 3 else (4, 6)
        choices = {v: FUNCTIONS[v] for _, g, a, v in rows if g == 1 and a in category and v in FUNCTIONS}
        choices[0] = FUNCTIONS[0]
        key = f"tap_{side}_{action}"
        title = ("Left" if side == 1 else "Right") + " · " + TAPS[action]
        taps[key] = (title, choices)
        result[key] = fn
    return dict(result, taps=taps, gesture_table=data[1:])


class HeyTools:
    def discover(self, link, product):
        self.product = product
        self.update(model="HeyMelody · " + product.upper())
        try:
            reply = link.request(0x0100)
        except TimeoutError:
            return
        if reply[:1] != b"\0":
            return
        bits = int.from_bytes(reply[1:], "little")
        self.update(find=False if bits & 32 and product in FIND else None)
        if bits & (1 << 9):
            try:
                offered = link.request(0x0200)
                if len(offered) >= 2 and offered[0] == 0 and offered[1] == len(offered)-2 and 4 in offered[2:]:
                    codes = bytes(c for c in offered[2:] if c in (1, 2, 3, 4, 5, 6))
                    if bits & (1 << 22):
                        reply = link.request(0x0205, bytes([len(codes)]) + codes)
                    else:
                        reply = link.request(0x0201, bytes([4]))
                    if reply[:1] == b"\0":
                        self.update(fit=False)
            except TimeoutError:
                pass
        self.switch_ids = {}
        if bits & 128:
            for key, (code, _) in SWITCHES.items():
                if key == "wear" and product in WEAR or key == "wind" and product == "065414":
                    self.switch_ids[code] = key
                if key in ("quality", "boost") and product in PRO:
                    self.switch_ids[code] = key
                if key == "spatial" and product in ("062412", "050812", "065452"):
                    self.switch_ids[code] = key
        queries = [(0, 0x0105), (10, 0x010F), (3, 0x0108), (38, 0x0124)]
        if product in PRO:
            queries.append((47, 0x012A))
        if bits & (1 << 37):
            queries.append((17, 0x0114))
        if product in WEAR:
            queries.append((4, 0x0109))
        if self.switch_ids:
            queries.append((7, 0x010D))
        for bit, command in queries:
            if self.stopped.is_set():
                return
            if bits & (1 << bit):
                try:
                    self.read_extra(link, command)
                except TimeoutError:
                    continue

    def read_extra(self, link, command):
        payload = bytes([len(self.switch_ids), *self.switch_ids]) if command == 0x010D else b""
        data = link.request(command, payload)
        if data[:1] != b"\0":
            return
        if command == 0x010D and len(data) >= 2 and len(data) == 2 + data[1] * 2:
            self.update(**{self.switch_ids[k]: bool(v) for k, v in zip(data[2::2], data[3::2])
                           if k in self.switch_ids and v in (0, 1)})
        elif command == 0x0105 and len(data) > 2:
            fields = data[2:].decode("ascii", "ignore").split(",")
            versions = [v for t, v in zip(fields[1::3], fields[2::3]) if t == "2" and v.isdigit()]
            if versions:
                self.update(firmware="Firmware " + ".".join(versions))
        elif command == 0x0114 and len(data) == 2:
            codecs = ("SBC", "AAC", "LDAC", "aptX", "aptX HD", "aptX Adaptive", "LHDC", "LHDC V5")
            if 1 <= data[1] <= len(codecs):
                self.update(codec="Codec · " + codecs[data[1]-1])
        elif command == 0x012A and len(data) == 2 and data[1] <= 2:
            self.update(space=data[1], tracking=self.product == "064014" or data[1] == 2)
        elif command == 0x0109:
            self.update(placement=wear_text(data))
        elif command == 0x010F and len(data) == 2:
            self.update(eq=data[1], presets=presets(self.product))
        elif command == 0x0108:
            self.update(**(gestures(data) or {"taps": {}}))
        elif command == 0x0124 and len(data) == 4 and data[1:3] == b"\xfb\x05":
            level = int.from_bytes(data[3:], "little", signed=True)
            if -5 <= level <= 5:
                self.update(bass=level)

    def fit_report(self, payload):
        if not getattr(self, "testing_fit", False) or len(payload) not in (2, 4):
            return
        results = {1: "good seal", 0: "average seal", 6: "poor seal"}
        ears = {1: "Left", 2: "Right"}
        labels = [ears[side] + " · " + results.get(result, "unavailable")
                  for side, result in zip(payload[::2], payload[1::2]) if side in ears]
        if labels:
            self.update(fit_result="Ear tip fit: " + ", ".join(labels))

    def extra_action(self, link, key, value):
        if key == "host_target" and self.can_forget and value:
            self.read_hosts(link)
            host = next((h for h in self.state.get("records") or ()
                         if h.address.hex() == value and not h.local and not h.connected), None)
            if host is None:
                self.complete("Saved devices changed. Reopen device settings.")
                return
            link.request(0x040B, bytes([1]) + host.address + bytes([1]))
            for delay in (0.3, 0.8, 1.5):
                if self.stopped.wait(delay):
                    return
                self.read_hosts(link)
                if any(h.address == host.address and h.connected for h in self.state.get("records") or ()):
                    self.complete("Connected to " + host.name)
                    return
            self.complete("The headphones did not confirm the connection.")
            return
        if key == "fit" and self.state.get("fit") is False and value is True:
            self.testing_fit = True
            self.update(fit_result="", note="Checking the ear tip seal…")
            try:
                accepted = link.request(0x0405, b"\x01")[:1] == b"\0"
                end = time.monotonic() + 15
                while accepted and not self.stopped.is_set() and time.monotonic() < end and not self.state.get("fit_result"):
                    try:
                        link.packet(min(end, time.monotonic() + 0.3))
                    except TimeoutError:
                        continue
            finally:
                self.testing_fit = False
                link.request(0x0405, b"\0")
            self.complete(self.state.get("fit_result") or "The earbuds returned no fit result.")
            return
        if key == "find" and self.state.get("find") is False and value is True:
            try:
                reply = link.request(0x0400, b"\x01")
                if reply[:1] == b"\0":
                    self.stopped.wait(4)
            finally:
                link.request(0x0400, b"\0")
            self.complete("" if reply[:1] == b"\0" else "The earbuds declined the tone.")
            return
        if key in SWITCHES and self.state.get(key) is not None and type(value) is bool:
            command, payload, read = 0x0403, bytes((SWITCHES[key][0], value)), 0x010D
        elif key == "space" and self.state.get("space") is not None and value in (0, 1, 2):
            command, payload, read = 0x0422, bytes([value]), 0x012A
        elif key == "eq" and value in self.state.get("presets", {}):
            command, payload, read = 0x0406, bytes([value]), 0x010F
        elif key == "bass" and self.state.get(key) is not None and value in range(-5, 6):
            command, payload, read = 0x041B, bytes([251, 5, value & 255]), 0x0124
        elif key in self.state.get("taps", {}) and value in self.state["taps"][key][1]:
            table = bytearray(self.state["gesture_table"])
            if link.request(0x0108) != b"\0" + table:
                self.read_extra(link, 0x0108)
                self.complete("Gestures changed. Reopen device settings.")
                return
            _, side, action = key.split("_")
            for i in range(1, len(table), 4):
                if table[i:i+3] == bytes((int(side), 1, int(action))):
                    table[i+3] = value
            command, payload, read = 0x0401, table, 0x0108
        else:
            self.complete("This control is unavailable.")
            return
        reply = link.request(command, payload)
        self.read_extra(link, read)
        self.complete("" if reply[:1] == b"\0" and self.state.get(key) == value
                      else "The earbuds did not confirm this setting.")
