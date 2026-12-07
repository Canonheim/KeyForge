"""ctypes binding for the Interception kernel filter driver (oblitum/Interception, v1.0.1).

The driver sits under Windows' keyboard class driver. A process that opens a context and
sets a filter receives every matching keystroke *before* Windows sees it, and must send
each one back on (or swallow it). Keystrokes we send look like real hardware input.
"""
import ctypes
import os
from ctypes import c_int, c_uint, c_ushort, c_ulong, c_void_p, POINTER, Structure

KEY_DOWN = 0x00
KEY_UP = 0x01
KEY_E0 = 0x02
KEY_E1 = 0x04

FILTER_KEY_NONE = 0x0000
FILTER_KEY_ALL = 0xFFFF

MAX_KEYBOARD = 10
MAX_DEVICE = 20


class KeyStroke(Structure):
    _fields_ = [("code", c_ushort), ("state", c_ushort), ("information", c_uint)]


class InterceptionError(Exception):
    pass


def _dll_path():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "driver", "interception.dll")


def driver_installed():
    """True once the driver is installed *and* loaded (i.e. after the reboot)."""
    return os.path.exists(r"C:\Windows\System32\drivers\keyboard.sys") and _service_running()


def _service_running():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\Class\{4d36e96b-e325-11ce-bfc1-08002be10318}") as k:
            filters, _ = winreg.QueryValueEx(k, "UpperFilters")
        return any(f.lower() == "keyboard" for f in filters)
    except OSError:
        return False


class Interception:
    """One context. Thread use: one thread waits/receives; any thread may send (locked by caller)."""

    def __init__(self):
        path = _dll_path()
        if not os.path.exists(path):
            raise InterceptionError(f"interception.dll not found at {path}")
        self.dll = dll = ctypes.CDLL(path)
        dll.interception_create_context.restype = c_void_p
        dll.interception_create_context.argtypes = []
        dll.interception_destroy_context.restype = None
        dll.interception_destroy_context.argtypes = [c_void_p]
        dll.interception_set_filter.restype = None
        dll.interception_set_filter.argtypes = [c_void_p, c_void_p, c_ushort]
        dll.interception_wait_with_timeout.restype = c_int
        dll.interception_wait_with_timeout.argtypes = [c_void_p, c_ulong]
        dll.interception_receive.restype = c_int
        dll.interception_receive.argtypes = [c_void_p, c_int, POINTER(KeyStroke), c_uint]
        dll.interception_send.restype = c_int
        dll.interception_send.argtypes = [c_void_p, c_int, POINTER(KeyStroke), c_uint]
        dll.interception_get_hardware_id.restype = c_uint
        dll.interception_get_hardware_id.argtypes = [c_void_p, c_int, c_void_p, c_uint]

        self.ctx = dll.interception_create_context()
        if not self.ctx:
            raise InterceptionError("Could not open the Interception driver (installed? rebooted?)")
        # Use the dll's own predicate so no Python callback runs inside the filter call.
        self._is_keyboard = ctypes.cast(dll.interception_is_keyboard, c_void_p)

    def capture_keyboards(self, on=True):
        self.dll.interception_set_filter(self.ctx, self._is_keyboard,
                                         FILTER_KEY_ALL if on else FILTER_KEY_NONE)

    def wait(self, timeout_ms):
        """Device number with input waiting, or 0 on timeout."""
        return self.dll.interception_wait_with_timeout(self.ctx, timeout_ms)

    def receive(self, device):
        s = KeyStroke()
        n = self.dll.interception_receive(self.ctx, device, ctypes.byref(s), 1)
        if n <= 0:
            return None
        return s.code, s.state, s.information

    def send(self, device, code, state, information=0):
        s = KeyStroke(code, state, information)
        self.dll.interception_send(self.ctx, device, ctypes.byref(s), 1)

    def hardware_id(self, device):
        buf = ctypes.create_unicode_buffer(512)
        n = self.dll.interception_get_hardware_id(self.ctx, device, buf, ctypes.sizeof(buf))
        if n == 0:
            return ""
        return buf.value  # first string of the multi-sz is the main id

    def close(self):
        if self.ctx:
            try:
                self.capture_keyboards(False)
            finally:
                self.dll.interception_destroy_context(self.ctx)
                self.ctx = None
