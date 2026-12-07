"""Profiles on disk: KeyForge\\profiles.json (beside the app, easy to back up or hand-edit).

{
  "version": 1,
  "keyboards": [],                           # keyboards KeyForge changes, e.g. ["VID_046D&PID_C33F"]; [] = all
  "keyboard_names": {},                      # names remembered for when unplugged
  "layout": "full",                          # picture: full | tkl | 60
  "panic_hotkey": true,                      # Ctrl+Alt+F12 toggles bypass
  "pinned_profile": null,                    # "Set as active": this profile wins over app switching
  "profiles": [
    {"name": "Default", "apps": [],          # profile 0 is used when no app profile matches
     "layers": {"base": {"F1": {...binding...}}, "shift": {}}}
  ]
}

Bindings:
  {"type": "remap",   "keys": ["LCtrl", "C"]}                 press/release a key or combo
  {"type": "disable"}
  {"type": "macro",   "steps": [...], "mode": "once|while_held|toggle", "loop_delay_ms": 30}
       steps: {"op": "down"|"up"|"tap", "key": "A"} | {"op": "delay", "ms": 50} | {"op": "text", "text": "gg"}
  {"type": "text",    "text": "hello"}
  {"type": "launch",  "target": "C:\\path\\app.exe or https://...", "args": ""}
  {"type": "media",   "action": "play_pause|next|prev|stop|volume_up|volume_down|mute"}
  {"type": "layer"}                                           hold for the Shift layer
  {"type": "brightness", "action": "down|up|toggle|normal|minimum"}   real monitor backlight (DDC/CI)
"""
import copy
import json
import os
import tempfile

import sys

# The KeyForge folder: beside KeyForge.exe when built, else the folder above this package.
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(APP_DIR, "profiles.json")

LAYOUTS = [("full", "Full size (with numpad)"), ("tkl", "Tenkeyless (no numpad)"), ("60", "60% (no F-row / arrows)")]


def default_config():
    return {
        "version": 1,
        "keyboards": [],          # [] = every keyboard
        "keyboard_names": {},
        "layout": "full",
        "panic_hotkey": True,
        "pinned_profile": None,   # name of a profile set active by hand (overrides app switching)
        # Scroll Lock = keyboard lock (cat guard): every key on every keyboard blocked until pressed again
        "lock": {"enabled": True, "key": "ScrollLock"},
        # global shortcuts: work in every profile; modifiers are side-less (either Ctrl, etc.)
        "shortcuts": [
            {"keys": ["Ctrl", "Alt", "Down"], "binding": {"type": "brightness", "action": "down"}},
            {"keys": ["Ctrl", "Alt", "Up"], "binding": {"type": "brightness", "action": "up"}},
            {"keys": ["Ctrl", "Alt", "0"], "binding": {"type": "brightness", "action": "toggle"}},
        ],
        "profiles": [new_profile("Default")],
    }


def new_profile(name, apps=None):
    return {"name": name, "apps": list(apps or []), "layers": {"base": {}, "shift": {}}}


def load(path=CONFIG_PATH):
    if not os.path.exists(path):
        cfg = default_config()
        save(cfg, path)
        return cfg
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        if not isinstance(cfg, dict):
            raise ValueError("not a settings object")
        return normalise(cfg)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as ex:
        # a bad hand-edit must not stop KeyForge starting: keep the broken file, start fresh
        broken = path + ".broken"
        try:
            os.replace(path, broken)
        except OSError:
            pass
        cfg = default_config()
        save(cfg, path)
        cfg["_load_error"] = f"profiles.json couldn't be read ({ex}). It was kept as profiles.json.broken."
        return cfg                    # _load_error is shown once by the window, never saved


def normalise(cfg):
    """Fill in missing settings and repair wrong types, so a hand-edit can't crash the app."""
    if "device_match" in cfg:     # settings from the first version
        old = cfg.pop("device_match") or ""
        cfg.setdefault("keyboards", [str(old).upper()] if old else [])
    base = default_config()
    for k, v in base.items():
        if k not in cfg or type(cfg[k]) is not type(v) and not (v is None or cfg[k] is None):
            cfg[k] = v
    cfg["keyboards"] = [str(k) for k in cfg["keyboards"] if isinstance(k, str)]
    cfg["keyboard_names"] = {str(k): str(v) for k, v in cfg["keyboard_names"].items()}
    if not isinstance(cfg.get("pinned_profile"), (str, type(None))):
        cfg["pinned_profile"] = None
    cfg["lock"].setdefault("enabled", True)
    cfg["lock"].setdefault("key", "ScrollLock")
    cfg["shortcuts"] = [sc for sc in cfg["shortcuts"] if isinstance(sc, dict)
                        and isinstance(sc.get("keys"), list) and sc["keys"] and isinstance(sc.get("binding"), dict)]
    profiles = []
    for p in cfg["profiles"]:
        if not isinstance(p, dict):
            continue
        p["name"] = str(p.get("name") or f"Profile {len(profiles) + 1}")
        if not isinstance(p.get("apps"), list):
            p["apps"] = []
        if not isinstance(p.get("layers"), dict):
            p["layers"] = {}
        for lay in ("base", "shift"):
            layer = p["layers"].get(lay)
            if not isinstance(layer, dict):
                layer = {}
            p["layers"][lay] = {k: b for k, b in layer.items() if isinstance(b, dict)}
        profiles.append(p)
    cfg["profiles"] = profiles or [new_profile("Default")]
    return cfg


def save(cfg, path=CONFIG_PATH):
    """Atomic write so a crash mid-save never leaves a half file."""
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix=".profiles.", suffix=".json", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def snapshot(cfg):
    return copy.deepcopy(cfg)


def describe(binding):
    """Short label for the keyboard picture and lists."""
    if not binding:
        return ""
    t = binding.get("type")
    if t == "remap":
        return "+".join(binding.get("keys", []))
    if t == "disable":
        return "off"
    if t == "macro":
        return "macro"
    if t == "text":
        s = binding.get("text", "")
        return (s[:8] + "…") if len(s) > 8 else s
    if t == "launch":
        tgt = binding.get("target", "")
        return os.path.basename(tgt.rstrip("/\\")) or tgt[:10]
    if t == "media":
        return {"play_pause": "play", "next": "next", "prev": "prev", "stop": "stop",
                "volume_up": "vol+", "volume_down": "vol-", "mute": "mute"}.get(binding.get("action"), "media")
    if t == "layer":
        return "SHIFT"
    if t == "brightness":
        return {"down": "dim-", "up": "dim+", "toggle": "dim", "normal": "bright", "minimum": "min"}.get(
            binding.get("action"), "bright")
    return t or ""
