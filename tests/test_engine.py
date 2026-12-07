"""Engine logic tests with a fake driver. Run:  python -m unittest discover -s tests"""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from keyforge import config as C, keys as K  # noqa: E402
from keyforge import engine as engine_mod  # noqa: E402
from keyforge.engine import Engine  # noqa: E402
import tempfile  # noqa: E402
engine_mod.LOG_PATH = os.path.join(tempfile.gettempdir(), 'keyforge_test.log')

MK = 1      # MasterKeys device number
OTHER = 2   # some other keyboard


class FakeBackend:
    def __init__(self):
        self.sent = []

    def send(self, dev, code, state, info=0):
        self.sent.append((dev, K.name_of(code, state & 2), "up" if state & 1 else "down"))

    def hardware_id(self, dev):
        return {MK: "HID\\VID_2516&PID_003B&REV_0101&MI_00", OTHER: "HID\\VID_046D&PID_C539&MI_00"}.get(dev, "")


def make(bindings=None, shift=None, extra_profiles=()):
    cfg = C.default_config()
    cfg["keyboards"] = ["VID_2516&PID_003B"]
    cfg["profiles"][0]["layers"]["base"] = bindings or {}
    cfg["profiles"][0]["layers"]["shift"] = shift or {}
    cfg["profiles"] += list(extra_profiles)
    e = Engine(cfg, watch_foreground=False)
    e.backend = FakeBackend()
    e.hwids = {MK: e.backend.hardware_id(MK), OTHER: e.backend.hardware_id(OTHER)}
    e.typed, e.medias, e.launched = [], [], []
    e.type_text = e.typed.append
    e.media = e.medias.append
    e.launch = e.launched.append
    return e


def press(e, name, dev=MK):
    code, e0 = K.SCANCODES[name]
    return e.handle(dev, code, 2 if e0 else 0)


def release(e, name, dev=MK):
    code, e0 = K.SCANCODES[name]
    return e.handle(dev, code, (2 if e0 else 0) | 1)


class EngineTests(unittest.TestCase):
    def test_unbound_passes(self):
        e = make()
        self.assertFalse(press(e, "A"))
        self.assertFalse(release(e, "A"))
        self.assertEqual(e.backend.sent, [])

    def test_remap_and_extended(self):
        e = make({"CapsLock": {"type": "remap", "keys": ["RCtrl"]}})
        self.assertTrue(press(e, "CapsLock"))
        self.assertTrue(press(e, "CapsLock"))   # auto-repeat re-sends target down
        self.assertTrue(release(e, "CapsLock"))
        self.assertEqual(e.backend.sent, [(MK, "RCtrl", "down"), (MK, "RCtrl", "down"), (MK, "RCtrl", "up")])
        self.assertEqual(e.out_down, set())

    def test_combo_releases_in_reverse(self):
        e = make({"F1": {"type": "remap", "keys": ["LCtrl", "LShift", "Escape".replace("Escape", "Esc")]}})
        press(e, "F1")
        release(e, "F1")
        self.assertEqual([s[1:] for s in e.backend.sent],
                         [("LCtrl", "down"), ("LShift", "down"), ("Esc", "down"),
                          ("Esc", "up"), ("LShift", "up"), ("LCtrl", "up")])

    def test_other_keyboard_untouched(self):
        e = make({"A": {"type": "disable"}})
        self.assertFalse(press(e, "A", dev=OTHER))
        self.assertTrue(press(e, "A", dev=MK))

    def test_disable(self):
        e = make({"LWin": {"type": "disable"}})
        self.assertTrue(press(e, "LWin"))
        self.assertTrue(release(e, "LWin"))
        self.assertEqual(e.backend.sent, [])

    def test_layer_shift(self):
        e = make({"CapsLock": {"type": "layer"}},
                 shift={"W": {"type": "remap", "keys": ["Up"]}})
        self.assertFalse(press(e, "W")); release(e, "W")
        press(e, "CapsLock")
        self.assertTrue(press(e, "W"))
        release(e, "CapsLock")      # let go of the layer key first...
        self.assertTrue(release(e, "W"))   # ...W's release still undoes its Up
        self.assertEqual(e.backend.sent, [(MK, "Up", "down"), (MK, "Up", "up")])
        self.assertEqual(e.layer_holds, 0)

    def test_release_follows_press_after_profile_switch(self):
        game = C.new_profile("Game", ["game.exe"])
        game["layers"]["base"]["G"] = {"type": "disable"}
        e = make({"G": {"type": "remap", "keys": ["H"]}}, extra_profiles=[game])
        press(e, "G")
        e._pick_profile("game.exe")
        self.assertEqual(e.profile_index, 1)
        release(e, "G")
        self.assertEqual(e.backend.sent, [(MK, "H", "down"), (MK, "H", "up")])

    def test_pinned_profile_beats_app_switching(self):
        game = C.new_profile("Game", ["game.exe"])
        e = make(extra_profiles=[game, C.new_profile("Manual")])
        e.cfg["pinned_profile"] = "Manual"
        e._pick_profile("game.exe", force=True)
        self.assertEqual(e.profile_index, 2)
        e.cfg["pinned_profile"] = None
        e._pick_profile("game.exe", force=True)
        self.assertEqual(e.profile_index, 1)
        e.cfg["pinned_profile"] = "Deleted profile"   # stale pin falls back to automatic
        e._pick_profile("notepad.exe", force=True)
        self.assertEqual(e.profile_index, 0)

    def test_panic_bypass(self):
        e = make({"A": {"type": "disable"}})
        press(e, "LCtrl"); press(e, "LAlt")
        self.assertTrue(press(e, "F12"))
        self.assertTrue(e.bypass)
        self.assertTrue(release(e, "F12"))
        release(e, "LCtrl"); release(e, "LAlt")
        self.assertFalse(press(e, "A"))   # bypass: disabled key passes now
        release(e, "A")

    def test_text_media_launch_fire_once(self):
        e = make({"F2": {"type": "text", "text": "gg"},
                  "F3": {"type": "media", "action": "mute"},
                  "F4": {"type": "launch", "target": "notepad.exe"}})
        for k in ("F2", "F3", "F4"):
            press(e, k); press(e, k); release(e, k)
        time.sleep(0.1)
        self.assertEqual(e.typed, ["gg"])
        self.assertEqual(e.medias, ["mute"])
        self.assertEqual(len(e.launched), 1)

    def test_macro_once(self):
        e = make({"F5": {"type": "macro", "mode": "once",
                         "steps": [{"op": "tap", "key": "A"}, {"op": "delay", "ms": 5},
                                   {"op": "down", "key": "B"}, {"op": "up", "key": "B"}]}})
        press(e, "F5"); release(e, "F5")
        e.runners["F5"].join(1)
        self.assertEqual([s[1:] for s in e.backend.sent],
                         [("A", "down"), ("A", "up"), ("B", "down"), ("B", "up")])

    def test_macro_while_held_stops_and_releases(self):
        e = make({"F6": {"type": "macro", "mode": "while_held", "loop_delay_ms": 5,
                         "steps": [{"op": "down", "key": "LShift"}, {"op": "delay", "ms": 500}]}})
        press(e, "F6")
        time.sleep(0.05)
        release(e, "F6")
        e.runners["F6"].join(1)
        self.assertFalse(e.runners["F6"].is_alive())
        self.assertEqual(e.backend.sent[-1][1:], ("LShift", "up"))   # cancelled mid-hold: key released
        self.assertEqual(e.out_down, set())

    def test_macro_toggle(self):
        e = make({"F7": {"type": "macro", "mode": "toggle", "loop_delay_ms": 2,
                         "steps": [{"op": "tap", "key": "X"}]}})
        press(e, "F7"); release(e, "F7")
        time.sleep(0.05)
        self.assertTrue(e.runners["F7"].is_alive())
        press(e, "F7"); release(e, "F7")
        e.runners["F7"].join(1)
        self.assertFalse(e.runners["F7"].is_alive())
        self.assertGreater(len(e.backend.sent), 4)

    def test_recording(self):
        e = make()
        e.start_recording(with_delays=False)
        self.assertTrue(press(e, "Q")); self.assertTrue(release(e, "Q"))
        press(e, "LShift"); press(e, "W"); release(e, "W"); release(e, "LShift")
        steps = e.stop_recording()
        self.assertEqual(steps, [{"op": "tap", "key": "Q"}, {"op": "down", "key": "LShift"},
                                 {"op": "tap", "key": "W"}, {"op": "up", "key": "LShift"}])

    def test_key_held_before_recording_still_releases(self):
        e = make()
        self.assertFalse(press(e, "A"))          # passed through to Windows
        e.start_recording()
        self.assertFalse(release(e, "A"))        # so its release must pass too
        self.assertEqual(e.stop_recording(), [])

    def test_capture_next(self):
        e = make({"K": {"type": "disable"}})
        e.capture_next = True
        self.assertTrue(press(e, "K"))
        self.assertTrue(release(e, "K"))
        ev = []
        while not e.events.empty():
            ev.append(e.events.get())
        self.assertIn(("capture", "K", []), ev)

    def test_error_in_binding_forwards(self):
        e = make({"A": {"type": "remap", "keys": ["NotAKey"]}})
        self.assertTrue(press(e, "A"))   # unknown target key is skipped safely
        self.assertTrue(release(e, "A"))

    def test_pause_e1_passes(self):
        e = make()
        self.assertFalse(e.handle(MK, 0x1D, 4))

    def test_all_keyboards_when_none_chosen(self):
        e = make({"A": {"type": "disable"}})
        e.cfg["keyboards"] = []
        e.match_cache = {}
        self.assertTrue(press(e, "A", dev=OTHER))
        release(e, "A", dev=OTHER)

    def test_choose_other_keyboard_only(self):
        e = make({"A": {"type": "disable"}})
        e.set_config(dict(e.cfg, keyboards=["VID_046D&PID_C539"]))
        self.assertFalse(press(e, "A", dev=MK))
        self.assertTrue(press(e, "A", dev=OTHER))

    def test_old_config_migrates(self):
        cfg = C.normalise({"device_match": "VID_2516&PID_003B", "profiles": []})
        self.assertEqual(cfg["keyboards"], ["VID_2516&PID_003B"])
        self.assertNotIn("device_match", cfg)
        self.assertEqual(C.normalise({"device_match": "", "profiles": []})["keyboards"], [])

    def test_bluetooth_and_interfaces_group(self):
        from keyforge import devices as D
        self.assertEqual(D.key_of(r"HID\VID_2516&PID_003B&REV_1202&MI_02&Col03"), "VID_2516&PID_003B")
        self.assertEqual(D.key_of(r"HID\{00001124-0000-1000-8000-00805f9b34fb}_VID&0002046d_PID&b35b&Col01"),
                         "VID_046D&PID_B35B")

    # ---- keyboard lock
    def test_lock_blocks_every_keyboard_but_lock_key_passes(self):
        e = make({"A": {"type": "remap", "keys": ["B"]}})
        self.assertFalse(press(e, "ScrollLock")); self.assertFalse(release(e, "ScrollLock"))
        self.assertTrue(e.locked)
        self.assertTrue(press(e, "A"))                    # chosen keyboard: blocked
        self.assertTrue(press(e, "Q", dev=OTHER))          # other keyboard: blocked too
        self.assertFalse(release(e, "Q", dev=OTHER))       # releases pass (nothing sticks)
        self.assertEqual(e.backend.sent, [])               # the A remap never fired
        self.assertFalse(press(e, "ScrollLock", dev=OTHER)); release(e, "ScrollLock", dev=OTHER)
        self.assertFalse(e.locked)
        self.assertTrue(press(e, "A"))
        self.assertEqual(e.backend.sent, [(MK, "B", "down")])

    def test_lock_key_autorepeat_doesnt_flicker(self):
        e = make()
        press(e, "ScrollLock"); press(e, "ScrollLock"); press(e, "ScrollLock")
        self.assertTrue(e.locked)
        release(e, "ScrollLock")
        self.assertTrue(e.locked)

    def test_locking_releases_held_remap_and_stops_macros(self):
        e = make({"F1": {"type": "remap", "keys": ["LShift"]},
                  "F7": {"type": "macro", "mode": "toggle", "loop_delay_ms": 2, "steps": [{"op": "tap", "key": "X"}]}})
        press(e, "F1"); press(e, "F7"); release(e, "F7")
        e.set_locked(True)
        self.assertNotIn((MK, "LShift"), e.out_down)
        self.assertEqual(e.runners, {})
        self.assertTrue(release(e, "F1"))                   # its release is swallowed, already let go
        self.assertEqual(e.backend.sent.count((MK, "LShift", "up")), 1)

    def test_lock_off_means_scrolllock_is_normal(self):
        e = make()
        e.cfg["lock"] = {"enabled": False}
        press(e, "ScrollLock"); release(e, "ScrollLock")
        self.assertFalse(e.locked)

    # ---- shortcuts
    def test_shortcut_needs_exact_modifiers(self):
        e = make()
        hits = []
        e.brightness_act = hits.append
        press(e, "LCtrl"); press(e, "RAlt")
        self.assertTrue(press(e, "Down")); press(e, "Down")      # held: steps again
        release(e, "Down"); release(e, "LCtrl"); release(e, "RAlt")
        self.assertEqual(hits, ["down", "down"])
        self.assertFalse(press(e, "Down")); release(e, "Down")   # no modifiers: plain Down
        press(e, "LCtrl"); press(e, "LShift"); press(e, "LAlt")
        self.assertFalse(press(e, "Down"))                        # extra Shift: not the shortcut
        self.assertEqual(hits, ["down", "down"])

    def test_capture_reports_modifiers(self):
        e = make()
        press(e, "LCtrl"); press(e, "LAlt")
        e.capture_next = True
        press(e, "Up")
        ev = []
        while not e.events.empty():
            ev.append(e.events.get())
        self.assertIn(("capture", "Up", ["Ctrl", "Alt"]), ev)

    def test_parse_shortcut(self):
        self.assertEqual(K.parse_shortcut("alt + ctrl + down"), ["Ctrl", "Alt", "Down"])
        self.assertEqual(K.parse_shortcut("RCtrl+0"), ["Ctrl", "0"])
        for bad in ("Ctrl+Alt", "Ctrl+A+B", "Ctrl+Nope"):
            with self.assertRaises(ValueError):
                K.parse_shortcut(bad)

    def test_default_config_has_brightness_shortcuts_and_lock(self):
        cfg = C.normalise({"device_match": "VID_2516&PID_003B", "profiles": []})
        self.assertTrue(cfg["lock"]["enabled"])
        self.assertEqual([s["keys"][-1] for s in cfg["shortcuts"]], ["Down", "Up", "0"])

    def test_every_module_imports(self):
        import importlib
        for m in ("keyforge.gui", "keyforge.tray", "keyforge.brightness", "keyforge.devices",
                  "keyforge.winapi", "keyforge.interception"):
            importlib.import_module(m)

    # ---- bug-sweep regressions
    def test_combo_capture_waits_for_main_key(self):
        e = make()
        e.capture_next = "combo"              # armed BEFORE the modifiers go down, like the real dialog
        self.assertFalse(press(e, "LCtrl"))   # modifiers pass through, capture stays armed
        self.assertFalse(press(e, "RAlt"))
        self.assertTrue(press(e, "Down"))
        ev = []
        while not e.events.empty():
            ev.append(e.events.get())
        self.assertIn(("capture", "Down", ["Ctrl", "Alt"]), ev)
        self.assertFalse(e.capture_next)

    def test_failed_action_passes_press_and_release(self):
        e = make({"F9": {"type": "media", "action": "volume_up"}})
        def boom(_a):
            raise KeyError("bad action")
        e.media = boom
        self.assertFalse(press(e, "F9"))      # press forwarded...
        self.assertFalse(release(e, "F9"))    # ...and so is its release: nothing stuck in Windows

    def test_pause_doesnt_trigger_numlock_binding(self):
        e = make({"NumLock": {"type": "disable"}})
        self.assertFalse(e.handle(MK, 0x1D, 4))       # E1 half
        self.assertFalse(e.handle(MK, 0x45, 0))       # the 0x45 half of Pause: left alone
        self.assertFalse(e.handle(MK, 0x1D, 4 | 1))
        self.assertFalse(e.handle(MK, 0x45, 1))
        self.assertTrue(press(e, "NumLock"))          # a real NumLock still uses its binding
        release(e, "NumLock")

    def test_broken_profiles_file_falls_back(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "profiles.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write("{ this is not json")
        cfg = C.load(path)
        self.assertIn("_load_error", cfg)
        self.assertTrue(os.path.exists(path + ".broken"))
        self.assertNotIn("_load_error", C.load(path))   # the notice is never saved

    def test_normalise_repairs_types(self):
        cfg = C.normalise({"profiles": [None, {"name": "X", "layers": None}], "lock": "yes", "shortcuts": [1]})
        self.assertEqual([p["name"] for p in cfg["profiles"]], ["X"])
        self.assertEqual(cfg["profiles"][0]["layers"], {"base": {}, "shift": {}})
        self.assertTrue(cfg["lock"]["enabled"])
        self.assertEqual(cfg["shortcuts"], [])

    def test_combo_parse(self):
        self.assertEqual(K.parse_combo("lctrl + c"), ["LCtrl", "C"])
        with self.assertRaises(ValueError):
            K.parse_combo("Ctrl+Banana")


if __name__ == "__main__":
    unittest.main()


class BrightnessTests(unittest.TestCase):
    """Brightness rules from Screen Tint, without touching real monitors."""

    def make(self, **state):
        from keyforge import brightness as B
        path = os.path.join(tempfile.mkdtemp(), "b.json")
        b = B.Brightness(state_path=path, old_ini=None)
        b.state.update(state)
        return b

    def test_steps_floor_and_climb_out(self):
        b = self.make(scale=20)
        b.act("down"); self.assertEqual(b.state["scale"], 10)
        b.act("down"); self.assertTrue(b.state["min_mode"])          # past 10% = minimum
        b.act("down"); self.assertTrue(b.state["min_mode"])
        b.act("up"); self.assertEqual((b.state["min_mode"], b.state["scale"]), (False, 10))

    def test_toggle_remembers_dim_and_minimum(self):
        b = self.make(scale=100, last_dim=60)
        b.act("toggle"); self.assertEqual(b.state["scale"], 60)
        b.act("toggle"); self.assertEqual(b.state["scale"], 100)
        b.set_minimum(); b.act("toggle"); self.assertEqual(b.state["scale"], 100)
        b.act("toggle"); self.assertTrue(b.state["min_mode"])

    def test_actions_dont_write_files_on_the_keyboard_thread(self):
        b = self.make(scale=100)
        b.act("down")
        self.assertTrue(b._dirty)                      # the worker saves later
        self.assertFalse(os.path.exists(b.path))

    def test_targets_keep_calibration(self):
        b = self.make(scale=60)
        self.assertEqual([b._target(n, 0, 100) for n in (100, 28, 10)], [60, 17, 6])
        b.state["min_mode"] = True
        self.assertEqual([b._target(n, 0, 100) for n in (100, 28, 10)], [1, 1, 1])
