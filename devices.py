"""Read Ubuntu's Bluetooth device and battery state over the system bus."""
from windows.galaxy import SERVICE as GALAXY_SERVICE
from windows.soundcore import service as soundcore_service
from dataclasses import dataclass

from gi.repository import Gio, GLib
from airpods import SERVICE as APPLE_SERVICE
from oneplus import SERVICE as HEYMELODY_SERVICE

DEVICE = "org.bluez.Device1"
BATTERY = "org.bluez.Battery1"
ADAPTER = "org.bluez.Adapter1"
UPOWER = "org.freedesktop.UPower"
UP_ROOT = "/org/freedesktop/UPower"


def prop(proxy, name, fallback=None):
    value = proxy.get_cached_property(name) if proxy else None
    return value.unpack() if value is not None else fallback


# Classic audio sink, hands-free/headset, LE Audio stream control and hearing aid.
AUDIO_SERVICES = {f"0000{service}-0000-1000-8000-00805f9b34fb"
                  for service in ("110b", "1108", "111e", "1131", "184e", "1854")}


def is_headphone(icon, device_class, appearance, services):
    # Bluetooth Assigned Numbers: Audio/Video major, wearable/headphones/hands-free minors.
    classic_headset = device_class & 0x1f00 == 0x0400 and (device_class >> 2) & 0x3f in (1, 2, 6)
    # GAP Appearance: wearable audio device or hearing aid.
    wearable_audio = appearance >> 6 in (0x25, 0x29)
    return (classic_headset or wearable_audio or icon in ("audio-headset", "audio-headphones")
            or bool(services & (AUDIO_SERVICES | {APPLE_SERVICE})))


def audio_sink_matches(name, address):
    # PipeWire and PulseAudio use different prefixes for the same BlueZ device.
    fields = (name or "").lower().split(".")
    return (len(fields) >= 2 and fields[0] in ("bluez_output", "bluez_sink")
            and fields[1] == address.replace(":", "_").lower())


@dataclass
class Headset:
    path: str
    name: str
    address: str
    connected: bool
    powered: bool
    charge: int | None
    driver: str | None = None
    services: tuple = ()


class Devices:
    def __init__(self, refresh):
        self.refresh = refresh
        self.manager = Gio.DBusObjectManagerClient.new_for_bus_sync(
            Gio.BusType.SYSTEM, Gio.DBusObjectManagerClientFlags.NONE,
            "org.bluez", "/", None, None, None)
        for signal in ("object-added", "object-removed", "interface-added",
                       "interface-removed", "interface-proxy-properties-changed",
                       "notify::name-owner"):
            self.manager.connect(signal, refresh)
        self.power_devices = {}
        self.power = Gio.DBusProxy.new_for_bus_sync(
            Gio.BusType.SYSTEM, Gio.DBusProxyFlags.NONE, None,
            UPOWER, UP_ROOT, UPOWER, None)
        self.power.connect("g-signal", self.power_event)
        self.power.connect("notify::g-name-owner", self.load_power)
        self.load_power()

    def load_power(self, *_):
        self.power_devices.clear()
        self.refresh()
        if self.power.get_name_owner():
            self.power.call("EnumerateDevices", None, Gio.DBusCallFlags.NONE,
                            3000, None, self.power_listed, self.power.get_name_owner())

    def power_listed(self, proxy, result, owner):
        try:
            paths = proxy.call_finish(result).unpack()[0]
            if owner == proxy.get_name_owner():
                for path in paths:
                    self.add_power(path)
        except GLib.Error:
            pass

    def add_power(self, path):
        if path in self.power_devices:
            return
        device = Gio.DBusProxy.new_for_bus_sync(
            Gio.BusType.SYSTEM, Gio.DBusProxyFlags.NONE, None,
            UPOWER, path, UPOWER + ".Device", None)
        self.power_devices[path] = device
        device.connect("g-properties-changed", self.refresh)
        self.refresh()

    def power_event(self, proxy, sender, name, params):
        if name == "DeviceAdded":
            self.add_power(params.unpack()[0])
        elif name == "DeviceRemoved":
            self.power_devices.pop(params.unpack()[0], None)
            self.refresh()

    def charge(self, obj, address):
        charge = prop(obj.get_interface(BATTERY), "Percentage")
        if charge is not None and 0 <= charge <= 100:
            return charge
        for device in self.power_devices.values():
            serial = prop(device, "Serial", "").upper()
            native = prop(device, "NativePath", "")
            if serial != address.upper() and native != obj.get_object_path():
                continue
            charge = prop(device, "Percentage")
            if prop(device, "IsPresent") and charge is not None and 0 <= charge <= 100:
                return round(charge)
        return None

    def list(self):
        result = []
        for obj in self.manager.get_objects():
            device = obj.get_interface(DEVICE)
            if not device or not (prop(device, "Paired") or prop(device, "Connected")):
                continue
            uuids = {u.lower() for u in prop(device, "UUIDs", [])}
            if not is_headphone(prop(device, "Icon"), prop(device, "Class", 0),
                                prop(device, "Appearance", 0), uuids):
                continue
            driver = None
            if soundcore_service(uuids, prop(device, "Alias", "")):
                driver = "soundcore"
            elif GALAXY_SERVICE in uuids:
                driver = "galaxy"
            elif APPLE_SERVICE in uuids:
                driver = "apple"
            elif HEYMELODY_SERVICE in uuids:
                driver = "heymelody"
            address = prop(device, "Address", "")
            connected = prop(device, "Connected", False)
            adapter = self.manager.get_interface(prop(device, "Adapter"), ADAPTER)
            result.append(Headset(obj.get_object_path(), prop(device, "Alias", address),
                                  address, connected, prop(adapter, "Powered", False),
                                  self.charge(obj, address) if connected else None,
                                  driver, tuple(uuids)))
        return sorted(result, key=lambda d: (not d.connected, d.name.casefold(), d.path))
