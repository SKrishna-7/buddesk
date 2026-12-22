"""Read Windows Bluetooth headphone state, battery levels, and manage connections."""
import ctypes
from ctypes import wintypes
from galaxy import SERVICE as GALAXY_SERVICE
from soundcore import service as soundcore_service
from dataclasses import dataclass
import re
import sys
from uuid import UUID

from audio_win import endpoint_matches_device
from airpods_meta import SERVICE as APPLE_SERVICE
from oneplus_win import SERVICE as HEYMELODY_SERVICE

# Classic audio sink, headset, hands-free, LE Audio stream control, and hearing aid.
AUDIO_SERVICES = {
    f"0000{service}-0000-1000-8000-00805f9b34fb"
    for service in ("110b", "1108", "111e", "1131", "184e", "1854")
}
A2DP_SINK_UUID = "0000110b-0000-1000-8000-00805f9b34fb"
HANDSFREE_UUID = "0000111e-0000-1000-8000-00805f9b34fb"
HEADSET_UUID = "00001108-0000-1000-8000-00805f9b34fb"
CONNECT_SERVICE_ORDER = (A2DP_SINK_UUID, HANDSFREE_UUID, HEADSET_UUID)

# DEVPKEY_Bluetooth_Battery = {104EA319-6EE2-4701-BD47-8DDBF425BBE5}, 2
DEVPKEY_BT_BATTERY_GUID = "104ea319-6ee2-4701-bd47-8ddbf425bbe5"
DEVPKEY_BT_BATTERY_PID = 2

# DEVPROP_TYPE_* values returned by SetupDiGetDevicePropertyW
DEVPROP_TYPE_BYTE = 0x00000003
DEVPROP_TYPE_UINT32 = 0x00000007

DIGCF_PRESENT = 0x00000002
DIGCF_ALLCLASSES = 0x00000004
BLUETOOTH_SERVICE_DISABLE = 0x00
BLUETOOTH_SERVICE_ENABLE = 0x01

_MAC_HEX_RE = re.compile(r"([0-9A-Fa-f]{12})")


def format_bt_addr(addr_int):
    """Convert a 64-bit little-endian Win32 BLUETOOTH_ADDRESS integer to AA:BB:CC:DD:EE:FF."""
    return ":".join(f"{(addr_int >> shift) & 0xFF:02X}" for shift in (40, 32, 24, 16, 8, 0))


def parse_bt_addr(address):
    """Convert AA:BB:CC:DD:EE:FF (or 12 hex digits) to a Win32 BLUETOOTH_ADDRESS integer."""
    clean = address.replace(":", "").replace("-", "").strip()
    if len(clean) != 12:
        raise ValueError(f"Invalid Bluetooth address: {address!r}")
    return int(clean, 16)


def normalize_mac(address):
    return address.replace(":", "").replace("-", "").strip().upper()


def is_headphone(device_class, services, name="", address="", endpoints=()):
    """Identify Bluetooth audio headsets/headphones from CoD or service UUIDs."""
    # Bluetooth Assigned Numbers: Audio/Video major (0x0400),
    # wearable headset (1), hands-free (2), headphones (6) minors.
    major = device_class & 0x1F00
    minor = (device_class >> 2) & 0x3F
    classic_headset = major == 0x0400 and minor in (1, 2, 6)
    service_set = {s.lower() for s in services}
    has_audio_uuid = bool(service_set & (AUDIO_SERVICES | {APPLE_SERVICE, HEYMELODY_SERVICE}))
    if classic_headset or has_audio_uuid:
        return True
    # Fallback when Windows didn't enumerate installed services yet and CoD is missing.
    lower = (name or "").lower()
    if major in (0, 0x0400) and any(k in lower for k in ("airpods", "buds", "headphone", "headset", "earphone", "earbud", "bullets wireless")):
        return True
    return any(endpoint_matches_device(label, instance, name, address) for label, instance in endpoints)


def pick_driver(services, name=""):
    service_set = {s.lower() for s in services}
    if APPLE_SERVICE in service_set:
        return "apple"
    if soundcore_service(service_set, name):
        return "soundcore"
    if GALAXY_SERVICE in service_set or re.search(r"galaxy buds\s*(?:[234]|fe|core)", name, re.I):
        return "galaxy"
    if HEYMELODY_SERVICE in service_set:
        return "heymelody"
    # InstalledServices lists installed Windows profiles, not every remote SDP service.
    # A model name is only a hint: the RFCOMM backend verifies the product before writes.
    if re.search(r"\b(oneplus\s+(?:nord\s+)?(?:buds|bullets)|nord\s+buds|oppo\s+enco|realme\s+buds)\b", name, re.I):
        return "heymelody"
    if re.search(r"\bairpods\b", name, re.I):
        return "apple"
    return None


def extract_battery_from_devprop(prop_type, raw_bytes):
    """Decode DEVPKEY_Bluetooth_Battery from SetupAPI property bytes."""
    if prop_type == DEVPROP_TYPE_BYTE and len(raw_bytes) >= 1:
        val = raw_bytes[0]
        return val if 0 <= val <= 100 else None
    if prop_type == DEVPROP_TYPE_UINT32 and len(raw_bytes) >= 4:
        val = int.from_bytes(raw_bytes[:4], "little", signed=False)
        return val if 0 <= val <= 100 else None
    return None


def match_instance_mac(instance_id, target_macs):
    """Return the normalized MAC address referenced by a Windows PnP instance ID."""
    upper = instance_id.upper()
    if not (upper.startswith("BTHENUM\\") or upper.startswith("BTHLE\\") or upper.startswith("BTHLEDEVICE\\")):
        return None
    for candidate in _MAC_HEX_RE.findall(upper):
        if candidate in target_macs:
            return candidate
    return None


@dataclass
class Headset:
    path: str           # Normalized MAC string used as stable ID
    name: str
    address: str        # AA:BB:CC:DD:EE:FF
    connected: bool
    powered: bool
    charge: int | None
    driver: str | None = None
    services: tuple[str, ...] = ()
    device_class: int = 0


def _build_win32_bindings():
    """Create ctypes structs and function bindings for Windows BluetoothAPIs & SetupAPI."""
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class DEVPROPKEY(ctypes.Structure):
        _fields_ = [
            ("fmtid", GUID),
            ("pid", wintypes.ULONG),
        ]

    class SYSTEMTIME(ctypes.Structure):
        _fields_ = [
            ("wYear", wintypes.WORD),
            ("wMonth", wintypes.WORD),
            ("wDayOfWeek", wintypes.WORD),
            ("wDay", wintypes.WORD),
            ("wHour", wintypes.WORD),
            ("wMinute", wintypes.WORD),
            ("wSecond", wintypes.WORD),
            ("wMilliseconds", wintypes.WORD),
        ]

    class BLUETOOTH_FIND_RADIO_PARAMS(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD)]

    class BLUETOOTH_DEVICE_SEARCH_PARAMS(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("fReturnAuthenticated", wintypes.BOOL),
            ("fReturnRemembered", wintypes.BOOL),
            ("fReturnUnknown", wintypes.BOOL),
            ("fReturnConnected", wintypes.BOOL),
            ("fIssueInquiry", wintypes.BOOL),
            ("cTimeoutMultiplier", ctypes.c_ubyte),
            ("hRadio", wintypes.HANDLE),
        ]

    class BLUETOOTH_DEVICE_INFO(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("Address", ctypes.c_ulonglong),
            ("ulClassofDevice", wintypes.ULONG),
            ("fConnected", wintypes.BOOL),
            ("fRemembered", wintypes.BOOL),
            ("fAuthenticated", wintypes.BOOL),
            ("stLastSeen", SYSTEMTIME),
            ("stLastUsed", SYSTEMTIME),
            ("szName", wintypes.WCHAR * 248),
        ]

    class SP_DEVINFO_DATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("ClassGuid", GUID),
            ("DevInst", wintypes.DWORD),
            ("Reserved", ctypes.c_size_t),
        ]

    bt = ctypes.windll.LoadLibrary("bthprops.cpl")
    setupapi = ctypes.windll.LoadLibrary("setupapi.dll")
    kernel32 = ctypes.windll.kernel32

    bt.BluetoothFindFirstRadio.argtypes = [
        ctypes.POINTER(BLUETOOTH_FIND_RADIO_PARAMS), ctypes.POINTER(wintypes.HANDLE)
    ]
    bt.BluetoothFindFirstRadio.restype = wintypes.HANDLE
    bt.BluetoothFindRadioClose.argtypes = [wintypes.HANDLE]
    bt.BluetoothFindRadioClose.restype = wintypes.BOOL
    bt.BluetoothFindFirstDevice.argtypes = [
        ctypes.POINTER(BLUETOOTH_DEVICE_SEARCH_PARAMS), ctypes.POINTER(BLUETOOTH_DEVICE_INFO)
    ]
    bt.BluetoothFindFirstDevice.restype = wintypes.HANDLE
    bt.BluetoothFindNextDevice.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(BLUETOOTH_DEVICE_INFO)
    ]
    bt.BluetoothFindNextDevice.restype = wintypes.BOOL
    bt.BluetoothFindDeviceClose.argtypes = [wintypes.HANDLE]
    bt.BluetoothFindDeviceClose.restype = wintypes.BOOL
    bt.BluetoothEnumerateInstalledServices.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(BLUETOOTH_DEVICE_INFO),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(GUID),
    ]
    bt.BluetoothEnumerateInstalledServices.restype = wintypes.DWORD
    bt.BluetoothSetServiceState.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(BLUETOOTH_DEVICE_INFO),
        ctypes.POINTER(GUID),
        wintypes.DWORD,
    ]
    bt.BluetoothSetServiceState.restype = wintypes.DWORD
    bt.BluetoothRemoveDevice.argtypes = [ctypes.POINTER(ctypes.c_ulonglong)]
    bt.BluetoothRemoveDevice.restype = wintypes.DWORD

    setupapi.SetupDiGetClassDevsW.argtypes = [
        ctypes.POINTER(GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD
    ]
    setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL
    setupapi.SetupDiEnumDeviceInfo.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(SP_DEVINFO_DATA)
    ]
    setupapi.SetupDiEnumDeviceInfo.restype = wintypes.BOOL
    setupapi.SetupDiGetDeviceInstanceIdW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(SP_DEVINFO_DATA),
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    setupapi.SetupDiGetDeviceInstanceIdW.restype = wintypes.BOOL
    setupapi.SetupDiGetDevicePropertyW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(SP_DEVINFO_DATA),
        ctypes.POINTER(DEVPROPKEY),
        ctypes.POINTER(wintypes.ULONG),
        ctypes.POINTER(ctypes.c_ubyte),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.DWORD,
    ]
    setupapi.SetupDiGetDevicePropertyW.restype = wintypes.BOOL

    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    return {
        "bt": bt,
        "setupapi": setupapi,
        "kernel32": kernel32,
        "GUID": GUID,
        "DEVPROPKEY": DEVPROPKEY,
        "BLUETOOTH_FIND_RADIO_PARAMS": BLUETOOTH_FIND_RADIO_PARAMS,
        "BLUETOOTH_DEVICE_SEARCH_PARAMS": BLUETOOTH_DEVICE_SEARCH_PARAMS,
        "BLUETOOTH_DEVICE_INFO": BLUETOOTH_DEVICE_INFO,
        "SP_DEVINFO_DATA": SP_DEVINFO_DATA,
    }


class Devices:
    """Enumerates and controls paired Bluetooth headphones on Windows."""

    def __init__(self):
        self._win = None
        self.last_error = ""
        if sys.platform == "win32":
            try:
                self._win = _build_win32_bindings()
            except OSError as error:
                self.last_error = f"Bluetooth API unavailable ({error})."

    def _open_radio(self):
        w = self._win
        if not w:
            return None, None
        params = w["BLUETOOTH_FIND_RADIO_PARAMS"]()
        params.dwSize = ctypes.sizeof(w["BLUETOOTH_FIND_RADIO_PARAMS"])
        radio_handle = wintypes.HANDLE()
        find_handle = w["bt"].BluetoothFindFirstRadio(ctypes.byref(params), ctypes.byref(radio_handle))
        if not find_handle:
            return None, None
        return find_handle, radio_handle

    def _close_radio(self, find_handle, radio_handle):
        if not self._win:
            return
        if radio_handle:
            self._win["kernel32"].CloseHandle(radio_handle)
        if find_handle:
            self._win["bt"].BluetoothFindRadioClose(find_handle)

    def _installed_services(self, radio_handle, dev_info):
        w = self._win
        bt = w["bt"]
        GUID = w["GUID"]
        count = wintypes.DWORD(64)
        guids = (GUID * count.value)()
        status = bt.BluetoothEnumerateInstalledServices(
            radio_handle, ctypes.byref(dev_info), ctypes.byref(count), guids
        )
        if status == 234 and count.value > 64:  # ERROR_MORE_DATA
            guids = (GUID * count.value)()
            status = bt.BluetoothEnumerateInstalledServices(
                radio_handle, ctypes.byref(dev_info), ctypes.byref(count), guids
            )
        if status != 0:
            return ()
        result = []
        for i in range(count.value):
            raw = bytes(guids[i])
            result.append(str(UUID(bytes_le=raw)).lower())
        return tuple(result)

    def _pnp_metadata(self, target_macs):
        """Collect battery properties and service UUIDs associated with each Bluetooth address."""
        if not self._win or not target_macs:
            return {}, {}
        w = self._win
        setupapi = w["setupapi"]
        GUID = w["GUID"]
        DEVPROPKEY = w["DEVPROPKEY"]
        SP_DEVINFO_DATA = w["SP_DEVINFO_DATA"]

        invalid_handle = ctypes.c_void_p(-1).value
        dev_set = setupapi.SetupDiGetClassDevsW(None, None, None, DIGCF_PRESENT | DIGCF_ALLCLASSES)
        if not dev_set or dev_set == invalid_handle:
            return {}, {}

        key = DEVPROPKEY()
        key.fmtid = GUID.from_buffer_copy(UUID(DEVPKEY_BT_BATTERY_GUID).bytes_le)
        key.pid = DEVPKEY_BT_BATTERY_PID

        found = {}
        services = {}
        try:
            index = 0
            info = SP_DEVINFO_DATA()
            info.cbSize = ctypes.sizeof(SP_DEVINFO_DATA)
            id_buf = ctypes.create_unicode_buffer(512)
            prop_buf = (ctypes.c_ubyte * 16)()
            prop_type = wintypes.ULONG(0)
            req_size = wintypes.DWORD(0)

            while setupapi.SetupDiEnumDeviceInfo(dev_set, index, ctypes.byref(info)):
                index += 1
                if not setupapi.SetupDiGetDeviceInstanceIdW(
                    dev_set, ctypes.byref(info), id_buf, len(id_buf), ctypes.byref(req_size)
                ):
                    continue
                mac = match_instance_mac(id_buf.value, target_macs)
                if not mac:
                    continue
                match = re.match(r"BTHENUM\\\{([0-9a-f-]{36})\}", id_buf.value, re.I)
                if match:
                    services.setdefault(mac, set()).add(match[1].lower())
                prop_type.value = 0
                req_size.value = 0
                ok = setupapi.SetupDiGetDevicePropertyW(
                    dev_set,
                    ctypes.byref(info),
                    ctypes.byref(key),
                    ctypes.byref(prop_type),
                    prop_buf,
                    ctypes.sizeof(prop_buf),
                    ctypes.byref(req_size),
                    0,
                )
                if ok and req_size.value > 0:
                    level = extract_battery_from_devprop(
                        prop_type.value, bytes(prop_buf[:req_size.value])
                    )
                    if level is not None:
                        found[mac] = level
        finally:
            setupapi.SetupDiDestroyDeviceInfoList(dev_set)
        return found, services

    def list(self, endpoints=(), include_unclassified=False):
        if sys.platform != "win32" or not self._win:
            return []
        w = self._win
        bt = w["bt"]
        find_handle, radio_handle = self._open_radio()
        powered = bool(radio_handle)
        candidates = []

        try:
            search = w["BLUETOOTH_DEVICE_SEARCH_PARAMS"]()
            search.dwSize = ctypes.sizeof(w["BLUETOOTH_DEVICE_SEARCH_PARAMS"])
            search.fReturnAuthenticated = True
            search.fReturnRemembered = True
            search.fReturnUnknown = False
            search.fReturnConnected = True
            search.fIssueInquiry = False
            search.cTimeoutMultiplier = 0
            search.hRadio = radio_handle

            info = w["BLUETOOTH_DEVICE_INFO"]()
            info.dwSize = ctypes.sizeof(w["BLUETOOTH_DEVICE_INFO"])
            dev_find = bt.BluetoothFindFirstDevice(ctypes.byref(search), ctypes.byref(info))
            if not dev_find:
                return []
            try:
                while True:
                    services = self._installed_services(radio_handle, info) if radio_handle else ()
                    address = format_bt_addr(info.Address)
                    name = (info.szName or "").strip() or address
                    if info.fAuthenticated or info.fRemembered or info.fConnected:
                        candidates.append((address, name, bool(info.fConnected), info.ulClassofDevice, services))
                    info = w["BLUETOOTH_DEVICE_INFO"]()
                    info.dwSize = ctypes.sizeof(w["BLUETOOTH_DEVICE_INFO"])
                    if not bt.BluetoothFindNextDevice(dev_find, ctypes.byref(info)):
                        break
            finally:
                bt.BluetoothFindDeviceClose(dev_find)
        finally:
            self._close_radio(find_handle, radio_handle)

        target_macs = {normalize_mac(addr) for addr, *_ in candidates}
        batteries, pnp_services = self._pnp_metadata(target_macs)

        result = []
        for address, name, connected, device_class, services in candidates:
            mac = normalize_mac(address)
            services = tuple(sorted(set(services).union(pnp_services.get(mac, ()))))
            if not include_unclassified and not is_headphone(device_class, services, name, address, endpoints):
                continue
            result.append(
                Headset(
                    path=mac,
                    name=name,
                    address=address,
                    connected=connected,
                    powered=powered,
                    charge=batteries.get(mac) if connected else None,
                    driver=pick_driver(services, name),
                    services=services,
                    device_class=int(device_class),
                )
            )
        return sorted(result, key=lambda d: (not d.connected, d.name.casefold(), d.path))

    def _find_device_info(self, radio_handle, address):
        w = self._win
        bt = w["bt"]
        target = parse_bt_addr(address)
        search = w["BLUETOOTH_DEVICE_SEARCH_PARAMS"]()
        search.dwSize = ctypes.sizeof(w["BLUETOOTH_DEVICE_SEARCH_PARAMS"])
        search.fReturnAuthenticated = True
        search.fReturnRemembered = True
        search.fReturnUnknown = False
        search.fReturnConnected = True
        search.fIssueInquiry = False
        search.cTimeoutMultiplier = 0
        search.hRadio = radio_handle
        info = w["BLUETOOTH_DEVICE_INFO"]()
        info.dwSize = ctypes.sizeof(w["BLUETOOTH_DEVICE_INFO"])
        dev_find = bt.BluetoothFindFirstDevice(ctypes.byref(search), ctypes.byref(info))
        if not dev_find:
            return None
        try:
            while True:
                if info.Address == target:
                    return info
                info = w["BLUETOOTH_DEVICE_INFO"]()
                info.dwSize = ctypes.sizeof(w["BLUETOOTH_DEVICE_INFO"])
                if not bt.BluetoothFindNextDevice(dev_find, ctypes.byref(info)):
                    break
        finally:
            bt.BluetoothFindDeviceClose(dev_find)
        return None

    def set_connected(self, address, connect):
        """Enable or disable Bluetooth audio services for a paired headset.

        Raises OSError with a user-readable message on failure.
        """
        if sys.platform != "win32" or not self._win:
            raise OSError("Bluetooth controls are only available on Windows.")
        w = self._win
        bt = w["bt"]
        find_handle, radio_handle = self._open_radio()
        if not radio_handle:
            raise OSError("Bluetooth is turned off or no adapter was found.")
        try:
            info = self._find_device_info(radio_handle, address)
            if not info:
                raise OSError("Headphones are no longer paired.")
            installed = set(self._installed_services(radio_handle, info))
            targets = [u for u in CONNECT_SERVICE_ORDER if u in installed] or list(CONNECT_SERVICE_ORDER)
            state = BLUETOOTH_SERVICE_ENABLE if connect else BLUETOOTH_SERVICE_DISABLE
            succeeded = 0
            last_code = 0
            for uuid_str in targets:
                guid = w["GUID"].from_buffer_copy(UUID(uuid_str).bytes_le)
                status = bt.BluetoothSetServiceState(
                    radio_handle, ctypes.byref(info), ctypes.byref(guid), state
                )
                if status == 0:
                    succeeded += 1
                else:
                    last_code = status
            if succeeded == 0:
                action = "Connect" if connect else "Disconnect"
                raise OSError(f"{action} failed (Win32 error {last_code}).")
        finally:
            self._close_radio(find_handle, radio_handle)

    def remove_device(self, address):
        """Unpair a Bluetooth device from Windows."""
        if sys.platform != "win32" or not self._win:
            raise OSError("Bluetooth controls are only available on Windows.")
        addr = ctypes.c_ulonglong(parse_bt_addr(address))
        status = self._win["bt"].BluetoothRemoveDevice(ctypes.byref(addr))
        if status != 0:
            raise OSError(f"Win32 error {status}")
