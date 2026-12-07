"""Screen brightness through the monitors' own backlight (DDC/CI) - ported from Parker's
Screen Tint.ahk, so it dims everything (Chrome and games included) and never shows up in
screenshots or recordings.

Brightness is a PERCENTAGE OF EACH SCREEN'S NORMAL: screens with normals 100 / 28 / 10 at 60%
go to 60 / 17 / 6, keeping their relative calibration. Below 10% is MINIMUM: every screen at 1.

State lives in KeyForge\\brightness.json. (Pass old_ini to import an old Screen Tint.ini once.)
Needs monitors that support DDC/CI - most desktop monitors do; laptop built-in screens don't.
DDC writes are slow (tens of ms per screen), so they run on a worker thread, debounced.
"""
import ctypes
import json
import os
import tempfile
import threading
import time
from ctypes import wintypes

from . import config as C

STATE_PATH = os.path.join(C.APP_DIR, "brightness.json")
OLD_INI = os.path.join(os.path.dirname(os.path.dirname(C.APP_DIR)), "Screen Tint.ini")

user32 = ctypes.WinDLL("user32")
dxva2 = ctypes.WinDLL("dxva2")


class PHYSICAL_MONITOR(ctypes.Structure):
    _fields_ = [("hPhysicalMonitor", wintypes.HANDLE), ("szPhysicalMonitorDescription", wintypes.WCHAR * 128)]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]


MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                     ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, MONITORENUMPROC, wintypes.LPARAM]
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR.argtypes = [wintypes.HMONITOR, ctypes.POINTER(wintypes.DWORD)]
dxva2.GetPhysicalMonitorsFromHMONITOR.argtypes = [wintypes.HMONITOR, wintypes.DWORD, ctypes.POINTER(PHYSICAL_MONITOR)]
dxva2.GetMonitorBrightness.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.DWORD)] * 3
dxva2.SetMonitorBrightness.argtypes = [wintypes.HANDLE, wintypes.DWORD]
dxva2.DestroyPhysicalMonitors.argtypes = [wintypes.DWORD, ctypes.POINTER(PHYSICAL_MONITOR)]


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def open_monitors():
    """[(label, handle, array_to_destroy)] in Windows' enumeration order (the same order Screen Tint used)."""
    hmons = []

    def cb(hmon, hdc, rect, data):
        hmons.append(hmon)
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
    out = []
    for hmon in hmons:
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        label = "Screen"
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            label = mi.szDevice.replace("\\\\.\\", "")
        n = wintypes.DWORD()
        if not dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hmon, ctypes.byref(n)) or not n.value:
            continue
        arr = (PHYSICAL_MONITOR * n.value)()
        if not dxva2.GetPhysicalMonitorsFromHMONITOR(hmon, n.value, arr):
            continue
        for i in range(n.value):
            out.append((label if n.value == 1 else f"{label}-{i + 1}", arr[i].hPhysicalMonitor, arr, n.value))
    return out


def close_monitors(mons):
    seen = set()
    for _label, _h, arr, n in mons:
        if id(arr) not in seen:
            seen.add(id(arr))
            dxva2.DestroyPhysicalMonitors(n, arr)


def read_brightness(handle):
    lo, cur, hi = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
    if dxva2.GetMonitorBrightness(handle, ctypes.byref(lo), ctypes.byref(cur), ctypes.byref(hi)):
        return lo.value, cur.value, hi.value
    return None


class Brightness:
    def __init__(self, events=None, state_path=STATE_PATH, old_ini=None):
        self.events = events
        self.path = state_path
        self.lock = threading.RLock()
        self.state = self._load(old_ini)
        self.ranges = {}            # label -> (lo, hi), read once per screen
        self._wake = threading.Event()
        self._stop = False
        self._due = 0.0
        self._dirty = False         # state changed; the worker writes brightness.json
        self._save_lock = threading.Lock()
        self.thread = threading.Thread(target=self._worker, name="KeyForgeBrightness", daemon=True)

    # ------------------------------------------------------------ state
    def _load(self, old_ini):
        st = {"scale": 100, "last_dim": 60, "min_mode": False, "last_was_min": False,
              "baseline": {}, "baseline_order": []}
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8") as f:
                    saved = json.load(f)
                if isinstance(saved, dict):          # ignore a hand-mangled file instead of crashing
                    st["scale"] = clamp(int(saved.get("scale", 100)), 10, 100)
                    st["last_dim"] = clamp(int(saved.get("last_dim", 60)), 10, 100)
                    st["min_mode"] = bool(saved.get("min_mode", False))
                    st["last_was_min"] = bool(saved.get("last_was_min", False))
                    base = saved.get("baseline")
                    if isinstance(base, dict):
                        st["baseline"] = {str(k): int(v) for k, v in base.items() if isinstance(v, (int, float))}
                    order = saved.get("baseline_order")
                    if isinstance(order, list):
                        st["baseline_order"] = [int(x) for x in order if isinstance(x, (int, float))]
                    return st
            except (OSError, ValueError, TypeError):
                pass
        if old_ini and os.path.exists(old_ini):          # carry over Screen Tint's settings once
            try:
                with open(old_ini, encoding="utf-16") as f:
                    kv = dict(line.strip().split("=", 1) for line in f if "=" in line)
                st["scale"] = clamp(int(kv.get("Scale", 100)), 10, 100)
                st["last_dim"] = clamp(int(kv.get("LastDim", 60)), 10, 100)
                st["min_mode"] = kv.get("MinMode", "0") == "1"
                st["baseline_order"] = [int(x) for x in kv.get("Baseline", "").split(",") if x.strip()]
                st["imported_from"] = old_ini
            except (OSError, ValueError, UnicodeError):
                pass
        return st

    def _save(self):
        with self.lock:
            data = json.dumps(self.state, indent=2)
        with self._save_lock:
            fd, tmp = tempfile.mkstemp(prefix=".brightness.", suffix=".tmp", dir=os.path.dirname(self.path))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(data)
                os.replace(tmp, self.path)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)

    def _save_quietly(self):
        try:
            self._save()
        except OSError:
            pass                    # the level still applies; it just won't be remembered

    def describe(self):
        with self.lock:
            if self.state["min_mode"]:
                return "Minimum (every screen at 1)"
            return f"{self.state['scale']}% of normal"

    def _osd(self, text):
        if self.events is not None:
            self.events.put(("osd", text))
            self.events.put(("brightness", self.describe()))

    # ------------------------------------------------------------ actions (any thread)
    def act(self, action):
        {"down": lambda: self.nudge(-10), "up": lambda: self.nudge(10), "toggle": self.toggle_dim,
         "normal": lambda: self.set_scale(100), "minimum": self.set_minimum}.get(action, lambda: None)()

    def nudge(self, delta):
        with self.lock:
            st = self.state
            if st["min_mode"]:
                if delta < 0:
                    self._osd("Minimum - every screen at 1")
                    return
                self.set_scale(10)
                return
            if delta < 0 and st["scale"] <= 10:
                self.set_minimum()
                return
            self.set_scale(st["scale"] + delta)

    def set_scale(self, v):
        with self.lock:
            st = self.state
            st["min_mode"] = False
            st["scale"] = clamp(int(v), 10, 100)
            if st["scale"] < 100:
                st["last_dim"] = st["scale"]
        self._changed(f"Brightness {self.state['scale']}%")

    def set_minimum(self):
        with self.lock:
            self.state["min_mode"] = True
        self._changed("Minimum - every screen at 1")

    def toggle_dim(self):
        with self.lock:
            st = self.state
            if st["min_mode"] or st["scale"] < 100:
                st["last_was_min"] = st["min_mode"]
                go = ("scale", 100)
            elif st["last_was_min"]:
                go = ("min", None)
            else:
                go = ("scale", st["last_dim"])
        if go[0] == "min":
            self.set_minimum()
        else:
            self.set_scale(go[1])

    def recapture(self):
        """Today's monitor levels become 'normal' (100%)."""
        mons = open_monitors()
        try:
            with self.lock:
                for label, h, _a, _n in mons:
                    r = read_brightness(h)
                    if r:
                        self.ranges[label] = (r[0], r[2])
                        self.state["baseline"][label] = r[1]
                self.state["scale"], self.state["min_mode"] = 100, False
        finally:
            close_monitors(mons)
        self._save()
        self._osd("Baseline re-captured")

    def screens(self):
        """[(label, normal, current_target)] for the window."""
        with self.lock:
            out = []
            for label, normal in self.state["baseline"].items():
                lo, hi = self.ranges.get(label, (0, 100))
                out.append((label, normal, self._target(normal, lo, hi)))
            return out

    def _changed(self, text):
        # called on the keyboard engine's thread: only update state + wake the worker. Disk writes and
        # the slow DDC calls happen on the worker, so a brightness key never holds up typing.
        self._dirty = True
        self._osd(text)
        self._due = time.monotonic() + 0.12     # debounce: a held key collapses into one write
        self._wake.set()

    def _target(self, normal, lo, hi):
        if self.state["min_mode"]:
            return clamp(1, lo, hi)
        return clamp(round(normal * self.state["scale"] / 100), lo, hi)

    # ------------------------------------------------------------ worker
    def start(self):
        self.thread.start()

    def stop(self):
        self._stop = True
        self._wake.set()

    def _worker(self):
        # at logon the panels may not answer for a while: retry ~40 s
        for _ in range(10):
            if self._stop:
                return
            if self.apply():
                break
            time.sleep(4)
        while not self._stop:
            self._wake.wait()
            self._wake.clear()
            while not self._stop and time.monotonic() < self._due:
                time.sleep(max(0.0, self._due - time.monotonic()))
            if not self._stop:
                if self._dirty:
                    self._dirty = False
                    self._save_quietly()
                self.apply()

    def apply(self):
        """Push the current level to every screen. Returns True only if at least one screen took it.
        DDC/CI calls are slow, so they run WITHOUT holding the lock."""
        mons = open_monitors()
        try:
            if not mons:
                return False
            # 1. read screens we haven't met yet (slow; no lock)
            fresh = {}
            for label, h, _a, _n in mons:
                with self.lock:
                    known = label in self.ranges and label in self.state["baseline"]
                if not known:
                    r = read_brightness(h)
                    if r:
                        fresh[label] = r
            # 2. update state and work out each target (fast; locked)
            changed = False
            targets = []
            with self.lock:
                st = self.state
                order = st.get("baseline_order") or []
                for i, (label, h, _a, _n) in enumerate(mons):
                    if label in fresh:
                        lo, cur, hi = fresh[label]
                        self.ranges[label] = (lo, hi)
                        if label not in st["baseline"]:
                            if i < len(order):          # an imported Screen Tint normal, same order
                                st["baseline"][label] = clamp(order[i], lo, hi)
                            else:                       # first sight: un-scale what's there now
                                st["baseline"][label] = clamp(round(cur * 100 / max(1, st["scale"])), lo, hi)
                            changed = True
                    if label in self.ranges and label in st["baseline"]:
                        lo, hi = self.ranges[label]
                        targets.append((h, self._target(st["baseline"][label], lo, hi)))
                if changed:
                    st["baseline_order"] = []
            # 3. write them (slow; no lock)
            answered = sum(1 for h, want in targets if dxva2.SetMonitorBrightness(h, want))
            if changed:
                self._save_quietly()
            return answered > 0
        finally:
            close_monitors(mons)
