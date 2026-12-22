"""Listening controls for identified HeyMelody models over RFCOMM on Windows."""
import ctypes
from dataclasses import dataclass
import queue
import socket
import struct
import sys
import time
from uuid import UUID

from bud_tools import HeyTools, DUAL, wear_text
from listening import BASIC_MODES, ListeningSession

SERVICE = "0000079a-d102-11e1-9b23-00025b00a5a5"
# Product-specific ANC, transparency and off masks, plus support for game mode.
PROFILES = {
    "065014": ((1, 4, 2), True),   # OnePlus Nord Buds 3
    "062414": ((1, 4, 2), True),   # OnePlus Nord Buds 2
    "062814": ((1, 4, 2), True),   # OnePlus Buds Ace
    "050c14": ((1, 4, 2), True),   # OnePlus Bullets Wireless Z2 ANC
    "063810": ((1, 4, 2), False),  # OPPO Enco Air2 Pro
    "062010": ((1, 4, 2), False),  # OPPO Enco Free2
    "050812": ((8, 2, 1), True),   # realme Buds Wireless 3
    "062412": ((8, 2, 1), True),   # realme Buds T300
    "065452": ((8, 2, 1), True),   # realme Buds T200
    "065852": ((8, 2, 1), True),   # realme Buds T200x
}
# Newer models report child-mode masks after a parent listening mode is selected.
# Slot data: QuickBuds model catalog, app/src/main/assets/models.json.
LEVELLED_MODELS = {
    "062014", "063014", "063414",  # Buds Pro 2 variants
    "063c14", "064014", "064414",  # Buds 3, Buds Pro 3, Nord Buds 3 Pro
    "065414", "066414", "066814", "067014", "067414", "067814",
}
for product_id in LEVELLED_MODELS:
    PROFILES[product_id] = ((2, 4, 1), False)
PROFILES.update({
    "060c14": ((8, 2, 1), False),  # Buds Pro (strong ANC)
    "061014": ((8, 2, 1), False),  # Buds Z2 (strong ANC)
    "064c14": ((1, 4, 2), False),  # Buds Ace 2
})
PARTS = {1: "Left", 2: "Right", 3: "Case"}
HEADER = struct.Struct("<HBH")
DEFAULT_RFCOMM_CHANNEL = 15


def _uuid_to_win_guid_bytes(uuid_str):
    return UUID(uuid_str).bytes_le


def control_channel(address, fallback=DEFAULT_RFCOMM_CHANNEL, service=SERVICE):
    """Query the headset's RFCOMM port via Winsock2 SDP (NS_BTH).

    Falls back to channel 15 when SDP lookup fails or when not on Windows.
    """
    if sys.platform != "win32":
        return fallback

    from ctypes import wintypes

    NS_BTH = 16
    LUP_RETURN_ADDR = 0x00000100
    LUP_FLUSHCACHE = 0x00001000
    AF_BTH = 32

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class SOCKADDR_BTH(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("addressFamily", wintypes.USHORT),
            ("btAddr", ctypes.c_ulonglong),
            ("serviceClassId", GUID),
            ("port", wintypes.ULONG),
        ]

    class SOCKET_ADDRESS(ctypes.Structure):
        _fields_ = [
            ("lpSockaddr", ctypes.c_void_p),
            ("iSockaddrLength", ctypes.c_int),
        ]

    class CSADDR_INFO(ctypes.Structure):
        _fields_ = [
            ("LocalAddr", SOCKET_ADDRESS),
            ("RemoteAddr", SOCKET_ADDRESS),
            ("iSocketType", ctypes.c_int),
            ("iProtocol", ctypes.c_int),
        ]

    class BLOB(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.ULONG),
            ("pBlobData", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    class WSAQUERYSETW(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("lpszServiceInstanceName", wintypes.LPWSTR),
            ("lpServiceClassId", ctypes.POINTER(GUID)),
            ("lpVersion", ctypes.c_void_p),
            ("lpszComment", wintypes.LPWSTR),
            ("dwNameSpace", wintypes.DWORD),
            ("lpNSProviderId", ctypes.c_void_p),
            ("lpszContext", wintypes.LPWSTR),
            ("dwNumberOfProtocols", wintypes.DWORD),
            ("lpafpProtocols", ctypes.c_void_p),
            ("lpszQueryString", wintypes.LPWSTR),
            ("dwNumberOfCsAddrs", wintypes.DWORD),
            ("lpcsaBuffer", ctypes.POINTER(CSADDR_INFO)),
            ("dwOutputFlags", wintypes.DWORD),
            ("lpBlob", ctypes.POINTER(BLOB)),
        ]

    try:
        ws2 = ctypes.windll.ws2_32
        ws2.WSALookupServiceBeginW.argtypes = [
            ctypes.POINTER(WSAQUERYSETW), wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)
        ]
        ws2.WSALookupServiceBeginW.restype = ctypes.c_int
        ws2.WSALookupServiceNextW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p
        ]
        ws2.WSALookupServiceNextW.restype = ctypes.c_int
        ws2.WSALookupServiceEnd.argtypes = [wintypes.HANDLE]
        ws2.WSALookupServiceEnd.restype = ctypes.c_int

        # The imported Python socket module has already initialized Winsock.

        service_guid = GUID.from_buffer_copy(_uuid_to_win_guid_bytes(service))
        clean_addr = address.replace(":", "").replace("-", "").upper()
        formatted_addr = f"({':'.join(clean_addr[i:i+2] for i in range(0, 12, 2))})"

        query = WSAQUERYSETW()
        query.dwSize = ctypes.sizeof(WSAQUERYSETW)
        query.dwNameSpace = NS_BTH
        query.lpServiceClassId = ctypes.pointer(service_guid)
        query.lpszContext = formatted_addr

        flags = LUP_RETURN_ADDR | LUP_FLUSHCACHE
        handle = wintypes.HANDLE()
        if ws2.WSALookupServiceBeginW(ctypes.byref(query), flags, ctypes.byref(handle)) != 0:
            return fallback

        try:
            buf_size = wintypes.DWORD(4096)
            buf = ctypes.create_string_buffer(buf_size.value)
            if ws2.WSALookupServiceNextW(handle, flags, ctypes.byref(buf_size), buf) == 0:
                result = ctypes.cast(buf, ctypes.POINTER(WSAQUERYSETW)).contents
                if result.dwNumberOfCsAddrs > 0 and result.lpcsaBuffer:
                    remote = result.lpcsaBuffer[0].RemoteAddr
                    if remote.lpSockaddr and remote.iSockaddrLength >= ctypes.sizeof(SOCKADDR_BTH):
                        sa = ctypes.cast(remote.lpSockaddr, ctypes.POINTER(SOCKADDR_BTH)).contents
                        if sa.addressFamily == AF_BTH and 1 <= sa.port <= 30:
                            return int(sa.port)
        finally:
            ws2.WSALookupServiceEnd(handle)
    except (OSError, ValueError, AttributeError):
        pass
    return fallback


class Link:
    def __init__(self, sock, on_push):
        self.sock = sock
        self.on_push = on_push
        self.seq = 0
        self.buffer = bytearray()

    def _try_extract(self):
        buf = self.buffer
        if buf and buf[0] != 0xAA:
            raise ValueError("Invalid earbud response.")
        size = 0
        for i, byte in enumerate(buf[1:4]):
            size |= (byte & 127) << (7 * i)
            if not byte & 128:
                start = i + 2
                if not 2 <= size <= 4096:
                    raise ValueError("Invalid earbud message length.")
                if len(buf) >= start + size:
                    frame = bytes(buf[start:start + size])
                    del buf[:start + size]
                    return frame
                return None
        if len(buf) >= 4:
            raise ValueError("Invalid earbud message length.")
        return None

    def receive(self, deadline):
        while True:
            frame = self._try_extract()
            if frame is not None:
                return frame
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Earbuds took too long to reply.")
            self.sock.settimeout(remaining)
            data = self.sock.recv(4096)
            if not data:
                raise ConnectionError("Earbud controls disconnected.")
            self.buffer.extend(data)

    def packet(self, deadline):
        frame = self.receive(deadline)
        if len(frame) < 7 or frame[0] & 7:
            return None
        cmd, seq, size = HEADER.unpack_from(frame, 2)
        if size > len(frame) - 7:
            raise ValueError("Incomplete earbud response.")
        data = frame[7:7 + size]
        if cmd == 0x0204:
            self.on_push(data)
        return cmd, seq, data

    def request(self, cmd, payload=b""):
        self.seq = self.seq % 190 + 1
        msg = b"\0\0" + HEADER.pack(cmd, self.seq, len(payload)) + payload
        self.sock.settimeout(3)
        self.sock.sendall(bytes((0xAA, len(msg))) + msg)
        deadline = time.monotonic() + 3
        while True:
            packet = self.packet(deadline)
            if packet and packet[:2] == (cmd | 0x8000, self.seq):
                return packet[2]


def pairs(data):
    if not data or len(data) != 1 + 2 * data[0]:
        return {}
    return dict(zip(data[1::2], data[2::2]))


@dataclass(frozen=True)
class Host:
    address: bytes  # In device-list wire order
    name: str
    connected: bool
    local: bool


def host_records(data):
    """Parse a complete device list. Paired history also appears in this report."""
    if not data:
        return None
    hosts = []
    pos = 1
    for _ in range(data[0]):
        if pos + 7 > len(data):
            return None
        length = data[pos + 6]
        end = pos + 7 + length
        if length < 3 or end > len(data):
            return None
        state, flags, name_len = data[pos + 7:pos + 10]
        if name_len > length - 3:
            return None
        name = data[pos + 10:pos + 10 + name_len].decode("utf-8", "replace")
        name = "".join(c for c in name if c.isprintable()).strip()
        hosts.append(Host(data[pos:pos + 6], name or "Unnamed device", state == 2, bool(flags & 1)))
        pos = end
    return tuple(hosts) if pos == len(data) else None


def connected_hosts(data):
    records = host_records(data)
    return tuple(h.name for h in records if h.connected) if records is not None else None


class Session(HeyTools, ListeningSession):
    fallback_channel = DEFAULT_RFCOMM_CHANNEL

    def __init__(self, address, notify):
        super().__init__(address, notify)
        self.wire_modes = {}
        self.report_modes = {}
        self.has_game = False
        self.has_dual = False
        self.can_forget = False

    def decode_mode(self, data):
        if data.startswith(b"\x01\x01") and 3 <= len(data) <= 6:
            mask = int.from_bytes(data[2:], "little")
            if mask in self.report_modes:
                return self.report_modes[mask]
            return next((mode for mode, value in self.wire_modes.items() if value == mask), None)
        return None

    def push(self, data):
        if data[:1] == b"\x04":
            self.fit_report(data[1:])
        elif data[:1] == b"\x02":
            self.update(placement=wear_text(data[1:]))
        elif data[:1] == b"\x01":
            self.battery(data[1:])
        elif data[:3] == b"\x03\x01\x01":
            self.update(mode=self.decode_mode(data[1:]))
        elif self.has_dual and data[:1] == b"\x06":
            self.publish_hosts(data[1:])
        elif data[:1] == b"\x05":
            values = pairs(data[1:])
            if self.has_game:
                self.game(values)
            if self.has_dual and values.get(17) in (0, 1):
                self.update(dual=bool(values[17]))

    def battery(self, data):
        values = pairs(data)
        if values:
            self.update(parts={
                PARTS[p]: v & 127
                for p, v in values.items()
                if p in PARTS and 0 < v & 127 <= 100
            })

    def game(self, values):
        if values.get(6) in (0, 1):
            self.update(game=bool(values[6]))

    def read_mode(self, link):
        data = link.request(0x010C, b"\x01\x01")
        self.update(mode=self.decode_mode(data[1:]) if data[:1] == b"\0" else None)

    def read_game(self, link):
        data = link.request(0x010D, b"\x01\x06")
        if data[:1] == b"\0":
            self.game(pairs(data[1:]))

    def read_dual(self, link):
        try:
            data = link.request(0x010D, b"\x01\x11")
        except TimeoutError:
            data = b""
        value = pairs(data[1:]).get(17) if data[:1] == b"\0" else None
        self.update(dual=bool(value) if value in (0, 1) else None)

    def read_hosts(self, link):
        try:
            data = link.request(0x0112)
        except TimeoutError:
            data = b""
        self.publish_hosts(data[1:] if data[:1] == b"\0" else b"")

    def publish_hosts(self, data):
        records = host_records(data)
        names = tuple(h.name for h in records if h.connected) if records is not None else None
        self.update(hosts=names, records=records,
                    host_target="" if self.can_forget and records else None)

    def forget_host(self, link, address):
        self.read_hosts(link)
        records = self.state.get("records")
        if not self.can_forget or not any(h.address == address and not h.local for h in records or ()):
            self.complete("Device list changed. Check the selected device and try again.")
            return
        try:
            link.request(0x040B, b"\x01" + address + b"\x02")
        except TimeoutError:
            pass
        for delay in (0.2, 0.6, 1.0):
            if self.stopped.wait(delay):
                return
            self.read_hosts(link)
            records = self.state.get("records")
            if records is not None and all(h.address != address for h in records):
                self.complete("Device removed from the headphones.")
                return
        self.complete("The headphones didn’t confirm removal. Check the device list.")

    def refresh(self, link):
        self.read_mode(link)
        data = link.request(0x0106)
        if data[:1] == b"\0":
            self.battery(data[1:])
        if self.has_game:
            self.read_game(link)
        if self.has_dual:
            self.read_dual(link)
            if self.state.get("dual") is not None:
                self.read_hosts(link)

    def apply(self, link, kind, value):
        if kind not in ("forget", "mode", "game", "dual"):
            self.extra_action(link, kind, value)
            return
        if kind == "forget":
            self.forget_host(link, value)
            return
        if kind == "mode" and value in self.wire_modes:
            mask = self.wire_modes[value]
            payload = mask.to_bytes((mask.bit_length() + 7) // 8, "little")
            reply = link.request(0x0404, b"\x01\x01" + payload)
            read = self.read_mode
        elif kind == "game" and self.has_game and type(value) is bool:
            reply = link.request(0x0403, bytes((6, int(value))))
            read = self.read_game
        elif kind == "dual" and self.has_dual and self.state.get("dual") is not None and type(value) is bool:
            reply = link.request(0x0403, bytes((17, int(value))))
            read = self.read_dual
        else:
            raise ValueError("Unknown earbud setting.")
        for delay in (0.12, 0.45, 0.65):
            if self.stopped.wait(delay):
                return
            read(link)
            if self.state[kind] == value:
                if kind == "dual":
                    self.read_hosts(link)
                self.update(ready=True, note="", completed=self.state["completed"] + 1)
                return
            if reply[:1] != b"\0":
                break
        note = (
            "Put the earbuds in your ears and try again."
            if reply[:1] == b"\x0e"
            else "The earbuds didn’t confirm that change. Try again."
        )
        self.update(ready=True, note=note, completed=self.state["completed"] + 1)

    def run(self):
        if not hasattr(socket, "AF_BLUETOOTH") or not hasattr(socket, "BTPROTO_RFCOMM"):
            self.unavailable("Bluetooth RFCOMM sockets are unavailable in this Python build.")
            return
        try:
            channel = control_channel(self.address, self.fallback_channel)
            if channel is None:
                self.update(ready=True, note="")
                return
            with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM) as sock:
                sock.settimeout(5)
                sock.connect((self.address, channel))
                link = Link(sock, self.push)
                product = link.request(0x0103)
                product_id = product[1:][::-1].hex() if len(product) == 4 and product[0] == 0 else None
                profile = PROFILES.get(product_id) if product_id else None
                if not profile:
                    self.update(ready=True, parts={}, note="This model has no listening-control profile in Bud Desk.")
                    return
                self.has_dual = product_id in DUAL
                if product_id in {"050812", "065452", "065852"}:
                    try:
                        caps = link.request(0x0100)
                    except TimeoutError:
                        caps = b""
                    self.can_forget = caps[:1] == b"\0" and bool(
                        int.from_bytes(caps[1:], "little") & (1 << 29)
                    )
                    self.update(can_forget=self.can_forget)
                masks, self.has_game = profile
                self.has_game |= product_id in {"061014", "063c14", "064414", "065414", "066814", "067014", "067814"}
                self.wire_modes = dict(zip(BASIC_MODES, masks))
                if product_id in LEVELLED_MODELS:
                    self.report_modes = {8: "off", 16: "anc", 32: "anc", 64: "anc",
                                         128: "anc", 256: "transparency"}
                elif product_id in ("060c14", "061014"):
                    self.report_modes = {4: "anc"}
                    if product_id == "060c14":
                        self.report_modes[16] = "anc"
                if product_id in ("065414", "067814"):
                    self.wire_modes["adaptive"] = 1 << 11
                self.update(modes=tuple(self.wire_modes))
                self.refresh(link)
                self.update(ready=True, note="")
                if not self.stopped.is_set():
                    self.discover(link, product_id)
                refresh_at = time.monotonic() + 45
                while not self.stopped.is_set():
                    try:
                        action = self.commands.get_nowait()
                    except queue.Empty:
                        action = None
                    if action:
                        self.apply(link, *action)
                    elif time.monotonic() >= refresh_at:
                        self.refresh(link)
                        refresh_at = time.monotonic() + 45
                    elif link.buffer:
                        link.packet(time.monotonic() + 3)
                    else:
                        sock.settimeout(0.2)
                        try:
                            data = sock.recv(4096)
                        except (socket.timeout, TimeoutError):
                            continue
                        if not data:
                            raise ConnectionError("Earbud controls disconnected.")
                        link.buffer.extend(data)
                        while link.buffer:
                            link.packet(time.monotonic() + 3)
        except (OSError, ValueError) as error:
            self.unavailable(f"Listening controls unavailable ({error}).")


class DiscoveredSession(Session):
    """For unclassified devices, open only a positively identified HeyMelody service."""
    fallback_channel = None
