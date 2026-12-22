"""Use Ubuntu's installed AppIndicator library with a PyGObject GTK menu."""
import ctypes
from ctypes.util import find_library


class Indicator:
    def __init__(self, menu):
        self.lib = ctypes.CDLL(find_library("ayatana-appindicator3") or
                               "libayatana-appindicator3.so.1")
        pointer, string = ctypes.c_void_p, ctypes.c_char_p
        for name, args, result in (
            ("new", [string, string, ctypes.c_int], pointer),
            ("set_status", [pointer, ctypes.c_int], None),
            ("set_menu", [pointer, pointer], None),
            ("set_label", [pointer, string, string], None),
        ):
            fn = getattr(self.lib, "app_indicator_" + name)
            fn.argtypes, fn.restype = args, result
        capsule = ctypes.pythonapi.PyCapsule_GetPointer
        capsule.argtypes, capsule.restype = [ctypes.py_object, string], pointer
        self.handle = self.lib.app_indicator_new(
            b"bud-desk", b"audio-headphones-symbolic", 0)
        self.menu = menu
        self.lib.app_indicator_set_menu(self.handle, capsule(menu.__gpointer__, None))
        self.lib.app_indicator_set_status(self.handle, 1)

    def update(self, value):
        self.lib.app_indicator_set_label(self.handle, value.encode(), b"100%")
