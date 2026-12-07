"""The engine: reads every keystroke from the Interception driver, applies the active
profile to the chosen keyboard, and forwards or rewrites the stroke.

Safety rules baked in:
  * any error while handling a stroke -> the original stroke is forwarded untouched
  * a key's release always goes to whatever its press did (no stuck keys on profile switch)
  * Ctrl+Alt+F12 toggles BYPASS (everything passes straight through)
  * stopping / bypassing releases every key and stops every macro KeyForge started
  * mice are never filtered, so the mouse always works even if this process hangs
"""
import ctypes
import os
import queue
import subprocess
import threading
import time
import traceback

from . import keys as K
from . import config as C
from . import devices as D
from .interception import KEY_UP, KEY_E0, KEY_E1, MAX_KEYBOARD

PASS, SWALLOW, RECORD = "pass", "swallow", "record"

LOG_PATH = os.path.join(C.APP_DIR, "keyforge.log")


def log(msg):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


class Entry:
    """What a key's press did, so its release can undo exactly that."""
    __slots__ = ("kind", "binding")

    def __init__(self, kind, binding=None):
        self.kind = kind
        self.binding = binding


class MacroRunner(threading.Thread):
    def __init__(self, engine, dev, binding, loop):
        super().__init__(daemon=True)
        self.engine = engine
        self.dev = dev
        self.steps = list(binding.get("steps", []))
        self.loop = loop
        self.loop_delay = max(1, int(binding.get("loop_delay_ms", 30))) / 1000.0
        self.cancel = threading.Event()
        self.pressed = set()

    def run(self):
        try:
            while not self.cancel.is_set():
                for step in self.steps:
                    if self.cancel.is_set():
                        break
                    self._do(step)
                if not self.loop or self.cancel.wait(self.loop_delay):
                    break
        except Exception:
            log("macro error:\n" + traceback.format_exc())
        finally:
            for k in list(self.pressed):
                self.engine.send_key(self.dev, k, False)
            self.pressed.clear()

    def _do(self, step):
        op = step.get("op")
        if op == "delay":
            self.cancel.wait(max(0, int(step.get("ms", 0))) / 1000.0)
        elif op == "down":
            self.engine.send_key(self.dev, step["key"], True)
            self.pressed.add(step["key"])
        elif op == "up":
            self.engine.send_key(self.dev, step["key"], False)
            self.pressed.discard(step["key"])
        elif op == "tap":
            self.engine.send_key(self.dev, step["key"], True)
            self.engine.send_key(self.dev, step["key"], False)
        elif op == "text":
            self.engine.type_text(step.get("text", ""))


class Engine:
    def __init__(self, cfg, backend_factory=None, events=None, watch_foreground=True):
        self.cfg = C.snapshot(cfg)
        self.backend_factory = backend_factory
        self.events = events if events is not None else queue.Queue()
        self.watch_foreground = watch_foreground
        self.backend = None
        self.send_lock = threading.Lock()
        self.state_lock = threading.RLock()
        self.stop_flag = threading.Event()
        self.thread = None
        self.fg_thread = None

        self.running = False
        self.bypass = False
        self.profile_index = 0
        self.foreground = ""
        self.hwids = {}            # device number -> hardware id
        self.match_cache = {}      # device number -> is it a chosen keyboard
        self.held = {}             # physical key name -> Entry
        self.phys = set()          # physical keys currently down (matched keyboard)
        self.out_down = set()      # (dev, key) KeyForge has pressed and not released
        self.layer_holds = 0
        self.runners = {}          # physical key name -> MacroRunner
        self.recording = None      # list of steps while recording
        self.record_delays = True
        self._last_record_t = None
        self.capture_next = False  # next key press is reported and swallowed
        self.locked = False        # keyboard lock (cat guard): every key blocked but the lock key
        self._lock_held = set()
        self._pause_tail = set()   # (dev, is_release) waiting for the 0x45 half of Pause
        self.brightness = None     # keyforge.brightness.Brightness, set by the app

        # hooks so tests can stub side effects
        self.type_text = self._type_text
        self.media = self._media
        self.launch = self._launch
        self.brightness_act = lambda action: self.brightness.act(action) if self.brightness else None

    # ---------------------------------------------------------------- lifecycle
    def start(self):
        self.stop_flag.clear()
        self.thread = threading.Thread(target=self._run, name="KeyForgeEngine", daemon=True)
        self.thread.start()
        if self.watch_foreground:
            self.fg_thread = threading.Thread(target=self._watch_fg, name="KeyForgeFG", daemon=True)
            self.fg_thread.start()

    def stop(self):
        self.stop_flag.set()
        if self.thread:
            self.thread.join(timeout=2)

    def _emit(self, *ev):
        self.events.put(ev)

    def _run(self):
        winmm = None
        try:
            winmm = ctypes.WinDLL("winmm")
            winmm.timeBeginPeriod(1)  # 1 ms timer resolution for macro delays
            k32 = ctypes.windll.kernel32
            k32.SetThreadPriority(k32.GetCurrentThread(), 2)  # THREAD_PRIORITY_HIGHEST
        except Exception:
            pass
        try:
            self.backend = self.backend_factory()
        except Exception as e:
            self.running = False
            self._emit("status", f"Driver not available: {e}", False)
            log(f"backend open failed: {e}")
            return
        b = self.backend
        try:
            self._scan_devices()
            b.capture_keyboards(True)
            self.running = True
            self._emit("status", "Running", True)
            log("engine started")
            last_scan = time.monotonic()
            while not self.stop_flag.is_set():
                dev = b.wait(50)
                if dev <= 0:
                    if time.monotonic() - last_scan > 2.0:   # notice keyboards plugged in / out
                        last_scan = time.monotonic()
                        self._scan_devices(only_if_changed=True)
                    continue
                stroke = b.receive(dev)
                if stroke is None:
                    continue
                code, state, info = stroke
                try:
                    swallow = self.handle(dev, code, state, info)
                except Exception:
                    log("handle error (stroke forwarded):\n" + traceback.format_exc())
                    swallow = False
                if not swallow:
                    with self.send_lock:
                        b.send(dev, code, state, info)
        except Exception:
            log("engine loop crashed:\n" + traceback.format_exc())
            self._emit("status", "Engine crashed - see keyforge.log", False)
        finally:
            try:
                self.release_all()
            finally:
                self.running = False
                try:
                    b.close()
                except Exception:
                    pass
                if winmm:
                    winmm.timeEndPeriod(1)
                log("engine stopped")
                self._emit("status", "Stopped", False)

    def _scan_devices(self, only_if_changed=False):
        now = {}
        for dev in range(1, MAX_KEYBOARD + 1):
            hw = self.backend.hardware_id(dev)
            if hw:
                now[dev] = hw
        if only_if_changed and now == {d: h for d, h in self.hwids.items() if h}:
            return
        self.hwids = now
        self.match_cache = {}
        self.emit_devices()

    def emit_devices(self):
        self._emit("devices", [(d, h, self._matches(h)) for d, h in sorted(self.hwids.items()) if h])

    def _matches(self, hwid):
        """Is this keyboard one KeyForge should change? An empty list = every keyboard."""
        chosen = self.cfg.get("keyboards") or []
        return (not chosen) or (D.key_of(hwid) in chosen)

    def _matched(self, dev):
        m = self.match_cache.get(dev)
        if m is not None:
            return m
        hw = self.hwids.get(dev)
        if hw is None:
            hw = self.backend.hardware_id(dev) if self.backend else ""
            self.hwids[dev] = hw
            self.emit_devices()
        m = self.match_cache[dev] = self._matches(hw)
        return m

    # ---------------------------------------------------------------- config / profile
    def set_config(self, cfg):
        with self.state_lock:
            self.cfg = C.snapshot(cfg)
            self.match_cache = {}
            self._pick_profile(self.foreground, force=True)
        if self.hwids:
            self.emit_devices()

    def _watch_fg(self):
        from . import winapi
        while not self.stop_flag.is_set():
            try:
                exe = winapi.foreground_exe()
                if exe and exe != self.foreground:
                    self.foreground = exe
                    self._emit("foreground", exe)
                    with self.state_lock:
                        self._pick_profile(exe)
            except Exception:
                pass
            self.stop_flag.wait(0.25)

    def _pick_profile(self, exe, force=False):
        idx = None
        pinned = self.cfg.get("pinned_profile")
        if pinned:   # "Set as active": this profile wins no matter which app is focused
            idx = next((i for i, p in enumerate(self.cfg["profiles"]) if p["name"] == pinned), None)
        if idx is None:
            idx = 0
            exe = (exe or "").lower()
            for i, p in enumerate(self.cfg["profiles"][1:], start=1):
                if exe and exe in [a.lower() for a in p.get("apps", [])]:
                    idx = i
                    break
        if idx != self.profile_index or force:
            self.profile_index = idx
            self._emit("profile", idx, self.cfg["profiles"][idx]["name"])

    def set_bypass(self, on):
        with self.state_lock:
            self.bypass = bool(on)
            if self.bypass:
                self.release_all(keep_held_passthrough=True)
        self._emit("bypass", self.bypass)
        log(f"bypass {'ON' if self.bypass else 'off'}")

    # ---------------------------------------------------------------- recording
    def start_recording(self, with_delays=True):
        with self.state_lock:
            self.recording = []
            self.record_delays = with_delays
            self._last_record_t = None

    def stop_recording(self):
        with self.state_lock:
            steps, self.recording = self.recording or [], None
        return compact_steps(steps)

    def _record(self, name, down):
        now = time.perf_counter()
        if self.record_delays and self._last_record_t is not None:
            ms = int(round((now - self._last_record_t) * 1000))
            if ms > 0:
                self.recording.append({"op": "delay", "ms": ms})
                self._emit("record", {"op": "delay", "ms": ms})
        self._last_record_t = now
        step = {"op": "down" if down else "up", "key": name}
        self.recording.append(step)
        self._emit("record", step)

    # ---------------------------------------------------------------- the hot path
    def handle(self, dev, code, state, info=0):
        """Returns True if the stroke was consumed (don't forward it)."""
        down = not (state & KEY_UP)
        lock = self.cfg.get("lock") or {}
        if lock.get("enabled"):               # keyboard lock covers EVERY keyboard, chosen or not
            lock_key = lock.get("key", "ScrollLock")
            if not state & KEY_E1 and K.name_of(code, state & KEY_E0) == lock_key:
                if down and lock_key not in self._lock_held:
                    self._lock_held.add(lock_key)
                    self.set_locked(not self.locked)
                elif not down:
                    self._lock_held.discard(lock_key)
                return False                  # passed on, so Windows flips the Scroll Lock light too
            if self.locked and down:
                return True                   # blocked; releases still pass so nothing sticks
        if state & KEY_E1:                    # Pause/Break's odd E1 sequence: leave alone,
            if code == 0x1D:                  # including the plain 0x45 that follows (not NumLock)
                self._pause_tail.add((dev, bool(state & KEY_UP)))
            return False
        if code == 0x45 and (dev, bool(state & KEY_UP)) in self._pause_tail:
            self._pause_tail.discard((dev, bool(state & KEY_UP)))
            return False
        name = K.name_of(code, state & KEY_E0)
        matched = self._matched(dev)
        if name is not None:
            self._emit("key", name, down, matched, dev)
        if not matched or name is None:
            return False

        with self.state_lock:
            if down:
                self.phys.add(name)
            else:
                self.phys.discard(name)

            if not down:
                entry = self.held.pop(name, None)
                if entry is None:
                    return False
                return self._release(dev, name, entry)

            if name in self.held:             # Windows typematic auto-repeat
                return self._repeat(dev, name, self.held[name])

            # --- fresh press ---
            if self.capture_next and not (self.capture_next == "combo" and name in K.GENERIC_MODS):
                self.capture_next = False
                self.held[name] = Entry(SWALLOW)
                self._emit("capture", name, self._mods_held())
                return True
            if self.cfg.get("panic_hotkey", True) and name == "F12" and \
                    ({"LCtrl", "RCtrl"} & self.phys) and ({"LAlt", "RAlt"} & self.phys):
                self.held[name] = Entry(SWALLOW)
                self.set_bypass(not self.bypass)
                return True
            if self.recording is not None:
                self.held[name] = Entry(RECORD)
                self._record(name, True)
                return True
            if self.bypass:
                self.held[name] = Entry(PASS)
                return False

            binding = self._shortcut(name) or self.resolve(name)
            if not binding:
                self.held[name] = Entry(PASS)
                return False
            entry = Entry(binding.get("type"), binding)
            self.held[name] = entry
            try:
                return self._press(dev, name, entry)
            except Exception:
                log(f"action for {name} failed - key passed through instead:\n" + traceback.format_exc())
                self.held[name] = Entry(PASS)     # press AND release now reach Windows together
                return False

    def _mods_held(self):
        return sorted({K.GENERIC_MODS[k] for k in self.phys if k in K.GENERIC_MODS},
                      key=K.MOD_ORDER.index)

    def _shortcut(self, name):
        """A global shortcut (e.g. Ctrl+Alt+Down) whose key is `name` and whose modifiers are
        exactly the ones held right now. Shortcuts work in every profile."""
        shortcuts = self.cfg.get("shortcuts") or []
        if not shortcuts or name in K.GENERIC_MODS:
            return None
        mods = set(self._mods_held())
        for sc in shortcuts:
            ks = sc.get("keys") or []
            if ks and ks[-1] == name and set(ks[:-1]) == mods:
                return sc.get("binding")
        return None

    def set_locked(self, on):
        with self.state_lock:
            on = bool(on)
            if on == self.locked:
                return
            self.locked = on
            if on:
                self.release_all(keep_held_passthrough=True)
        self._emit("locked", on)
        log(f"keyboard {'LOCKED' if on else 'unlocked'}")

    def tap_key(self, keyname):
        """Press+release a key on the first keyboard (used to put the Scroll Lock light right)."""
        devs = sorted(d for d, h in self.hwids.items() if h)
        if devs:
            self.send_key(devs[0], keyname, True)
            self.send_key(devs[0], keyname, False)

    def resolve(self, name):
        prof = self.cfg["profiles"][self.profile_index]
        layers = prof.get("layers", {})
        if self.layer_holds > 0:
            b = layers.get("shift", {}).get(name)
            if b:
                return b
        return layers.get("base", {}).get(name)

    def _press(self, dev, name, e):
        b = e.binding
        t = e.kind
        if t == "remap":
            for k in b.get("keys", []):
                self.send_key(dev, k, True)
        elif t == "disable":
            pass
        elif t == "layer":
            self.layer_holds += 1
        elif t == "macro":
            mode = b.get("mode", "once")
            r = self.runners.get(name)
            if r and r.is_alive():
                if mode == "toggle":
                    r.cancel.set()
                return True                   # never overlap the same macro
            r = MacroRunner(self, dev, b, loop=(mode in ("while_held", "toggle")))
            self.runners[name] = r
            r.start()
        elif t == "text":
            threading.Thread(target=self.type_text, args=(b.get("text", ""),), daemon=True).start()
        elif t == "launch":
            threading.Thread(target=self.launch, args=(b,), daemon=True).start()
        elif t == "media":
            self.media(b.get("action", "play_pause"))
        elif t == "brightness":
            self.brightness_act(b.get("action", "toggle"))
        else:
            return False                      # unknown type: behave like unbound
        return True

    def _repeat(self, dev, name, e):
        if e.kind == PASS:
            return False
        if e.kind == "remap":
            ks = e.binding.get("keys", [])
            if ks:
                self.send_key(dev, ks[-1], True)
        elif e.kind == "brightness" and e.binding.get("action") in ("up", "down"):
            self.brightness_act(e.binding["action"])      # hold to keep stepping
        return True

    def _release(self, dev, name, e):
        if e.kind == PASS:
            return False
        if e.kind == SWALLOW:
            return True
        if e.kind == RECORD:
            if self.recording is not None:
                self._record(name, False)
            return True
        if e.kind == "remap":
            for k in reversed(e.binding.get("keys", [])):
                self.send_key(dev, k, False)
        elif e.kind == "layer":
            self.layer_holds = max(0, self.layer_holds - 1)
        elif e.kind == "macro":
            if e.binding.get("mode") == "while_held":
                r = self.runners.get(name)
                if r:
                    r.cancel.set()
        elif e.kind not in ("disable", "text", "launch", "media", "brightness"):
            return False
        return True

    # ---------------------------------------------------------------- output
    def send_key(self, dev, keyname, down):
        sc = K.SCANCODES.get(keyname)
        if sc is None or self.backend is None:
            return
        code, e0 = sc
        state = (0 if down else KEY_UP) | (KEY_E0 if e0 else 0)
        with self.send_lock:
            self.backend.send(dev, code, state, 0)
            if down:
                self.out_down.add((dev, keyname))
            else:
                self.out_down.discard((dev, keyname))

    def release_all(self, keep_held_passthrough=False):
        for r in list(self.runners.values()):
            r.cancel.set()
        for r in list(self.runners.values()):
            if r is not threading.current_thread():
                r.join(timeout=0.5)
        self.runners.clear()
        for dev, k in list(self.out_down):
            self.send_key(dev, k, False)
        self.layer_holds = 0
        if keep_held_passthrough:
            # keys still physically held: their release now passes straight through
            for k in list(self.held):
                if self.held[k].kind not in (SWALLOW, RECORD):
                    self.held[k] = Entry(SWALLOW if self.held[k].kind != PASS else PASS)
        else:
            self.held.clear()

    @staticmethod
    def _type_text(text):
        from . import winapi
        winapi.type_text(text)

    @staticmethod
    def _media(action):
        from . import winapi
        winapi.media(action)

    @staticmethod
    def _launch(b):
        target = (b.get("target") or "").strip()
        args = (b.get("args") or "").strip()
        if not target:
            return
        try:
            if args:
                subprocess.Popen(f'"{target}" {args}', shell=False,
                                 cwd=os.path.dirname(target) or None)
            else:
                os.startfile(target)
        except Exception as e:
            log(f"launch failed for {target}: {e}")


def compact_steps(steps):
    """down K immediately followed by up K -> tap K."""
    out = []
    i = 0
    while i < len(steps):
        s = steps[i]
        if s.get("op") == "down" and i + 1 < len(steps) and steps[i + 1] == {"op": "up", "key": s["key"]}:
            out.append({"op": "tap", "key": s["key"]})
            i += 2
            continue
        out.append(s)
        i += 1
    return out
