"""User-mode transport for an already registered, compatible AAP profile driver."""
import ctypes
from ctypes import wintypes
import struct
from uuid import UUID

INTERFACE = UUID("c0ffee00-1337-4a5b-9e6f-a1b2c3d4e5f6")


class AapDevice:
    def __enter__(self):
        cfg = ctypes.WinDLL("cfgmgr32")
        guid = ctypes.create_string_buffer(INTERFACE.bytes_le)
        length = wintypes.ULONG()
        if cfg.CM_Get_Device_Interface_List_SizeW(ctypes.byref(length), guid, None, 0):
            raise OSError("Cannot enumerate Windows AAP interfaces")
        paths = ctypes.create_unicode_buffer(max(2, length.value))
        if cfg.CM_Get_Device_Interface_ListW(guid, None, paths, len(paths), 0):
            raise OSError("AAP interfaces changed. Retry the connection.")
        devices = [p for p in paths[:].split("\0") if p]
        if len(devices) != 1:
            raise OSError("A single active compatible Windows AAP driver interface is required")
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        open_device = self.kernel.CreateFileW
        open_device.restype = wintypes.HANDLE
        open_device.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        handle = open_device(devices[0], 0xc0000000, 0, None, 3, 0, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        self.handle = wintypes.HANDLE(handle)
        return self

    def __exit__(self, *_):
        try:
            if getattr(self, "connected", False):
                self.ioctl(0x80002004)
        finally:
            self.kernel.CloseHandle(self.handle)

    def ioctl(self, operation, data=b"", size=0):
        output = ctypes.create_string_buffer(size) if size else None
        received = wintypes.DWORD()
        if not self.kernel.DeviceIoControl(self.handle, wintypes.DWORD(operation), data, len(data),
                                           output, size, ctypes.byref(received), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return output.raw[:received.value] if output else b""

    def connect(self, address):
        # Leave an existing channel under its current owner.
        status = self.ioctl(0x80002010, size=32)
        if len(status) < 4 or int.from_bytes(status[:4], "little") != 0:
            raise OSError("AAP driver already has an active session")
        address_value = int(address.replace(":", "").replace("-", ""), 16)
        reply = self.ioctl(0x80002000, struct.pack("<QH", address_value, 0x1001), 8)
        if len(reply) < 4 or not int.from_bytes(reply[:4], "little"):
            raise OSError("AirPods declined the control connection")

        self.connected = True

    def send(self, packet):
        self.ioctl(0x80002008, packet)

    def receive(self):
        try:
            return self.ioctl(0x8000200c, struct.pack("<I", 250), 4096)
        except OSError as error:
            if error.winerror in (121, 1460):
                return b""
            raise
