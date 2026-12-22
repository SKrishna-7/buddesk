"""Soundcore state layouts from the OpenSCQ30 / QuickBuds protocol notes."""
import queue
import socket
import time
from listening import ListeningSession
if __package__:
    from oneplus import control_channel
else:
    from oneplus_win import control_channel

PREFIX = "0cf12d31-fac3-4553-bd80-d6832e7"
SPP = "00001101-0000-1000-8000-00805f9b34fb"
MODES = ("anc", "transparency", "off")
# Model, serial offset, mode offset, mode length. Require a matching serial prefix.
LAYOUTS = (("3004", 7, 35, 4), ("3027", 44, 35, 4), ("3028", 44, 35, 4),
           ("3029", 44, 35, 4), ("3030", 44, 35, 4), ("3040", 7, 49, 6),
           ("3936", 16, 117, 6))
HEADER = bytes.fromhex("09 ff 00 00 01")


def service(services, name):
    for uuid in services:
        if uuid.lower().startswith(PREFIX):
            return uuid
    return SPP if name.lower().startswith("soundcore") else None


def frame(command, payload=b""):
    body = bytes.fromhex("08 ee 00 00 00") + command + (len(payload)+10).to_bytes(2, "little") + payload
    return body + bytes([sum(body) & 255])


def packets(buffer):
    while len(buffer) >= 10:
        if not buffer.startswith(HEADER):
            del buffer[0]
            continue
        size = int.from_bytes(buffer[7:9], "little")
        if not 10 <= size <= 4096:
            del buffer[0]
            continue
        if len(buffer) < size:
            break
        data = buffer[:size]
        del buffer[:size]
        if sum(data[:-1]) & 255 == data[-1]:
            yield bytes(data[5:7]), bytes(data[9:-1])


def decode(data):
    for model, serial, start, size in LAYOUTS:
        if len(data) < max(serial+16, start+size) or data[serial:serial+4] != model.encode():
            continue
        group = data[start:start+size]
        if group[0] >= len(MODES):
            continue
        values = {"Headphones": data[0]*20}
        fields = dict(model="Soundcore A"+model, modes=MODES, mode=MODES[group[0]], group=group)
        if model in ("3027", "3028", "3029", "3030"):
            for index, gain in enumerate(data[4:12]):
                fields[f"band_{index}"] = gain - 120
        if model == "3936":
            values = {"Left": data[2]*20, "Right": data[3]*20}
            if len(data) > 124:
                values["Case"] = data[124]*10
            if len(data) > 130 and data[130] <= 1:
                fields["game"] = bool(data[130])
            if len(data) > 127 and data[127] <= 1:
                fields["dual"] = bool(data[127])
        if model == "3040" and len(data) > 62 and data[62] <= 1:
            fields["dual"] = bool(data[62])
        if model in ("3027", "3030") and len(data) > 60 and data[60] <= 1:
            fields["wear"] = bool(data[60])
        fields["parts"] = {k: v for k, v in values.items() if v <= 100}
        fields["firmware"] = "Firmware " + data[serial-5:serial].decode("ascii", "replace")
        return fields
    return {}


class SoundcoreSession(ListeningSession):
    def run(self):
        try:
            port = control_channel(self.address, None, self.service)
            if port is None:
                raise OSError("Soundcore service unavailable")
            with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM) as sock:
                sock.settimeout(5)
                sock.connect((self.address, port))
                self.listen(sock)
        except (AttributeError, OSError, ValueError) as error:
            self.unavailable(f"Soundcore controls unavailable ({error}).")

    def listen(self, sock):
        buffer = bytearray()
        request = frame(b"\x01\x01")
        sock.sendall(request)
        sock.settimeout(0.2)
        refresh = time.monotonic() + 2
        deadline = time.monotonic() + 7
        pending = None
        while not self.stopped.is_set():
            now = time.monotonic()
            if now >= deadline:
                if not self.state["ready"]:
                    raise TimeoutError("No recognized Soundcore state")
                if pending:
                    self.complete("The headphones did not confirm the change.")
                    pending = None
            if now >= refresh:
                sock.sendall(request)
                refresh = now + 30
            if self.state["ready"] and not pending:
                try:
                    key, value = self.commands.get_nowait()
                except queue.Empty:
                    pass
                else:
                    codes = {"dual": b"\x0b\x84", "game": b"\x01\x87", "wear": b"\x01\x81"}
                    if key == "mode" and value in MODES:
                        group = bytes([MODES.index(value)]) + self.state["group"][1:]
                        sock.sendall(frame(b"\x06\x81", group))
                    elif key.startswith("band_") and key in self.state and -120 <= value <= 120:
                        curve = bytearray(self.state[f"band_{i}"] + 120 for i in range(8))
                        curve[int(key[5:])] = value + 120
                        sock.sendall(frame(b"\x02\x81", b"\xfe\xfe" + curve))
                    elif key in codes and self.state.get(key) is not None and type(value) is bool:
                        sock.sendall(frame(codes[key], bytes([value])))
                    else:
                        self.complete("Unavailable setting.")
                        continue
                    pending = (key, value)
                    refresh, deadline = now + 0.3, now + 5
            try:
                chunk = sock.recv(2048)
            except TimeoutError:
                continue
            if not chunk:
                raise ConnectionError("Device disconnected")
            buffer.extend(chunk)
            for command, payload in packets(buffer):
                if command == b"\x06\x01" and len(payload) == len(self.state.get("group", b"")) and payload and payload[0] < 3:
                    self.update(group=payload, mode=MODES[payload[0]])
                if command != b"\x01\x01":
                    continue
                fields = decode(payload)
                if not fields:
                    self.unavailable("No Soundcore profile for this model.")
                    return
                self.update(**fields, ready=True, note="")
                refresh = time.monotonic() + 30
                if pending and fields.get(pending[0]) == pending[1]:
                    self.complete()
                    pending = None
