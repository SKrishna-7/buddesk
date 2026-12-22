"""Galaxy Buds2 and newer SPP status, EQ, listening modes and latency."""
from binascii import crc_hqx
import queue
import socket
import time

from listening import ListeningSession
if __package__:
    from oneplus import control_channel
else:
    from oneplus_win import control_channel

SERVICE = "2e73a4ad-332d-41fc-90e2-16bef06523f2"
MODES = ("off", "anc", "transparency", "adaptive")
EQ = dict(enumerate(("Normal", "Bass boost", "Soft", "Dynamic", "Clear", "Treble boost")))
IDS = {"eq": 0x86, "mode": 0x78, "game": 0x85}


def frame(command, payload):
    body = bytes([command]) + payload
    return (b"\xfd" + (len(body) + 2).to_bytes(2, "little") + body
            + crc_hqx(body, 0).to_bytes(2, "little") + b"\xdd")


def packets(buffer):
    while len(buffer) >= 7:
        if buffer[0] != 253:
            del buffer[0]
            continue
        header = int.from_bytes(buffer[1:3], "little")
        length = (header & 1023) + 4
        if length < 7:
            del buffer[0]
            continue
        if len(buffer) < length:
            break
        raw = buffer[:length]
        del buffer[:length]
        if raw[-1] != 221 or header & 0x2000:
            continue
        if crc_hqx(raw[3:-3], 0) == int.from_bytes(raw[-3:-1], "little"):
            yield raw[3], bytes(raw[4:-3])


def decode(command, payload):
    if command == 0x42 and payload:
        command, payload = payload[0], payload[1:]
    if not payload:
        return {}
    if command in (0x77, 0x78) and payload[0] < 4:
        return {"mode": MODES[payload[0]]}
    if command == 0x86 and payload[0] in EQ:
        return {"eq": payload[0]}
    if command == 0x85 and payload[0] in (0, 1):
        return {"game": bool(payload[0])}
    if command not in (0x60, 0x61):
        return {}
    offset = 2 if command == 0x61 else 1
    if len(payload) < offset + 6:
        return {}
    values = payload[offset], payload[offset+1], payload[offset+5]
    where = payload[offset+4]
    labels = ("unknown", "in ear", "out", "in case", "closed case")
    status = [labels[v] if v < len(labels) else "unknown" for v in (where >> 4, where & 15)]
    fields = dict(parts={k: v for k, v in zip(("Left", "Right", "Case"), values) if v <= 100},
                  placement=f"Left {status[0]} · Right {status[1]}")
    if command == 0x61 and len(payload) >= 13:
        fields.update(ready=True, find=False, note="", model=f"Galaxy Buds · status revision {payload[0]}")
        if payload[12] < 4:
            fields.update(mode=MODES[payload[12]], modes=MODES if payload[12] == 3 else MODES[:3])
        if payload[9] in EQ:
            fields.update(eq=payload[9], presets=EQ)
        if payload[8] in (0, 1):
            fields["game"] = bool(payload[8])
    return fields


class GalaxySession(ListeningSession):
    def run(self):
        try:
            port = control_channel(self.address, None, SERVICE)
            if port is None:
                raise OSError("Galaxy Buds control service unavailable")
            with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM) as sock:
                sock.settimeout(5)
                sock.connect((self.address, port))
                self.listen(sock)
        except (AttributeError, OSError, ValueError) as error:
            self.unavailable(f"Galaxy controls unavailable ({error}).")

    def listen(self, sock):
        buffer = bytearray()
        deadline = time.monotonic() + 10
        pending = None
        sock.settimeout(0.2)
        while not self.stopped.is_set():
            if time.monotonic() >= deadline:
                if not self.state["ready"]:
                    raise TimeoutError("No Galaxy Buds status received")
                if pending:
                    self.complete("The buds did not confirm this change.")
                    pending = None
            if not pending and self.state["ready"]:
                try:
                    key, value = self.commands.get_nowait()
                except queue.Empty:
                    pass
                else:
                    if key == "find" and value is True:
                        try:
                            sock.sendall(frame(0xA0, b""))
                            self.stopped.wait(4)
                        finally:
                            sock.sendall(frame(0xA1, b""))
                        self.complete("Tone request sent. Some models suppress it while worn.")
                        continue
                    if key not in IDS or self.state.get(key) is None:
                        self.complete("Unavailable control.")
                        continue
                    raw = MODES.index(value) if key == "mode" else int(value)
                    sock.sendall(frame(IDS[key], bytes([raw])))
                    pending = (key, value)
                    deadline = time.monotonic() + 4
            try:
                chunk = sock.recv(2048)
            except TimeoutError:
                continue
            if not chunk:
                raise ConnectionError("Device disconnected")
            buffer.extend(chunk)
            for command, payload in packets(buffer):
                fields = decode(command, payload)
                if not fields:
                    continue
                if fields.get("ready") and not self.state["ready"]:
                    sock.sendall(frame(0x88, bytes((1, 2, 34))))
                if fields.get("mode") == "adaptive" or "adaptive" in self.state["modes"]:
                    fields["modes"] = MODES
                self.update(**fields)
                if pending and fields.get(pending[0]) == pending[1]:
                    self.complete()
                    pending = None
