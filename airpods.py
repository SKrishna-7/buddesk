"""Battery and noise-mode notifications over the paired device's Apple accessory service."""
import queue
import select
import socket
import time

from windows.bud_tools import APPLE
from listening import BASIC_MODES, ListeningSession

SERVICE = "74ec2172-0bad-4d01-8f77-997b2be0722a"
HELLO = bytes.fromhex("00 00 04 00 01 00 02 00 00 00 00 00 00 00 00 00")
SUBSCRIBE = bytes.fromhex("04 00 04 00 0f 00 ff ff ff ff")
BATTERY = bytes.fromhex("04 00 04 00 04 00")
CONTROL = bytes.fromhex("04 00 04 00 09 00 0d")
WIRE_MODES = {"off": 1, "anc": 2, "transparency": 3, "adaptive": 4}
PARTS = {2: "Right", 4: "Left", 8: "Case", 1: "Headphones"}


def notification(packet):
    if len(packet) == 8 and packet.startswith(bytes.fromhex("04 00 04 00 06 00")):
        worn = packet[6:].count(0)
        return {"placement": ("Neither bud in ear", "One bud in ear", "Both buds in ear")[worn],
                "worn": worn}
    if len(packet) == 11 and packet.startswith(CONTROL[:6]) and packet[7] in (1, 2):
        for key, (code, _) in APPLE.items():
            if packet[6] == code:
                return {key: packet[7] == 1}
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


class AirPodsSession(ListeningSession):
    def run(self):
        try:
            with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP) as sock:
                sock.settimeout(5)
                sock.connect((self.address, 0x1001))
                sock.sendall(HELLO)
                if self.stopped.wait(0.25):
                    return
                sock.sendall(SUBSCRIBE)
                deadline = time.monotonic() + 8
                pending = None
                while not self.stopped.is_set():
                    try:
                        kind, mode = self.commands.get_nowait()
                    except queue.Empty:
                        pass
                    else:
                        if kind == "mode" and mode in self.state["modes"]:
                            sock.sendall(CONTROL + bytes((WIRE_MODES[mode], 0, 0, 0)))
                            pending = (kind, mode)
                            deadline = time.monotonic() + 4
                        elif kind in APPLE and type(mode) is bool and kind in self.state:
                            sock.sendall(CONTROL[:6] + bytes((APPLE[kind][0], 1 if mode else 2, 0, 0, 0)))
                            pending = (kind, mode)
                            deadline = time.monotonic() + 4
                    if select.select([sock], [], [], 0.2)[0]:
                        packet = sock.recv(4096)
                        if not packet:
                            raise ConnectionError("AirPods closed their control channel.")
                        fields = notification(packet)
                        if fields:
                            if "mode" in fields:
                                modes = self.state["modes"] or BASIC_MODES
                                if fields["mode"] == "adaptive" and "adaptive" not in modes:
                                    modes = (*modes, "adaptive")
                                fields["modes"] = modes
                            self.update(**fields, ready=True, note="")
                            if pending and fields.get(pending[0]) == pending[1]:
                                self.complete()
                                pending = None
                    if time.monotonic() >= deadline:
                        if not self.state["ready"]:
                            raise TimeoutError("No battery or listening-mode report received.")
                        if pending:
                            self.complete("The AirPods didn’t confirm that change.")
                            pending = None
        except (ValueError, OSError) as error:
            self.unavailable(f"AirPods controls unavailable ({error}).")
