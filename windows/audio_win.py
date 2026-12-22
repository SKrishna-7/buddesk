"""Windows Core Audio backend: endpoints, volume, mute, and default output switching."""
from dataclasses import dataclass
import sys


# Core Audio ERole values (mmdeviceapi.h)
E_CONSOLE = 0
E_MULTIMEDIA = 1
E_COMMUNICATIONS = 2


@dataclass(frozen=True)
class AudioEndpoint:
    endpoint_id: str
    friendly_name: str
    profile_label: str
    is_handsfree: bool
    instance_id: str = ""


def classify_profile(friendly_name):
    """Return a clean profile label for a Windows Bluetooth audio render endpoint."""
    lower = (friendly_name or "").lower()
    if "hands-free" in lower or "hfp" in lower or "ag audio" in lower or lower.startswith("headset "):
        return "Hands-Free (Headset)", True
    return "Stereo (Headphones)", False


def endpoint_matches_device(endpoint_name, endpoint_instance_id, device_name, address):
    """Match a Core Audio render endpoint to the selected Bluetooth headset."""
    mac = address.replace(":", "").replace("-", "").upper()
    inst = (endpoint_instance_id or "").upper()
    if mac and mac in inst:
        return True
    # Friendly-name fallback when Windows hides the BTHENUM hardware ID from the endpoint.
    name_lower = (device_name or "").strip().lower()
    ep_lower = (endpoint_name or "").lower()
    if not name_lower:
        return False
    # Typical Windows formats:
    #   "Headphones (OnePlus Nord Buds 3)"
    #   "Headset (OnePlus Nord Buds 3 Hands-Free)"
    #   "Headphones (OnePlus Nord Buds 3 Stereo)"
    if f"({name_lower})" in ep_lower:
        return True
    if f"({name_lower} " in ep_lower:
        return True
    if ep_lower == name_lower:
        return True
    return False


class AudioController:
    """Manages Windows Core Audio endpoints via pycaw/comtypes and IPolicyConfig."""

    def __init__(self):
        self._available = False
        self._last_error = ""
        self._enumerator = None
        self._policy_config = None
        self._comtypes = None
        self._pycaw = None
        if sys.platform != "win32":
            return
        try:
            import comtypes
            from comtypes import CLSCTX_ALL, GUID, COMMETHOD, HRESULT, IUnknown
            from ctypes import wintypes, c_void_p, c_int
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

            comtypes.CoInitialize()
            self._comtypes = comtypes
            self._clsctx_all = CLSCTX_ALL
            self._volume_iid = IAudioEndpointVolume
            self._utilities = AudioUtilities

            # Undocumented Windows 10/11 COM interface used to switch default output devices.
            class IPolicyConfig(IUnknown):
                _iid_ = GUID("{F8679F50-850A-41CF-9C72-430F290290C8}")
                _methods_ = [
                    COMMETHOD([], HRESULT, "GetMixFormat", (["in"], wintypes.LPCWSTR, "pszDeviceName"), (["out"], c_void_p, "ppFormat")),
                    COMMETHOD([], HRESULT, "GetDeviceFormat", (["in"], wintypes.LPCWSTR, "pszDeviceName"), (["in"], c_int, "bDefault"), (["out"], c_void_p, "ppFormat")),
                    COMMETHOD([], HRESULT, "ResetDeviceFormat", (["in"], wintypes.LPCWSTR, "pszDeviceName")),
                    COMMETHOD([], HRESULT, "SetDeviceFormat", (["in"], wintypes.LPCWSTR, "pszDeviceName"), (["in"], c_void_p, "pEndpointFormat"), (["in"], c_void_p, "pMixFormat")),
                    COMMETHOD([], HRESULT, "GetProcessingPeriod", (["in"], wintypes.LPCWSTR, "pszDeviceName"), (["in"], c_int, "bDefault"), (["out"], c_void_p, "pmftDefaultPeriod"), (["out"], c_void_p, "pmftMinimumPeriod")),
                    COMMETHOD([], HRESULT, "SetProcessingPeriod", (["in"], wintypes.LPCWSTR, "pszDeviceName"), (["in"], c_void_p, "pmftPeriod")),
                    COMMETHOD([], HRESULT, "GetShareMode", (["in"], wintypes.LPCWSTR, "pszDeviceName"), (["out"], c_void_p, "pMode")),
                    COMMETHOD([], HRESULT, "SetShareMode", (["in"], wintypes.LPCWSTR, "pszDeviceName"), (["in"], c_void_p, "pMode")),
                    COMMETHOD([], HRESULT, "GetPropertyValue", (["in"], wintypes.LPCWSTR, "pszDeviceName"), (["in"], c_void_p, "key"), (["out"], c_void_p, "pv")),
                    COMMETHOD([], HRESULT, "SetPropertyValue", (["in"], wintypes.LPCWSTR, "pszDeviceName"), (["in"], c_void_p, "key"), (["in"], c_void_p, "pv")),
                    COMMETHOD([], HRESULT, "SetDefaultEndpoint", (["in"], wintypes.LPCWSTR, "wszDeviceId"), (["in"], c_int, "eRole")),
                    COMMETHOD([], HRESULT, "SetEndpointVisibility", (["in"], wintypes.LPCWSTR, "wszDeviceId"), (["in"], c_int, "bVisible")),
                ]

            self._policy_clsid = GUID("{870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}")
            self._policy_iface = IPolicyConfig
            self._available = True
        except Exception as error:
            self._last_error = f"Audio controls unavailable ({error})."

    @property
    def available(self):
        return self._available

    @property
    def last_error(self):
        return self._last_error

    def _get_policy_config(self):
        if self._policy_config is None:
            self._policy_config = self._comtypes.CoCreateInstance(
                self._policy_clsid, interface=self._policy_iface
            )
        return self._policy_config

    def _active_devices(self):
        """Return raw active pycaw render devices (data_flow == eRender == 0, state == ACTIVE == 1)."""
        if not self._available:
            return []
        try:
            devices = self._utilities.GetAllDevices()
        except Exception:
            return []
        active = []
        for dev in devices:
            try:
                if dev.state.name == "Active" and dev.FriendlyName:
                    # Exclude capture (microphone) endpoints via endpoint ID prefix "{0.0.0." (render) vs "{0.0.1." (capture).
                    if str(dev.id).startswith("{0.0.0."):
                        active.append(dev)
            except Exception:
                continue
        return active

    def _endpoint_instance_id(self, dev):
        try:
            props = getattr(dev, "properties", None) or {}
            # PKEY_Device_InstanceId / friendly lookup across property values
            for key, value in props.items():
                key_s = str(key).upper()
                if "78C34FC8-104A-4ACA-9EA4-524D52996E57" in key_s and key_s.endswith("256"):
                    return str(value)
                if "2BD67D8B-8BEB-48D5-87E0-6CDA3428040A" in key_s:
                    return str(value)
        except Exception:
            pass
        return ""

    def default_endpoint_id(self):
        if not self._available:
            return None
        try:
            speakers = self._utilities.GetSpeakers()
            return (getattr(speakers, "id", None) or speakers.GetId()) if speakers else None
        except Exception:
            return None

    def render_endpoints(self):
        return [(dev.FriendlyName, self._endpoint_instance_id(dev)) for dev in self._active_devices()]

    def endpoints_for_device(self, device_name, address):
        """Return matching AudioEndpoint items, sorted with Stereo before Hands-Free."""
        matches = []
        for dev in self._active_devices():
            inst_id = self._endpoint_instance_id(dev)
            if endpoint_matches_device(dev.FriendlyName, inst_id, device_name, address):
                label, is_hf = classify_profile(dev.FriendlyName)
                matches.append(
                    AudioEndpoint(
                        endpoint_id=str(dev.id),
                        friendly_name=str(dev.FriendlyName),
                        profile_label=label,
                        is_handsfree=is_hf,
                        instance_id=inst_id,
                    )
                )
        matches.sort(key=lambda e: (e.is_handsfree, e.friendly_name.casefold()))
        # Deduplicate labels if two endpoints share the exact same category name.
        labels = [m.profile_label for m in matches]
        if len(set(labels)) < len(labels):
            matches = [
                AudioEndpoint(m.endpoint_id, m.friendly_name, m.friendly_name, m.is_handsfree, m.instance_id)
                for m in matches
            ]
        return matches

    def _endpoint_volume(self, endpoint_id):
        if not self._available or not endpoint_id:
            return None
        try:
            enumerator = self._utilities.GetDeviceEnumerator()
            mm_device = enumerator.GetDevice(endpoint_id)
            interface = mm_device.Activate(self._volume_iid._iid_, self._clsctx_all, None)
            return interface.QueryInterface(self._volume_iid)
        except Exception:
            return None

    def get_volume_and_mute(self, endpoint_id):
        vol = self._endpoint_volume(endpoint_id)
        if not vol:
            return None, False
        try:
            level = round(float(vol.GetMasterVolumeLevelScalar()) * 100)
            muted = bool(vol.GetMute())
            return max(0, min(100, level)), muted
        except Exception:
            return None, False

    def set_volume(self, endpoint_id, percent):
        vol = self._endpoint_volume(endpoint_id)
        if not vol:
            return False
        try:
            scalar = max(0.0, min(1.0, float(percent) / 100.0))
            vol.SetMasterVolumeLevelScalar(scalar, None)
            return True
        except Exception:
            return False

    def set_mute(self, endpoint_id, muted):
        vol = self._endpoint_volume(endpoint_id)
        if not vol:
            return False
        try:
            vol.SetMute(1 if muted else 0, None)
            return True
        except Exception:
            return False

    def set_default(self, endpoint_id, include_communications=False):
        if not self._available or not endpoint_id:
            return False
        try:
            policy = self._get_policy_config()
            policy.SetDefaultEndpoint(endpoint_id, E_CONSOLE)
            policy.SetDefaultEndpoint(endpoint_id, E_MULTIMEDIA)
            if include_communications:
                policy.SetDefaultEndpoint(endpoint_id, E_COMMUNICATIONS)
            return True
        except Exception:
            return False
