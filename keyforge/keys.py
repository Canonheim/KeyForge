"""Key names, scancodes (set 1, as Interception reports them) and the on-screen layout.

A key is identified by (scancode, e0) -- e0 is the "extended" flag that separates
e.g. Right Ctrl from Left Ctrl, or the arrow keys from the numpad.
"""

# name: (scancode, e0)
SCANCODES = {
    "Esc": (0x01, False),
    "1": (0x02, False), "2": (0x03, False), "3": (0x04, False), "4": (0x05, False),
    "5": (0x06, False), "6": (0x07, False), "7": (0x08, False), "8": (0x09, False),
    "9": (0x0A, False), "0": (0x0B, False), "-": (0x0C, False), "=": (0x0D, False),
    "Backspace": (0x0E, False), "Tab": (0x0F, False),
    "Q": (0x10, False), "W": (0x11, False), "E": (0x12, False), "R": (0x13, False),
    "T": (0x14, False), "Y": (0x15, False), "U": (0x16, False), "I": (0x17, False),
    "O": (0x18, False), "P": (0x19, False), "[": (0x1A, False), "]": (0x1B, False),
    "Enter": (0x1C, False), "LCtrl": (0x1D, False),
    "A": (0x1E, False), "S": (0x1F, False), "D": (0x20, False), "F": (0x21, False),
    "G": (0x22, False), "H": (0x23, False), "J": (0x24, False), "K": (0x25, False),
    "L": (0x26, False), ";": (0x27, False), "'": (0x28, False), "`": (0x29, False),
    "LShift": (0x2A, False), "\\": (0x2B, False),
    "Z": (0x2C, False), "X": (0x2D, False), "C": (0x2E, False), "V": (0x2F, False),
    "B": (0x30, False), "N": (0x31, False), "M": (0x32, False), ",": (0x33, False),
    ".": (0x34, False), "/": (0x35, False), "RShift": (0x36, False),
    "Num*": (0x37, False), "LAlt": (0x38, False), "Space": (0x39, False),
    "CapsLock": (0x3A, False),
    "F1": (0x3B, False), "F2": (0x3C, False), "F3": (0x3D, False), "F4": (0x3E, False),
    "F5": (0x3F, False), "F6": (0x40, False), "F7": (0x41, False), "F8": (0x42, False),
    "F9": (0x43, False), "F10": (0x44, False),
    "NumLock": (0x45, False), "ScrollLock": (0x46, False),
    "Num7": (0x47, False), "Num8": (0x48, False), "Num9": (0x49, False), "Num-": (0x4A, False),
    "Num4": (0x4B, False), "Num5": (0x4C, False), "Num6": (0x4D, False), "Num+": (0x4E, False),
    "Num1": (0x4F, False), "Num2": (0x50, False), "Num3": (0x51, False),
    "Num0": (0x52, False), "Num.": (0x53, False),
    "F11": (0x57, False), "F12": (0x58, False),
    # F13-F24: no key on the board, but perfect remap targets for games / OBS binds
    "F13": (0x64, False), "F14": (0x65, False), "F15": (0x66, False), "F16": (0x67, False),
    "F17": (0x68, False), "F18": (0x69, False), "F19": (0x6A, False), "F20": (0x6B, False),
    "F21": (0x6C, False), "F22": (0x6D, False), "F23": (0x6E, False), "F24": (0x76, False),
    # extended (E0) keys
    "NumEnter": (0x1C, True), "RCtrl": (0x1D, True), "Num/": (0x35, True),
    "PrtSc": (0x37, True), "RAlt": (0x38, True),
    "Home": (0x47, True), "Up": (0x48, True), "PgUp": (0x49, True),
    "Left": (0x4B, True), "Right": (0x4D, True), "End": (0x4F, True),
    "Down": (0x50, True), "PgDn": (0x51, True), "Insert": (0x52, True), "Delete": (0x53, True),
    "LWin": (0x5B, True), "RWin": (0x5C, True), "Menu": (0x5D, True),
}

BY_CODE = {v: k for k, v in SCANCODES.items()}

MODIFIERS = {"LCtrl", "RCtrl", "LShift", "RShift", "LAlt", "RAlt", "LWin", "RWin"}

# Shortcuts use side-less modifiers: Ctrl+Alt+Down fires with either Ctrl and either Alt.
GENERIC_MODS = {"LCtrl": "Ctrl", "RCtrl": "Ctrl", "LShift": "Shift", "RShift": "Shift",
                "LAlt": "Alt", "RAlt": "Alt", "LWin": "Win", "RWin": "Win"}
MOD_ORDER = ["Ctrl", "Shift", "Alt", "Win"]


def parse_shortcut(text):
    """'ctrl + alt + down' -> ['Ctrl', 'Alt', 'Down'] (modifiers first, then one normal key)."""
    parts = [p.strip() for p in text.split("+") if p.strip()]
    mods, main = set(), None
    for p in parts:
        g = next((m for m in MOD_ORDER if m.lower() == p.lower()), None)
        if g is None and p in GENERIC_MODS:
            g = GENERIC_MODS[p]
        if g is None:
            k = next((k for k in SCANCODES if k.lower() == p.lower()), None)
            if k is None:
                raise ValueError(f"Unknown key: {p}")
            if main is not None:
                raise ValueError("A shortcut has one main key plus modifiers (Ctrl, Shift, Alt, Win).")
            main = k
        else:
            mods.add(g)
    if main is None:
        raise ValueError("Add a main key, e.g. Ctrl+Alt+Down.")
    return [m for m in MOD_ORDER if m in mods] + [main]


# Keys whose scancodes Windows handles oddly or the firmware owns: shown, not bindable.
UNBINDABLE = {"Fn", "Pause"}


def name_of(code, e0):
    return BY_CODE.get((code, bool(e0)))


def parse_combo(text):
    """'LCtrl+C' -> ['LCtrl', 'C'];  raises ValueError on an unknown key."""
    parts = [p.strip() for p in text.replace(" + ", "+").split("+") if p.strip()]
    # a lone '+' key isn't on the main block; Num+ covers it
    out = []
    for p in parts:
        match = next((k for k in SCANCODES if k.lower() == p.lower()), None)
        if match is None:
            raise ValueError(f"Unknown key: {p}")
        out.append(match)
    if not out:
        raise ValueError("No keys given")
    return out


# --- on-screen layout: full-size ANSI (smaller boards: see layout_for) ---------------
# (name, x, y, w, h, label) in key units
def _row(y, x, items):
    out = []
    for it in items:
        if isinstance(it, tuple):
            name, w = it[0], it[1]
            label = it[2] if len(it) > 2 else name
        else:
            name, w, label = it, 1.0, it
        out.append((name, x, y, w, 1.0, label))
        x += w
    return out


def _layout():
    L = []
    L.append(("Esc", 0, 0, 1, 1, "Esc"))
    for i, x in enumerate([2, 3, 4, 5]):
        L.append((f"F{i+1}", x, 0, 1, 1, f"F{i+1}"))
    for i, x in enumerate([6.5, 7.5, 8.5, 9.5]):
        L.append((f"F{i+5}", x, 0, 1, 1, f"F{i+5}"))
    for i, x in enumerate([11, 12, 13, 14]):
        L.append((f"F{i+9}", x, 0, 1, 1, f"F{i+9}"))
    L += [("PrtSc", 15.25, 0, 1, 1, "PrtSc"), ("ScrollLock", 16.25, 0, 1, 1, "ScrLk"),
          ("Pause", 17.25, 0, 1, 1, "Pause")]

    y = 1.25
    L += _row(y, 0, ["`", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "=",
                     ("Backspace", 2, "Bksp")])
    L += _row(y, 15.25, [("Insert", 1, "Ins"), "Home", "PgUp"])
    L += _row(y, 18.5, [("NumLock", 1, "Num"), ("Num/", 1, "/"), ("Num*", 1, "*"), ("Num-", 1, "-")])

    y += 1
    L += _row(y, 0, [("Tab", 1.5), "Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "[", "]",
                     ("\\", 1.5)])
    L += _row(y, 15.25, [("Delete", 1, "Del"), "End", "PgDn"])
    L += _row(y, 18.5, [("Num7", 1, "7"), ("Num8", 1, "8"), ("Num9", 1, "9")])
    L.append(("Num+", 21.5, y, 1, 2, "+"))

    y += 1
    L += _row(y, 0, [("CapsLock", 1.75, "Caps"), "A", "S", "D", "F", "G", "H", "J", "K", "L",
                     ";", "'", ("Enter", 2.25)])
    L += _row(y, 18.5, [("Num4", 1, "4"), ("Num5", 1, "5"), ("Num6", 1, "6")])

    y += 1
    L += _row(y, 0, [("LShift", 2.25, "Shift"), "Z", "X", "C", "V", "B", "N", "M", ",", ".", "/",
                     ("RShift", 2.75, "Shift")])
    L.append(("Up", 16.25, y, 1, 1, "Up"))
    L += _row(y, 18.5, [("Num1", 1, "1"), ("Num2", 1, "2"), ("Num3", 1, "3")])
    L.append(("NumEnter", 21.5, y, 1, 2, "Ent"))

    y += 1
    L += _row(y, 0, [("LCtrl", 1.25, "Ctrl"), ("LWin", 1.25, "Win"), ("LAlt", 1.25, "Alt"),
                     ("Space", 6.25, ""), ("RAlt", 1.25, "Alt"), ("RWin", 1.25, "Win"),
                     ("Fn", 1.25, "Fn"), ("RCtrl", 1.25, "Ctrl")])
    L += _row(y, 15.25, ["Left", "Down", "Right"])
    L.append(("Num0", 18.5, y, 2, 1, "0"))
    L.append(("Num.", 20.5, y, 1, 1, "."))
    return L


LAYOUT = _layout()
LAYOUT_W = 22.5
LAYOUT_H = 6.25


def layout_for(kind):
    """(keys, width, height) for the picture: 'full', 'tkl' (no numpad) or '60' (main block only).
    Keys a small board reaches through Fn aren't drawn - Windows sees them as the normal key anyway."""
    if kind == "tkl":
        return [k for k in LAYOUT if k[1] < 18.4], 18.25, LAYOUT_H
    if kind == "60":
        out = []
        for name, x, y, w, h, lab in LAYOUT:
            if x >= 15 or y < 1:
                continue
            if name == "`":                     # a 60% board's top-left key sends Esc
                name, lab = "Esc", "Esc"
            out.append((name, x, y - 1.25, w, h, lab))
        return out, 15.0, LAYOUT_H - 1.25
    return LAYOUT, LAYOUT_W, LAYOUT_H

# Everything you can pick as a remap target, in a sensible order for the dropdown.
TARGET_KEYS = [k for k in SCANCODES]
