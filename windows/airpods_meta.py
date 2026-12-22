"""AirPods accessory notifications and optional NTPods local IPC client."""
import ctypes
import json
import os
import queue
import time

from aap_device import AapDevice
from listening import ListeningSession

SERVICE = "74ec2172-0bad-4d01-8f77-997b2be0722a"
HELLO = bytes.fromhex("00 00 04 00 01 00 02 00 00 00 00 00 00 00 00 00")
SUBSCRIBE = bytes.fromhex("04 00 04 00 0f 00 ff ff ff ff")
BATTERY = bytes.fromhex("04 00 04 00 04 00")
CONTROL = bytes.fromhex("04 00 04 00 09 00 0d")
WIRE_MODES = {"off": 1, "anc": 2, "transparency": 3, "adaptive": 4}
PARTS = {2: "Right", 4: "Left", 8: "Case", 1: "Headphones"}


def notification(packet):
    """Parse an Apple accessory control or battery notification packet."""
    if packet.startswith(CONTROL) and len(packet) == 11:
        mode = next((key for key, code in WIRE_MODES.items() if code == packet[7]), None)
        return {"mode": mode} if mode else {}
    if packet.startswith(BATTERY) and len(packet) >= 7 and len(packet) == 7 + 5 * packet[6]:
        parts = {}
        for off in range(7, len(packet), 5):
            part, _, level, status, _ = packet[off:off + 5]
            if part in PARTS and level <= 100 and status in (1, 2):
                parts[PARTS[part]] = level
        return {"parts": parts}
    return {}


def bridge_state(event, name):
    if not isinstance(event, dict) or event.get("event") != "state":
        return None
    if (not name or event.get("connected") is not True or event.get("link_stale")
            or str(event.get("dev_name", "")).casefold() != name.casefold()):
        return dict(ready=False, parts={}, modes=(), mode=None,
                    note="Waiting for this pair of AirPods in NTPods.")
    mode = next((k for k, v in WIRE_MODES.items() if v == event.get("anc")), None)
    modes = ["anc", "transparency"] if mode else []
    if mode == "off" or event.get("allow_off") and mode:
        modes.append("off")
    # Adaptive support is model dependent. Offer it once observed.
    if mode == "adaptive":
        modes.append(mode)
    battery = event.get("battery") or {}
    parts = {label: battery[key] for key, label in (("left", "Left"), ("right", "Right"),
             ("case", "Case"), ("headphone", "Headphones")) if isinstance(battery, dict)
             and type(battery.get(key)) is int and 0 <= battery[key] <= 100}
    return dict(ready=True, mode=mode, modes=tuple(modes), parts=parts,
                firmware=event.get("firmware", ""), model=event.get("model", ""),
                note="AirPods controls via NTPods")


class AirPodsSession(ListeningSession):
    device_name = ""

    def run(self):
        if os.name != "nt":
            self.update(note="Windows AirPods L2CAP controls require the NTPods service.")
            return
        try:
            with open(r"\\.\pipe\NTPods-events", "rb", buffering=0) as events, \
                 open(r"\\.\pipe\NTPods-cmds", "wb", buffering=0) as commands:
                self.listen(events, commands)
        except FileNotFoundError:
            try:
                with AapDevice() as device:
                    self.direct_session(device)
            except (OSError, ValueError) as error:
                self.unavailable(f"AirPods ANC requires a compatible Windows AAP driver. {error}")
        except (OSError, ValueError) as error:
            self.unavailable(f"AirPods bridge unavailable ({error})")

    def direct_session(self, device):
        device.connect(self.address)
        for packet in (HELLO, bytes.fromhex("04 00 04 00 4d 00 ff 00 00 00 00 00 00 00"), SUBSCRIBE):
            device.send(packet)
            if self.stopped.wait(0.3):
                return
        deadline = time.monotonic() + 10
        pending = None
        while not self.stopped.is_set():
            fields = notification(device.receive())
            if fields:
                mode = fields.get("mode")
                if mode:
                    modes = ["anc", "transparency", "off"]
                    if mode == "adaptive" or "adaptive" in self.state["modes"]:
                        modes.append("adaptive")
                    fields["modes"] = tuple(modes)
                self.update(**fields, ready=True, note="")
                if pending and pending == mode:
                    self.complete()
                    pending = None
            if time.monotonic() >= deadline:
                if not self.state["ready"]:
                    raise TimeoutError("No AirPods accessory report received")
                if pending:
                    self.complete("The AirPods did not confirm the requested mode.")
                    pending = None
            try:
                kind, value = self.commands.get_nowait()
            except queue.Empty:
                continue
            if kind == "mode" and value in self.state["modes"]:
                device.send(CONTROL + bytes((WIRE_MODES[value], 0, 0, 0)))
                pending = value
                deadline = time.monotonic() + 5
            else:
                self.complete("Mode unavailable.")

    def listen(self, events, commands):
        import msvcrt
        handle = ctypes.c_void_p(msvcrt.get_osfhandle(events.fileno()))
        peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
        commands.write(b'{"cmd":"get_state"}\n')
        buffer = bytearray()
        deadline = time.monotonic() + 8
        pending = None
        while not self.stopped.wait(0.06):
            size = ctypes.c_ulong()
            if not peek(handle, None, 0, None, ctypes.byref(size), None):
                raise ctypes.WinError(ctypes.get_last_error())
            if size.value:
                data = events.read(min(size.value, 65536))
                if not data:
                    raise ConnectionError("Bridge closed")
                buffer.extend(data)
                if len(buffer) > 262144:
                    raise ValueError("Oversized bridge message")
                while b"\n" in buffer:
                    line, _, rest = buffer.partition(b"\n")
                    buffer = bytearray(rest)
                    fields = bridge_state(json.loads(line), self.device_name)
                    if fields is None:
                        continue
                    if fields["ready"] and fields["modes"] and "adaptive" in self.state["modes"]:
                        fields["modes"] = tuple(dict.fromkeys((*fields["modes"], "adaptive")))
                    self.update(**fields)
                    if pending and (fields["mode"] == pending or not fields["ready"]):
                        self.complete(fields["note"])
                        pending = None
            if time.monotonic() >= deadline:
                if pending:
                    self.complete("NTPods did not report the requested mode.")
                    pending = None
                elif not self.state["ready"]:
                    raise TimeoutError("No matching AirPods state")
            try:
                kind, value = self.commands.get_nowait()
            except queue.Empty:
                continue
            if kind == "mode" and self.state["ready"] and value in self.state["modes"]:
                commands.write((json.dumps({"cmd": "set_anc", "mode": WIRE_MODES[value]}) + "\n").encode())
                pending = value
                deadline = time.monotonic() + 5
            else:
                self.complete("That mode is currently unavailable.")
