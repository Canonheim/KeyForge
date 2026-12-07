"""KeyForge window: profiles on the left, the keyboard in the middle, the key editor on the right."""
import os
import queue
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

import threading

from . import config as C
from . import devices as D
from . import keys as K
from . import winapi

BG = "#0f1115"
PANEL = "#171a20"
PANEL2 = "#1e222a"
KEYC = "#262b34"
KEY_EDGE = "#353b47"
KEY_OFF = "#1a1d23"
TEXT = "#e6e9ef"
MUTED = "#8a93a3"
ACCENT = "#2bd1a8"
DANGER = "#ff5c6c"
PRESS = "#4a5568"

TYPE_COLOURS = {
    "remap": "#4da3ff", "disable": "#ff5c6c", "macro": "#b48cff", "text": "#5fd38d",
    "launch": "#ffa94d", "media": "#ffd43b", "layer": ACCENT, "brightness": "#e8e8e8",
}

ACTIONS = [
    ("", "Default (key works normally)"),
    ("remap", "Remap to a key or combo"),
    ("macro", "Macro"),
    ("text", "Type text"),
    ("launch", "Launch app / file / website"),
    ("media", "Media control"),
    ("brightness", "Screen brightness"),
    ("layer", "Shift layer (hold this key)"),
    ("disable", "Disable key"),
]
ACTION_LABEL = dict(ACTIONS)
LABEL_ACTION = {v: k for k, v in ACTIONS}

BRIGHTNESS_ACTIONS = [("down", "Dimmer (10% steps)"), ("up", "Brighter (10% steps)"),
                      ("toggle", "Toggle: dim <-> normal"), ("normal", "Normal (100%)"),
                      ("minimum", "Minimum (every screen at 1)")]

# what a global shortcut can do (the right-panel editor covers everything for single keys)
SHORTCUT_ACTIONS = [("brightness", "Screen brightness"), ("media", "Media control"), ("remap", "Send a key or combo"),
                    ("text", "Type text"), ("launch", "Launch app / file / website")]

MACRO_MODES = [("once", "Play once per press"), ("while_held", "Repeat while held"),
               ("toggle", "Toggle repeat on / off")]

U = 40          # pixels per key unit
M = 14          # canvas margin
GAP = 3

FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI Semibold", 10)
FONT_S = ("Segoe UI", 8)
FONT_H = ("Segoe UI Semibold", 12)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
SHOW_FLAG = os.path.join(C.APP_DIR, ".show_request")


TIP_DELAY_MS = 600
_tip_win = None


def show_tip(widget, text):
    """Small dark tooltip near the mouse pointer."""
    global _tip_win
    hide_tip()
    if not text:
        return
    root = widget.winfo_toplevel()
    w = tk.Toplevel(root)
    w.wm_overrideredirect(True)
    w.attributes("-topmost", True)
    tk.Label(w, text=text, bg="#2a2f39", fg=TEXT, font=FONT_S, justify="left", wraplength=320,
             padx=8, pady=5, relief="solid", bd=1, highlightthickness=0).pack()
    w.update_idletasks()
    x, y = root.winfo_pointerx() + 14, root.winfo_pointery() + 18
    sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
    x = min(x, sw - w.winfo_width() - 4)
    if y + w.winfo_height() > sh - 4:
        y = root.winfo_pointery() - w.winfo_height() - 10
    w.geometry(f"+{x}+{y}")
    _tip_win = w


def hide_tip():
    global _tip_win
    if _tip_win is not None:
        try:
            _tip_win.destroy()
        except tk.TclError:
            pass
        _tip_win = None


class Tip:
    """Hover a widget for TIP_DELAY_MS to see `text` (a string, or a function returning one)."""

    def __init__(self, widget, text):
        self.w, self.text, self.job = widget, text, None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._leave, add="+")
        widget.bind("<Destroy>", self._leave, add="+")

    def _enter(self, _e=None):
        self._cancel()
        self.job = self.w.after(TIP_DELAY_MS, self._show)

    def _leave(self, _e=None):
        self._cancel()
        hide_tip()

    def _cancel(self):
        if self.job:
            try:
                self.w.after_cancel(self.job)
            except tk.TclError:
                pass
            self.job = None

    def _show(self):
        self.job = None
        show_tip(self.w, self.text() if callable(self.text) else self.text)


def tip(widget, text):
    Tip(widget, text)
    return widget


def btn(parent, text, cmd, accent=False, danger=False, width=None, tip_text=None):
    bg = ACCENT if accent else (PANEL2 if not danger else "#3a1f25")
    fg = "#06110e" if accent else (TEXT if not danger else DANGER)
    b = tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg, activebackground=KEY_EDGE,
                  activeforeground=TEXT, relief="flat", bd=0, padx=10, pady=5, font=FONT,
                  cursor="hand2", highlightthickness=0)
    if width:
        b.configure(width=width)
    if tip_text:
        Tip(b, tip_text)
    return b


def label(parent, text="", muted=False, font=FONT, **kw):
    return tk.Label(parent, text=text, bg=kw.pop("bg", PANEL), fg=MUTED if muted else TEXT,
                    font=font, anchor="w", justify="left", **kw)


def step_text(s):
    op = s.get("op")
    if op == "delay":
        return "Wait", f"{s.get('ms', 0)} ms"
    if op == "text":
        return "Type", s.get("text", "")
    return {"tap": "Tap", "down": "Press", "up": "Release"}.get(op, op), s.get("key", "")


class StepDialog(tk.Toplevel):
    """Add / edit one macro step."""

    def __init__(self, parent, step=None):
        super().__init__(parent)
        self.title("Macro step")
        self.configure(bg=PANEL)
        self.resizable(False, False)
        self.result = None
        step = step or {"op": "tap", "key": "A"}
        ops = [("tap", "Tap key"), ("down", "Press key (hold)"), ("up", "Release key"),
               ("delay", "Wait"), ("text", "Type text")]
        self.op_map = dict(ops)
        self.rev = {v: k for k, v in ops}
        label(self, "Step", muted=True).grid(row=0, column=0, padx=12, pady=(12, 4), sticky="w")
        self.op = ttk.Combobox(self, values=[o[1] for o in ops], state="readonly", width=24)
        self.op.set(self.op_map.get(step.get("op"), "Tap key"))
        self.op.grid(row=0, column=1, padx=12, pady=(12, 4))
        tip(self.op, "What kind of step this is.")
        label(self, "Value", muted=True).grid(row=1, column=0, padx=12, pady=4, sticky="w")
        self.val = ttk.Combobox(self, values=K.TARGET_KEYS, width=24)
        v = step.get("key") or (str(step.get("ms")) if step.get("op") == "delay" else step.get("text", ""))
        self.val.set(v)
        self.val.grid(row=1, column=1, padx=12, pady=4)
        tip(self.val, "A key name, a number of milliseconds, or text, depending on the step.")
        self.hint = label(self, "", muted=True, font=FONT_S)
        self.hint.grid(row=2, column=0, columnspan=2, padx=12, sticky="w")
        row = tk.Frame(self, bg=PANEL)
        row.grid(row=3, column=0, columnspan=2, pady=12)
        btn(row, "OK", self._ok, accent=True, tip_text='Use this step.').pack(side="left", padx=4)
        btn(row, "Cancel", self.destroy).pack(side="left", padx=4)
        self.op.bind("<<ComboboxSelected>>", lambda e: self._hint())
        self._hint()
        self.transient(parent)
        self.grab_set()
        self.val.focus_set()
        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())

    def _hint(self):
        op = self.rev[self.op.get()]
        self.hint.configure(text={"delay": "milliseconds, e.g. 50", "text": "any text, typed as-is"}
                            .get(op, "a key name from the list, e.g. A, LCtrl, F13, Up"))
        self.val.configure(values=[] if op in ("delay", "text") else K.TARGET_KEYS)

    def _ok(self):
        op = self.rev[self.op.get()]
        v = self.val.get()
        try:
            if op == "delay":
                ms = int(v)
                if ms < 0:
                    raise ValueError
                self.result = {"op": "delay", "ms": ms}
            elif op == "text":
                self.result = {"op": "text", "text": v}
            else:
                self.result = {"op": op, "key": K.parse_combo(v)[0]}
        except ValueError:
            self.hint.configure(text="That value doesn't work here - check it.", fg=DANGER)
            return
        self.destroy()


class KeyboardDialog(tk.Toplevel):
    """Pick which keyboards KeyForge changes."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("Choose keyboards")
        self.configure(bg=PANEL)
        self.resizable(False, False)
        chosen = list(app.cfg.get("keyboards") or [])
        label(self, "Which keyboards should KeyForge change?", font=FONT_H).pack(fill="x", padx=16, pady=(14, 2))
        label(self, "Keyboards you leave out keep working completely normally.", muted=True,
              font=FONT_S).pack(fill="x", padx=16, pady=(0, 10))
        self.mode = tk.StringVar(value="some" if chosen else "all")
        s = ttk.Style(self)
        s.configure("KF.TRadiobutton", background=PANEL, foreground=TEXT, font=FONT)
        s.map("KF.TRadiobutton", background=[("active", PANEL)])
        tip(ttk.Radiobutton(self, text="Every keyboard", value="all", variable=self.mode, style="KF.TRadiobutton",
                            command=self._mode_changed),
            "Your bindings apply to every keyboard plugged into this PC.").pack(fill="x", padx=16)
        tip(ttk.Radiobutton(self, text="Only the keyboards ticked below", value="some", variable=self.mode,
                            style="KF.TRadiobutton", command=self._mode_changed),
            "Only the ticked keyboards are changed; the rest type normally.").pack(fill="x", padx=16, pady=(2, 8))

        box = tk.Frame(self, bg=PANEL2)
        box.pack(fill="x", padx=16)
        self.vars, self.checks, self.typing_lbls = {}, [], {}
        kbs = app.known_keyboards()
        if not kbs:
            label(box, "No keyboards seen yet - the driver isn't running.", muted=True, bg=PANEL2).pack(padx=10, pady=10)
        for key, (name, connected) in kbs.items():
            row = tk.Frame(box, bg=PANEL2)
            row.pack(fill="x", padx=8, pady=3)
            v = tk.BooleanVar(value=key in chosen)
            self.vars[key] = v
            s.configure("KF2.TCheckbutton", background=PANEL2, foreground=TEXT, font=FONT)
            s.map("KF2.TCheckbutton", background=[("active", PANEL2)])
            cb = ttk.Checkbutton(row, text=name, variable=v, style="KF2.TCheckbutton")
            cb.pack(side="left")
            tip(cb, f"{name}\nID {key.replace('VID_', '').replace('&PID_', ':')}"
                    f"\n{'Plugged in now.' if connected else 'Not plugged in right now (remembered).'}")
            self.checks.append(cb)
            tk.Label(row, text="" if connected else "not plugged in", bg=PANEL2, fg=MUTED,
                     font=FONT_S).pack(side="left", padx=8)
            t = tk.Label(row, text="", bg=PANEL2, fg=ACCENT, font=FONT_S)
            t.pack(side="right")
            self.typing_lbls[key] = t
        label(self, "Not sure which is which? Press a key on a keyboard and its row lights up.\n"
                    "Gaming mice and receivers can show up here too - they have keyboard parts.",
              muted=True, font=FONT_S).pack(fill="x", padx=16, pady=(8, 0))
        self.err = label(self, "", font=FONT_S)
        self.err.configure(fg=DANGER)
        self.err.pack(fill="x", padx=16)
        row = tk.Frame(self, bg=PANEL)
        row.pack(pady=12)
        btn(row, "Save", self._ok, accent=True, tip_text="Use these keyboards. Takes effect immediately.").pack(side="left", padx=4)
        btn(row, "Cancel", self.destroy).pack(side="left", padx=4)
        self._mode_changed()
        self.transient(app.root)
        self.grab_set()
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Destroy>", lambda e: setattr(app, "kb_dialog", None) if e.widget is self else None)
        app.kb_dialog = self

    def _mode_changed(self):
        st = "normal" if self.mode.get() == "some" else "disabled"
        for cb in self.checks:
            cb.configure(state=st)

    def typing(self, key):
        lbl = self.typing_lbls.get(key)
        if lbl is None:
            return
        lbl.configure(text="● typing")
        job = getattr(lbl, "_job", None)
        if job:
            lbl.after_cancel(job)
        lbl._job = lbl.after(700, lambda: lbl.configure(text=""))

    def _ok(self):
        chosen = [k for k, v in self.vars.items() if v.get()] if self.mode.get() == "some" else []
        if self.mode.get() == "some" and not chosen:
            self.err.configure(text="Tick at least one keyboard, or choose 'Every keyboard'.")
            return
        kbs = self.app.known_keyboards()
        self.app.cfg["keyboards"] = chosen
        self.app.cfg["keyboard_names"] = {k: kbs[k][0] for k in chosen if k in kbs}
        self.app.commit()
        self.app.refresh_keyboard_summary()
        self.destroy()


class ShortcutEditDialog(tk.Toplevel):
    """Add / edit one global shortcut."""

    def __init__(self, app, sc=None):
        super().__init__(app.root)
        self.app = app
        self.result = None
        self.title("Shortcut")
        self.configure(bg=PANEL)
        self.resizable(False, False)
        sc = sc or {"keys": [], "binding": {"type": "brightness", "action": "toggle"}}
        b = sc.get("binding", {})
        label(self, "Keys", muted=True).grid(row=0, column=0, padx=12, pady=(14, 4), sticky="w")
        self.keys_var = tk.StringVar(value="+".join(sc.get("keys", [])))
        e = tk.Entry(self, textvariable=self.keys_var, bg=PANEL2, fg=TEXT, insertbackground=TEXT, relief="flat",
                     font=FONT, width=26)
        e.grid(row=0, column=1, padx=(12, 4), pady=(14, 4), ipady=4)
        tip(e, "Modifiers plus one key, e.g. Ctrl+Alt+Down. Either Ctrl / Alt / Shift / Win counts.")
        btn(self, "Capture", self._capture, tip_text="Click, then press the whole shortcut on your keyboard "
                                                   "(hold the modifiers, press the key).").grid(row=0, column=2, padx=(0, 12), pady=(14, 4))
        label(self, "Does", muted=True).grid(row=1, column=0, padx=12, pady=4, sticky="w")
        self.type_box = ttk.Combobox(self, values=[a[1] for a in SHORTCUT_ACTIONS], state="readonly", width=26, font=FONT)
        self.type_box.set(dict(SHORTCUT_ACTIONS).get(b.get("type"), SHORTCUT_ACTIONS[0][1]))
        self.type_box.grid(row=1, column=1, columnspan=2, padx=12, pady=4, sticky="we")
        self.type_box.bind("<<ComboboxSelected>>", lambda ev: self._value_widget({}))
        self.val_frame = tk.Frame(self, bg=PANEL)
        self.val_frame.grid(row=2, column=0, columnspan=3, padx=12, pady=4, sticky="we")
        self.err = label(self, "", font=FONT_S)
        self.err.configure(fg=DANGER)
        self.err.grid(row=3, column=0, columnspan=3, padx=12, sticky="w")
        row = tk.Frame(self, bg=PANEL)
        row.grid(row=4, column=0, columnspan=3, pady=12)
        btn(row, "OK", self._ok, accent=True).pack(side="left", padx=4)
        btn(row, "Cancel", self.destroy).pack(side="left", padx=4)
        self._value_widget(b)
        self.transient(app.root)
        self.grab_set()
        self.bind("<Escape>", lambda ev: self.destroy())
        self.bind("<Destroy>", lambda ev: app.cancel_capture() if ev.widget is self else None)

    def _type(self):
        return {v: k for k, v in SHORTCUT_ACTIONS}[self.type_box.get()]

    def _value_widget(self, b):
        for w in self.val_frame.winfo_children():
            w.destroy()
        t = self._type()
        self.val = None
        if t == "brightness":
            self.val = ttk.Combobox(self.val_frame, values=[a[1] for a in BRIGHTNESS_ACTIONS], state="readonly", font=FONT)
            self.val.set(dict(BRIGHTNESS_ACTIONS).get(b.get("action"), BRIGHTNESS_ACTIONS[2][1]))
        elif t == "media":
            self.val = ttk.Combobox(self.val_frame, values=[v[1] for v in winapi.MEDIA.values()], state="readonly", font=FONT)
            self.val.set(winapi.MEDIA.get(b.get("action", "play_pause"))[1])
        elif t == "remap":
            self.val = ttk.Combobox(self.val_frame, values=K.TARGET_KEYS, font=FONT)
            self.val.set("+".join(b.get("keys", [])))
        elif t == "text":
            self.val = tk.Entry(self.val_frame, bg=PANEL2, fg=TEXT, insertbackground=TEXT, relief="flat", font=FONT)
            self.val.insert(0, b.get("text", ""))
        elif t == "launch":
            self.val = tk.Entry(self.val_frame, bg=PANEL2, fg=TEXT, insertbackground=TEXT, relief="flat", font=FONT)
            self.val.insert(0, b.get("target", ""))
        self.val.pack(fill="x", ipady=3)

    def _capture(self):
        if not self.app.engine.running:
            self.err.configure(text="The driver isn't running - type the keys instead.")
            return
        self.app.shortcut_capture = self
        self.app.capture_target = "shortcut"
        self.app.engine.capture_next = "combo"    # modifiers pass; the first normal key ends it
        self.err.configure(text="Hold the modifiers and press the key...", fg=ACCENT)

    def captured(self, name, mods):
        self.keys_var.set("+".join(list(mods) + [name]))
        self.err.configure(text="", fg=DANGER)

    def _ok(self):
        try:
            keys_ = K.parse_shortcut(self.keys_var.get())
            if len(keys_) == 1 and self._type() != "brightness":
                pass  # a lone key is allowed (e.g. F13), it just beats profile bindings
            t, v = self._type(), self.val.get()
            if t == "brightness":
                b = {"type": t, "action": {x[1]: x[0] for x in BRIGHTNESS_ACTIONS}[v]}
            elif t == "media":
                b = {"type": t, "action": {x[1]: k for k, x in winapi.MEDIA.items()}[v]}
            elif t == "remap":
                b = {"type": t, "keys": K.parse_combo(v)}
            elif t == "text":
                if not v:
                    raise ValueError("Type some text.")
                b = {"type": t, "text": v}
            else:
                if not v.strip():
                    raise ValueError("Pick something to launch.")
                b = {"type": t, "target": v.strip(), "args": ""}
        except (ValueError, KeyError) as ex:
            self.err.configure(text=str(ex) or "Check the values.", fg=DANGER)
            return
        self.result = {"keys": keys_, "binding": b}
        self.destroy()


class ShortcutsDialog(tk.Toplevel):
    """Global shortcuts: key combos that work in every profile (e.g. Ctrl+Alt+Down = dimmer)."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("Shortcuts")
        self.configure(bg=PANEL)
        label(self, "Shortcuts", font=FONT_H).pack(fill="x", padx=16, pady=(14, 0))
        label(self, "Key combos that work in every profile, on the keyboards KeyForge changes.",
              muted=True, font=FONT_S).pack(fill="x", padx=16, pady=(0, 8))
        frame = tk.Frame(self, bg=PANEL)
        frame.pack(fill="both", expand=True, padx=16)
        self.tree = ttk.Treeview(frame, columns=("keys", "does"), show="headings", height=8)
        self.tree.heading("keys", text="KEYS", anchor="w")
        self.tree.heading("does", text="DOES", anchor="w")
        self.tree.column("keys", width=170, anchor="w")
        self.tree.column("does", width=330, anchor="w")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.edit())
        tip(self.tree, "Double-click a shortcut to change it.")
        row = tk.Frame(self, bg=PANEL)
        row.pack(fill="x", padx=16, pady=10)
        btn(row, "Add", self.add, tip_text="Add a new shortcut.").pack(side="left")
        btn(row, "Edit", self.edit, tip_text="Change the selected shortcut.").pack(side="left", padx=4)
        btn(row, "Remove", self.remove, danger=True, tip_text="Delete the selected shortcut.").pack(side="left")
        btn(row, "Close", self.destroy).pack(side="right")
        self.refresh()
        self.transient(app.root)

    def items(self):
        return self.app.cfg.setdefault("shortcuts", [])

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for i, sc in enumerate(self.items()):
            self.tree.insert("", "end", iid=str(i), values=("+".join(sc["keys"]), self.app._long_desc(sc["binding"])))

    def _sel(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _dupe(self, keys_, skip=None):
        return any(sc["keys"] == keys_ for i, sc in enumerate(self.items()) if i != skip)

    def add(self):
        d = ShortcutEditDialog(self.app)
        self.wait_window(d)
        if d.result:
            if self._dupe(d.result["keys"]):
                messagebox.showinfo("Shortcuts", "That shortcut already exists - edit it instead.", parent=self)
                return
            self.items().append(d.result)
            self.app.commit()
            self.refresh()

    def edit(self):
        i = self._sel()
        if i is None:
            return
        d = ShortcutEditDialog(self.app, self.items()[i])
        self.wait_window(d)
        if d.result:
            if self._dupe(d.result["keys"], skip=i):
                messagebox.showinfo("Shortcuts", "Another shortcut already uses those keys.", parent=self)
                return
            self.items()[i] = d.result
            self.app.commit()
            self.refresh()

    def remove(self):
        i = self._sel()
        if i is not None:
            del self.items()[i]
            self.app.commit()
            self.refresh()


class BrightnessDialog(tk.Toplevel):
    """Screen brightness (real monitor backlight over DDC/CI), ported from Screen Tint."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.b = app.brightness
        self.title("Screen brightness")
        self.configure(bg=PANEL)
        self.resizable(False, False)
        label(self, "Screen brightness", font=FONT_H).pack(fill="x", padx=16, pady=(14, 0))
        label(self, "Changes your monitors' real backlight, so it dims everything - Chrome and games too - and\n"
                    "never shows in screenshots or recordings. Each screen goes to a percentage of its own normal.",
              muted=True, font=FONT_S).pack(fill="x", padx=16, pady=(0, 10))
        self.level = label(self, "", font=("Segoe UI Semibold", 14))
        self.level.pack(fill="x", padx=16)
        self.screens = label(self, "", muted=True, font=FONT_S)
        self.screens.pack(fill="x", padx=16, pady=(2, 10))
        row = tk.Frame(self, bg=PANEL)
        row.pack(fill="x", padx=16)
        for text, act, t in (("Dimmer", "down", "10% darker. One more press at 10% = minimum."),
                             ("Brighter", "up", "10% brighter."),
                             ("Normal", "normal", "Back to each screen's normal level."),
                             ("Minimum", "minimum", "Every screen at brightness 1.")):
            btn(row, text, lambda a=act: self._act(a), tip_text=t).pack(side="left", padx=(0, 4))
        row2 = tk.Frame(self, bg=PANEL)
        row2.pack(fill="x", padx=16, pady=(10, 0))
        label(row2, "Set to:", muted=True).pack(side="left")
        self.preset = ttk.Combobox(row2, values=[f"{v}%" for v in range(100, 0, -10)], state="readonly", width=8, font=FONT)
        self.preset.pack(side="left", padx=6)
        self.preset.bind("<<ComboboxSelected>>", lambda e: (self.b.set_scale(int(self.preset.get()[:-1])), self.after(200, self.refresh)))
        tip(self.preset, "Jump straight to a level.")
        btn(row2, "Re-capture normal", self._recapture,
            tip_text="Set your monitors how you like them with their own buttons first, then click this: "
                     "today's levels become 'normal' (100%).").pack(side="right")
        sc = ", ".join("+".join(s["keys"]) for s in app.cfg.get("shortcuts", []) if s["binding"].get("type") == "brightness")
        label(self, f"Shortcuts: {sc or 'none - add some under Shortcuts'}", muted=True, font=FONT_S).pack(fill="x", padx=16, pady=(12, 0))
        btn(self, "Close", self.destroy).pack(pady=12)
        self.refresh()
        self.transient(app.root)

    def _act(self, a):
        self.b.act(a)
        self.after(200, self.refresh)

    def _recapture(self):
        if messagebox.askyesno("Re-capture normal", "Make the levels your monitors are at right now the new "
                               "'normal' (100%)?", parent=self):
            threading.Thread(target=self.b.recapture, daemon=True).start()
            self.after(1500, self.refresh)

    def refresh(self):
        self.level.configure(text="Now: " + self.b.describe())
        scr = self.b.screens()
        self.screens.configure(text="   ".join(f"{l}: {t} (normal {n})" for l, n, t in scr) or "Reading your screens...")


class App:
    def __init__(self, root, cfg, engine, events, tray_events, brightness=None):
        self.root = root
        self.brightness = brightness
        self.shortcut_capture = None
        self._dialogs = {}
        self.banner = None
        self._led_synced = False
        self.osd_win = None
        self.cfg = cfg
        self.engine = engine
        self.events = events
        self.tray_events = tray_events
        self.profile_i = 0
        self.layer = "base"
        self.selected = None
        self.key_items = {}       # name -> (rect_id, label_id, bind_id)
        self.key_w = {}
        self.pressed = set()
        self.recording = False
        self.rec_live = []
        self.macro_steps = []
        self.capture_target = None   # "select" or "remap"
        self.status_text = "Starting..."
        self.devs = []            # [(dev, hwid, matched)] from the engine
        self.dev_keys = {}        # device number -> keyboard key
        self.names = dict(cfg.get("keyboard_names", {}))
        self._names_asked = set()
        self.kb_dialog = None
        self.quitting = False

        root.title("KeyForge")
        root.configure(bg=BG)
        root.geometry("1680x800")
        root.minsize(1500, 720)
        root.protocol("WM_DELETE_WINDOW", self.hide)
        icon = os.path.join(C.APP_DIR, "assets", "keyforge.ico")
        if os.path.exists(icon):
            try:
                root.iconbitmap(icon)
            except tk.TclError:
                pass
        self._style()
        self._build()
        self.refresh_profiles()
        self.select_key(None)
        self.active_lbl.configure(text="Active: " + cfg["profiles"][engine.profile_index]["name"])
        self.refresh_keyboard_summary()
        self._lookup_names()
        root.report_callback_exception = self._report_error
        err = cfg.pop("_load_error", None)
        if err:
            root.after(800, lambda: messagebox.showwarning("KeyForge", err + "\n\nKeyForge started with fresh settings.",
                                                           parent=root))
        root.after(30, self._poll)
        root.after(500, self._poll_show_flag)
        root.after(1500, self._sync_lock_led)

    # ------------------------------------------------------------------ style / layout
    def _style(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure("TCombobox", fieldbackground=PANEL2, background=PANEL2, foreground=TEXT,
                    arrowcolor=TEXT, bordercolor=KEY_EDGE, lightcolor=PANEL2, darkcolor=PANEL2)
        s.map("TCombobox", fieldbackground=[("readonly", PANEL2)], foreground=[("readonly", TEXT)],
              selectbackground=[("readonly", PANEL2)], selectforeground=[("readonly", TEXT)])
        self.root.option_add("*TCombobox*Listbox.background", PANEL2)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#06110e")
        s.configure("Treeview", background=PANEL2, fieldbackground=PANEL2, foreground=TEXT,
                    bordercolor=PANEL2, rowheight=24, font=FONT)
        s.configure("Treeview.Heading", background=PANEL, foreground=MUTED, relief="flat", font=FONT_S)
        s.map("Treeview", background=[("selected", "#24433c")], foreground=[("selected", TEXT)])
        s.configure("Vertical.TScrollbar", background=PANEL2, troughcolor=PANEL, bordercolor=PANEL,
                    arrowcolor=MUTED)
        s.configure("TCheckbutton", background=PANEL, foreground=TEXT, font=FONT)
        s.map("TCheckbutton", background=[("active", PANEL)])
        s.configure("TSpinbox", fieldbackground=PANEL2, foreground=TEXT, background=PANEL2, arrowcolor=TEXT)

    def _build(self):
        r = self.root
        # top bar
        top = tk.Frame(r, bg=BG)
        top.pack(fill="x", padx=16, pady=(12, 8))
        tk.Label(top, text="KEYFORGE", bg=BG, fg=ACCENT, font=("Segoe UI Black", 18)).pack(side="left")
        self.sub_lbl = tk.Label(top, text="", bg=BG, fg=MUTED, font=FONT_H)
        self.sub_lbl.pack(side="left", pady=(6, 0))
        self.bypass_btn = btn(top, "Bypass: off", self.toggle_bypass, tip_text='Turn every remap and macro off at once, so all keys type normally. Click again to turn them back on. Same as Ctrl+Alt+F12.')
        btn(top, "Quit", self.quit, danger=True, tip_text='Close KeyForge completely. Every key goes back to normal until you start it again. (The X button only hides it to the tray.)').pack(side="right", padx=(8, 0))
        self.bypass_btn.pack(side="right", padx=(8, 0))
        self.active_lbl = tk.Label(top, text="", bg=BG, fg=TEXT, font=FONT_B)
        self.active_lbl.pack(side="right", padx=12)
        self.status_dot = tk.Label(top, text="●", bg=BG, fg=MUTED, font=FONT_H)
        self.status_lbl = tk.Label(top, text="", bg=BG, fg=MUTED, font=FONT)
        self.status_lbl.pack(side="right")
        self.status_dot.pack(side="right", padx=(0, 4))

        body = tk.Frame(r, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 14))

        self._build_left(body)
        self._build_right(body)
        self._build_center(body)

    def _build_left(self, body):
        left = tk.Frame(body, bg=PANEL, width=250)
        left.pack(side="left", fill="y", padx=(0, 12))
        left.pack_propagate(False)
        label(left, "PROFILES", muted=True, font=FONT_S).pack(fill="x", padx=12, pady=(12, 4))
        self.prof_list = tk.Listbox(left, bg=PANEL2, fg=TEXT, selectbackground="#24433c",
                                    selectforeground=TEXT, relief="flat", bd=0, highlightthickness=0,
                                    font=FONT, activestyle="none", height=6, exportselection=False)
        self.prof_list.pack(fill="x", padx=12)
        tip(self.prof_list, "Your profiles. Pick one to edit it. KeyForge switches to a profile by itself "
                            "when one of its apps is focused, and uses Default otherwise.")
        self.prof_list.bind("<<ListboxSelect>>", lambda e: self._on_profile_pick())
        row = tk.Frame(left, bg=PANEL)
        row.pack(fill="x", padx=12, pady=6)
        btn(row, "New", self.new_profile, tip_text='Make a new, empty profile (for example, one per game).').pack(side="left")
        btn(row, "Rename", self.rename_profile, tip_text='Rename the selected profile.').pack(side="left", padx=4)
        btn(row, "Copy", self.copy_profile, tip_text="Duplicate the selected profile with all its bindings. Its apps aren't copied.").pack(side="left")
        self.del_btn = btn(row, "Delete", self.delete_profile, danger=True, tip_text="Delete the selected profile and all its bindings. The Default profile can't be deleted.")
        self.del_btn.pack(side="left", padx=4)
        self.pin_btn = btn(left, "Set as active", self.toggle_pin,
                           tip_text=lambda: self._pin_tip())
        self.pin_btn.pack(fill="x", padx=12, pady=(0, 2))

        self.apps_title = label(left, "", muted=True, font=FONT_S, wraplength=226)
        self.apps_title.pack(fill="x", padx=12, pady=(14, 4))
        self.apps_list = tk.Listbox(left, bg=PANEL2, fg=TEXT, selectbackground="#24433c",
                                    relief="flat", bd=0, highlightthickness=0, font=FONT, height=4,
                                    exportselection=False)
        self.apps_list.pack(fill="x", padx=12)
        tip(self.apps_list, "Apps that switch this profile on while they're focused (matched by .exe name).")
        self.apps_row = tk.Frame(left, bg=PANEL)
        self.apps_row.pack(fill="x", padx=12, pady=6)
        btn(self.apps_row, "Add app", self.add_running_app, tip_text='Pick from programs running right now. Start the game first, then add it here.').pack(side="left")
        btn(self.apps_row, "Browse", self.add_app_browse, tip_text="Find the game's .exe on disk to add it.").pack(side="left", padx=4)
        btn(self.apps_row, "Remove", self.remove_app, tip_text='Take the selected app off this profile.').pack(side="left")

        # settings
        label(left, "SETTINGS", muted=True, font=FONT_S).pack(fill="x", padx=12, pady=(12, 4))
        btn(left, "Choose keyboards...", lambda: self._single(KeyboardDialog),
            tip_text="Pick which keyboards KeyForge changes: every keyboard, or only the ones you tick."
            ).pack(fill="x", padx=12, pady=(0, 2))
        self.kb_lbl = label(left, "", muted=True, font=FONT_S, wraplength=226)
        self.kb_lbl.pack(fill="x", padx=12, pady=(0, 6))
        tip(self.kb_lbl, lambda: "Keyboards KeyForge is changing right now.")
        lrow = tk.Frame(left, bg=PANEL)
        lrow.pack(fill="x", padx=12, pady=(0, 6))
        label(lrow, "Picture:", muted=True).pack(side="left")
        self.layout_box = ttk.Combobox(lrow, values=[l[1] for l in C.LAYOUTS], state="readonly", width=22, font=FONT_S)
        self.layout_box.set(dict(C.LAYOUTS).get(self.cfg.get("layout", "full"), C.LAYOUTS[0][1]))
        self.layout_box.pack(side="left", padx=6)
        self.layout_box.bind("<<ComboboxSelected>>", lambda e: self._layout_changed())
        tip(self.layout_box, "Which keyboard shape to draw. It only changes the picture - every key works "
                             "either way. Keys a small board reaches through Fn act as the normal key.")
        self.lock_var = tk.BooleanVar(value=(self.cfg.get("lock") or {}).get("enabled", False))
        tip(ttk.Checkbutton(left, text="Scroll Lock locks the keyboard", variable=self.lock_var,
                            command=self._lock_setting_changed),
            "Cat guard: press Scroll Lock and EVERY key on every keyboard is blocked until you press Scroll Lock "
            "again. The mouse keeps working, and the tray icon has 'Unlock keyboard'.").pack(fill="x", padx=12, pady=2)
        srow = tk.Frame(left, bg=PANEL)
        srow.pack(fill="x", padx=12, pady=(4, 4))
        btn(srow, "Shortcuts...", lambda: self._single(ShortcutsDialog),
            tip_text="Key combos that work in every profile, like Ctrl+Alt+Down for a dimmer screen.").pack(side="left", fill="x", expand=True)
        btn(srow, "Brightness...", self.open_brightness,
            tip_text="Your monitors' real brightness: levels, presets and the 'normal' each screen goes back to.").pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.panic = tk.BooleanVar(value=self.cfg.get("panic_hotkey", True))
        tip(ttk.Checkbutton(left, text="Ctrl+Alt+F12 = bypass", variable=self.panic,
                        command=self._settings_changed), 'Lets Ctrl+Alt+F12 turn bypass on or off from anywhere, even in a game.').pack(fill="x", padx=12, pady=2)
        self.autostart = tk.BooleanVar(value=self._autostart_on())
        tip(ttk.Checkbutton(left, text="Start with Windows (tray)", variable=self.autostart,
                        command=self._autostart_changed), 'Start KeyForge hidden in the tray when you sign in to Windows.').pack(fill="x", padx=12, pady=2)
        btn(left, "Uninstall KeyForge...", self.uninstall, danger=True,
            tip_text="Remove KeyForge from this PC: quits it, puts your screens back to normal brightness, removes "
                     "'Start with Windows', the desktop shortcut and (if you say yes) the keyboard driver. "
                     "Your bindings are kept."
            ).pack(fill="x", padx=12, pady=(8, 2))
        self.dev_lbl = label(left, "", muted=True, font=FONT_S, wraplength=226)
        self.dev_lbl.pack(fill="x", padx=12, pady=(10, 4))
        self.fg_lbl = label(left, "", muted=True, font=FONT_S, wraplength=226)
        self.fg_lbl.pack(fill="x", padx=12)

    def _build_center(self, body):
        center = tk.Frame(body, bg=BG)
        center.pack(side="left", fill="both", expand=True)
        bar = tk.Frame(center, bg=BG)
        bar.pack(fill="x", pady=(0, 6))
        self.layer_btns = {}
        for lay, text in (("base", "Base layer"), ("shift", "Shift layer")):
            b = tk.Button(bar, text=text, command=lambda l=lay: self.set_layer(l), relief="flat", bd=0,
                          padx=14, pady=5, font=FONT_B, cursor="hand2", highlightthickness=0)
            b.pack(side="left", padx=(0, 4))
            self.layer_btns[lay] = b
            tip(b, "Bindings that apply normally." if lay == "base" else
                "A second set of bindings, active only while you hold a key set to 'Shift layer' (like G-Shift).")
        btn(bar, "Pick key by pressing it", self.pick_by_press, tip_text='Click this, then press a key on your keyboard to select that key for editing.').pack(side="right")
        self.layer_hint = tk.Label(bar, text="", bg=BG, fg=MUTED, font=FONT_S)
        self.layer_hint.pack(side="left", padx=10)

        self.canvas = tk.Canvas(center, width=10, height=10, bg=PANEL, highlightthickness=0)
        self.canvas.pack(anchor="w")
        self._draw_keyboard()

        legend = tk.Frame(center, bg=BG)
        legend.pack(fill="x", pady=(6, 8))
        for t, col in TYPE_COLOURS.items():
            tk.Label(legend, text="■", bg=BG, fg=col, font=FONT).pack(side="left")
            tk.Label(legend, text={"layer": "shift key"}.get(t, t) + "   ", bg=BG, fg=MUTED,
                     font=FONT_S).pack(side="left")

        label(center, "BINDINGS IN THIS PROFILE", muted=True, font=FONT_S, bg=BG).pack(fill="x")
        frame = tk.Frame(center, bg=BG)
        frame.pack(fill="both", expand=True, pady=(4, 0))
        self.bind_tree = ttk.Treeview(frame, columns=("key", "layer", "action"), show="headings", height=6)
        for col, w in (("key", 120), ("layer", 90), ("action", 600)):
            self.bind_tree.heading(col, text=col.upper(), anchor="w")
            self.bind_tree.column(col, width=w, anchor="w", stretch=(col == "action"))
        self.bind_tree.pack(side="left", fill="both", expand=True)
        tip(self.bind_tree, "Every binding in this profile. Click a row to jump to that key.")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.bind_tree.yview)
        sb.pack(side="right", fill="y")
        self.bind_tree.configure(yscrollcommand=sb.set)
        self.bind_tree.bind("<<TreeviewSelect>>", self._on_bind_tree)

    def _build_right(self, body):
        right = tk.Frame(body, bg=PANEL, width=390)
        right.pack(side="right", fill="y", padx=(12, 0))
        right.pack_propagate(False)
        self.key_title = label(right, "", font=("Segoe UI Semibold", 16))
        self.key_title.pack(fill="x", padx=14, pady=(14, 0))
        self.key_sub = label(right, "", muted=True, font=FONT_S, wraplength=360)
        self.key_sub.pack(fill="x", padx=14, pady=(0, 10))
        self.action = ttk.Combobox(right, values=[a[1] for a in ACTIONS], state="readonly", font=FONT)
        self.action.pack(fill="x", padx=14)
        tip(self.action, "What this key should do. Pick an action, set it up below, then click Save binding.")
        self.action.bind("<<ComboboxSelected>>", lambda e: self._show_editor(LABEL_ACTION[self.action.get()]))
        self.editor = tk.Frame(right, bg=PANEL)
        self.editor.pack(fill="both", expand=True, padx=14, pady=10)
        self.err_lbl = label(right, "", font=FONT_S)
        self.err_lbl.configure(fg=DANGER)
        self.err_lbl.pack(fill="x", padx=14)
        row = tk.Frame(right, bg=PANEL)
        row.pack(fill="x", padx=14, pady=(4, 14))
        self.save_btn = btn(row, "Save binding", self.save_binding, accent=True, tip_text="Save this key's binding. It takes effect immediately.")
        self.save_btn.pack(side="left")
        self.clear_btn = btn(row, "Clear", self.clear_binding, tip_text="Remove this key's binding so it types normally again.")
        self.clear_btn.pack(side="left", padx=6)

    # ------------------------------------------------------------------ keyboard picture
    def _rrect(self, x1, y1, x2, y2, r=6, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
               x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.canvas.create_polygon(pts, smooth=True, **kw)

    def _draw_keyboard(self):
        c = self.canvas
        c.delete("all")
        self.key_items, self.key_w = {}, {}
        keys_, lw, lh = K.layout_for(self.cfg.get("layout", "full"))
        c.configure(width=int(lw * U + 2 * M), height=int(lh * U + 2 * M))
        for name, x, y, w, h, lab in keys_:
            x1, y1 = M + x * U + GAP, M + y * U + GAP
            x2, y2 = M + (x + w) * U - GAP, M + (y + h) * U - GAP
            off = name in K.UNBINDABLE
            tag = f"k_{name}"
            rect = self._rrect(x1, y1, x2, y2, fill=KEY_OFF if off else KEYC,
                               outline=KEY_EDGE, width=1, tags=(tag,))
            lab_id = c.create_text(x1 + 6, y1 + 5, text=lab, anchor="nw", fill="#555c69" if off else TEXT,
                                   font=FONT_S if len(lab) > 3 else ("Segoe UI Semibold", 9), tags=(tag,))
            bind_id = c.create_text((x1 + x2) / 2, y2 - 6, text="", anchor="s", fill=MUTED,
                                    font=("Segoe UI", 7), tags=(tag,))
            self.key_items[name] = (rect, lab_id, bind_id)
            self.key_w[name] = w
            if not off:
                c.tag_bind(tag, "<Button-1>", lambda e, n=name: (self._key_leave(), self.select_key(n)))
                c.tag_bind(tag, "<Enter>", lambda e, n=name: (c.configure(cursor="hand2"), self._key_enter(n)))
                c.tag_bind(tag, "<Leave>", lambda e: (c.configure(cursor=""), self._key_leave()))
            else:
                c.tag_bind(tag, "<Button-1>", lambda e, n=name: self._unbindable(n))
                c.tag_bind(tag, "<Enter>", lambda e, n=name: self._key_enter(n))
                c.tag_bind(tag, "<Leave>", lambda e: self._key_leave())

    def _key_enter(self, name):
        self._key_leave()
        self._key_tip_job = self.canvas.after(TIP_DELAY_MS, lambda: show_tip(self.canvas, self._key_tip(name)))

    def _key_leave(self):
        job = getattr(self, "_key_tip_job", None)
        if job:
            self.canvas.after_cancel(job)
            self._key_tip_job = None
        hide_tip()

    def _key_tip(self, name):
        if name == "Fn":
            return "Fn - handled inside the keyboard itself, so it can't be changed."
        if name == "Pause":
            return "Pause - left alone by KeyForge."
        prof = self.profile()
        b = prof["layers"][self.layer].get(name)
        where = "Shift layer" if self.layer == "shift" else "base layer"
        if b:
            return f"{name}  ({where})\n{self._long_desc(b)}\nClick to change it."
        base = prof["layers"]["base"].get(name)
        if self.layer == "shift" and base:
            return f"{name}  (Shift layer)\nNothing set here, so it uses its base binding: {self._long_desc(base)}\nClick to set one."
        return f"{name}  ({where})\nTypes normally. Click to change what it does."

    def _unbindable(self, name):
        why = {"Fn": "Fn is handled inside the keyboard's own chip - Windows never sees it.",
               "Pause": "Pause/Break sends an odd legacy code; KeyForge leaves it alone."}[name]
        self.select_key(None)
        self.key_sub.configure(text=why)

    def redraw_keys(self):
        prof = self.profile()
        layer = prof["layers"][self.layer]
        base = prof["layers"]["base"]
        for name, (rect, lab_id, bind_id) in self.key_items.items():
            if name in K.UNBINDABLE:
                continue
            b = layer.get(name)
            inherited = False
            if not b and self.layer == "shift" and base.get(name, {}).get("type") == "layer":
                b, inherited = base[name], True
            col = TYPE_COLOURS.get(b.get("type")) if b else None
            fill = PRESS if name in self.pressed else ("#203a35" if name == self.selected else KEYC)
            outline = ACCENT if name == self.selected else (col or KEY_EDGE)
            width = 3 if name == self.selected else (2 if col else 1)
            self.canvas.itemconfigure(rect, fill=fill, outline=outline, width=width)
            w = self.key_w.get(name, 1)
            short = " ".join(C.describe(b).split())[: max(4, int(w * 5))] if b else ""
            self.canvas.itemconfigure(bind_id, text=short,
                                      fill=(col if not inherited else MUTED) if col else MUTED)

    def flash_key(self, name, down):
        if name not in self.key_items:
            return
        if down:
            self.pressed.add(name)
        else:
            self.pressed.discard(name)
        rect = self.key_items[name][0]
        if name in self.pressed:
            self.canvas.itemconfigure(rect, fill=PRESS)
        else:
            self.canvas.itemconfigure(rect, fill="#203a35" if name == self.selected else KEYC)

    # ------------------------------------------------------------------ profiles
    def profile(self):
        return self.cfg["profiles"][self.profile_i]

    def refresh_profiles(self):
        self.prof_list.delete(0, "end")
        for i, p in enumerate(self.cfg["profiles"]):
            tag = "  (default)" if i == 0 else f"  ({len(p['apps'])} app{'s' if len(p['apps']) != 1 else ''})"
            if self.cfg.get("pinned_profile") == p["name"]:
                tag += "  ✓ active"
            self.prof_list.insert("end", p["name"] + tag)
        self.prof_list.selection_clear(0, "end")
        self.prof_list.selection_set(self.profile_i)
        self._refresh_profile_view()

    def _on_profile_pick(self):
        sel = self.prof_list.curselection()
        if sel and sel[0] != self.profile_i:
            self.profile_i = sel[0]
            self._refresh_profile_view()
            self.select_key(self.selected)

    def _refresh_profile_view(self):
        p = self.profile()
        is_default = self.profile_i == 0
        self.del_btn.configure(state="disabled" if is_default else "normal")
        self._refresh_pin()
        self.apps_list.delete(0, "end")
        if is_default:
            self.apps_title.configure(text="DEFAULT - used whenever no other profile's app is focused")
            for w in self.apps_row.winfo_children():
                w.configure(state="disabled")
        else:
            self.apps_title.configure(text="SWITCHES ON WHEN ONE OF THESE APPS IS FOCUSED")
            for w in self.apps_row.winfo_children():
                w.configure(state="normal")
            for a in p["apps"]:
                self.apps_list.insert("end", a)
        self.set_layer(self.layer)
        self._refresh_bind_tree()

    def _refresh_bind_tree(self):
        self.bind_tree.delete(*self.bind_tree.get_children())
        p = self.profile()
        order = {k: i for i, k in enumerate(K.SCANCODES)}
        for lay in ("base", "shift"):
            for name in sorted(p["layers"][lay], key=lambda n: order.get(n, 999)):
                b = p["layers"][lay][name]
                self.bind_tree.insert("", "end", iid=f"{lay}|{name}",
                                      values=(name, lay, self._long_desc(b)))

    def _long_desc(self, b):
        t = b.get("type")
        if t == "remap":
            return "Remap -> " + " + ".join(b.get("keys", []))
        if t == "macro":
            mode = dict(MACRO_MODES).get(b.get("mode", "once"), "")
            return f"Macro, {len(b.get('steps', []))} steps, {mode.lower()}"
        if t == "text":
            return "Type: " + b.get("text", "").replace("\n", " / ")
        if t == "launch":
            return "Launch: " + b.get("target", "") + ((" " + b["args"]) if b.get("args") else "")
        if t == "media":
            return "Media: " + winapi.MEDIA.get(b.get("action"), ("", "?"))[1]
        if t == "brightness":
            return "Brightness: " + dict(BRIGHTNESS_ACTIONS).get(b.get("action"), "?")
        if t == "layer":
            return "Hold for the Shift layer"
        if t == "disable":
            return "Disabled"
        return t

    def _on_bind_tree(self, _e):
        sel = self.bind_tree.selection()
        if not sel:
            return
        lay, name = sel[0].split("|", 1)
        if lay != self.layer:
            self.set_layer(lay)
        self.select_key(name)

    def _ask_name(self, title, prompt, initial="", current=None):
        """Ask for a profile name: trimmed, not blank, not already used. None = cancelled."""
        while True:
            name = simpledialog.askstring(title, prompt, initialvalue=initial, parent=self.root)
            if name is None:
                return None
            name = name.strip()
            taken = {p["name"].lower() for p in self.cfg["profiles"] if p["name"] != current}
            if not name:
                messagebox.showinfo(title, "The name can't be blank.", parent=self.root)
            elif name.lower() in taken:
                messagebox.showinfo(title, f"There's already a profile called \"{name}\".", parent=self.root)
            else:
                return name
            initial = name

    def new_profile(self):
        name = self._ask_name("New profile", "Profile name (e.g. the game's name):")
        if not name:
            return
        self.cfg["profiles"].append(C.new_profile(name))
        self.profile_i = len(self.cfg["profiles"]) - 1
        self.commit()
        self.refresh_profiles()

    def copy_profile(self):
        src = self.profile()
        name = self._ask_name("Copy profile", "Name for the copy:", initial=src["name"] + " copy")
        if not name:
            return
        p = C.snapshot(src)
        p["name"], p["apps"] = name, []
        self.cfg["profiles"].append(p)
        self.profile_i = len(self.cfg["profiles"]) - 1
        self.commit()
        self.refresh_profiles()

    def _refresh_pin(self):
        pinned = self.cfg.get("pinned_profile")
        if pinned and pinned == self.profile()["name"]:
            self.pin_btn.configure(text="✓ Set active  (click to undo)", bg="#24433c", fg=ACCENT, font=FONT)
        else:
            self.pin_btn.configure(text="Set as active", bg=PANEL2, fg=TEXT, font=FONT)

    def _pin_tip(self):
        pinned = self.cfg.get("pinned_profile")
        if pinned and pinned == self.profile()["name"]:
            return ("This profile is active no matter which app is focused. Click to go back to "
                    "switching automatically by app.")
        return ("Make this profile the active one right now, whatever app is focused. It stays "
                "active (even after a restart) until you click again or set another profile active.")

    def toggle_pin(self):
        name = self.profile()["name"]
        self.cfg["pinned_profile"] = None if self.cfg.get("pinned_profile") == name else name
        self.commit()
        self.refresh_profiles()

    def rename_profile(self):
        p = self.profile()
        name = self._ask_name("Rename profile", "New name:", initial=p["name"], current=p["name"])
        if name:
            if self.cfg.get("pinned_profile") == p["name"]:
                self.cfg["pinned_profile"] = name
            p["name"] = name
            self.commit()
            self.refresh_profiles()

    def delete_profile(self):
        if self.profile_i == 0:
            return
        p = self.profile()
        if not messagebox.askyesno("Delete profile", f"Delete the profile \"{p['name']}\" and all its bindings?",
                                   parent=self.root):
            return
        if self.cfg.get("pinned_profile") == p["name"]:
            self.cfg["pinned_profile"] = None
        del self.cfg["profiles"][self.profile_i]
        self.profile_i = 0
        self.commit()
        self.refresh_profiles()

    def add_running_app(self):
        menu = tk.Menu(self.root, tearoff=0, bg=PANEL2, fg=TEXT, activebackground=ACCENT,
                       activeforeground="#06110e")
        exes = winapi.running_exes()
        if not exes:
            menu.add_command(label="(no apps found)", state="disabled")
        for exe in exes[:60]:
            menu.add_command(label=exe, command=lambda x=exe: self._add_app(x))
        menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())

    def add_app_browse(self):
        path = filedialog.askopenfilename(title="Pick the game / app .exe", filetypes=[("Programs", "*.exe")],
                                          parent=self.root)
        if path:
            self._add_app(os.path.basename(path).lower())

    def _add_app(self, exe):
        p = self.profile()
        if exe not in p["apps"]:
            p["apps"].append(exe)
            self.commit()
            self.refresh_profiles()

    def remove_app(self):
        sel = self.apps_list.curselection()
        if sel:
            del self.profile()["apps"][sel[0]]
            self.commit()
            self.refresh_profiles()

    # ------------------------------------------------------------------ layers & key select
    def set_layer(self, lay):
        self.layer = lay
        for l, b in self.layer_btns.items():
            on = l == lay
            b.configure(bg=ACCENT if on else PANEL2, fg="#06110e" if on else TEXT,
                        activebackground=ACCENT if on else KEY_EDGE)
        self.layer_hint.configure(text="" if lay == "base" else
                                  "Active while you hold a key set to 'Shift layer'. Empty keys fall back to base.")
        self.redraw_keys()
        if self.selected:
            self.select_key(self.selected)

    def pick_by_press(self):
        if not self.engine.running:
            messagebox.showinfo("KeyForge", "The driver isn't running yet - click a key on the picture instead.",
                                parent=self.root)
            return
        self.capture_target = "select"
        self.engine.capture_next = True
        self.key_sub.configure(text="Press a key on your keyboard...")

    def _report_error(self, exc, val, tb):
        """Window errors go to keyforge.log (there's no console to print them to)."""
        import traceback
        from .engine import log
        log("window error:\n" + "".join(traceback.format_exception(exc, val, tb)))

    def cancel_capture(self):
        """Disarm any 'press a key' capture so it can't swallow a later keystroke."""
        self.engine.capture_next = False
        self.capture_target = None
        self.shortcut_capture = None

    def select_key(self, name):
        if self.recording:
            self.stop_recording()
        if self.capture_target in ("select", "remap"):
            self.cancel_capture()
        self.selected = name
        self.err_lbl.configure(text="")
        self.redraw_keys()
        if not name:
            self.key_title.configure(text="Pick a key")
            self.key_sub.configure(text="Click a key on the keyboard, or use 'Pick key by pressing it'.")
            self.action.configure(state="disabled")
            self._show_editor(None)
            self.save_btn.configure(state="disabled")
            self.clear_btn.configure(state="disabled")
            return
        self.action.configure(state="readonly")
        self.save_btn.configure(state="normal")
        self.clear_btn.configure(state="normal")
        lay_name = "Base layer" if self.layer == "base" else "Shift layer"
        self.key_title.configure(text=f"Key: {name}")
        self.key_sub.configure(text=f"{self.profile()['name']}  ·  {lay_name}")
        b = self.profile()["layers"][self.layer].get(name)
        t = b.get("type") if b else ""
        self.action.set(ACTION_LABEL.get(t, ACTION_LABEL[""]))
        self._show_editor(t, b)

    # ------------------------------------------------------------------ the editor
    def _clear_editor(self):
        for w in self.editor.winfo_children():
            w.destroy()

    def _show_editor(self, t, b=None):
        if self.recording:
            self.stop_recording()
        if self.capture_target == "remap":
            self.cancel_capture()
        self._clear_editor()
        self.err_lbl.configure(text="")
        self.cur_type = t
        b = b or {}
        e = self.editor
        if t is None:
            return
        if t == "":
            label(e, "This key types what it normally types.", muted=True, wraplength=350).pack(fill="x")
        elif t == "remap":
            label(e, "Send this key or combo instead (held while you hold the key):", muted=True,
                  wraplength=350).pack(fill="x")
            self.remap_var = tk.StringVar(value="+".join(b.get("keys", [])))
            self.remap_box = ttk.Combobox(e, values=K.TARGET_KEYS, textvariable=self.remap_var, font=FONT)
            self.remap_box.pack(fill="x", pady=6)
            tip(self.remap_box, "The key or combo to send, e.g. F13 or LCtrl+C. Type it or pick from the list.")
            btn(e, "Capture a key by pressing it", self._capture_remap, tip_text='Click this, then press the key you want this key to send.').pack(anchor="w")
            label(e, "Combos: join with +, e.g.  LCtrl+LShift+Esc\n"
                     "F13-F24 don't exist on the board, so they make clean binds for games and OBS.",
                  muted=True, font=FONT_S, wraplength=350).pack(fill="x", pady=(10, 0))
        elif t == "disable":
            label(e, "The key does nothing while this profile is active.", muted=True,
                  wraplength=350).pack(fill="x")
        elif t == "layer":
            label(e, "Hold this key and every key uses its Shift-layer binding instead "
                     "(like G-Shift). Switch to 'Shift layer' above to set those.", muted=True,
                  wraplength=350).pack(fill="x")
        elif t == "text":
            label(e, "Text to type when pressed:", muted=True).pack(fill="x")
            self.text_box = tk.Text(e, height=8, bg=PANEL2, fg=TEXT, insertbackground=TEXT, relief="flat",
                                    font=FONT, wrap="word")
            self.text_box.pack(fill="x", pady=6)
            tip(self.text_box, "This text is typed every time you press the key.")
            self.text_box.insert("1.0", b.get("text", ""))
            label(e, "Typed with Windows' text input, so any character works. (Admin windows won't accept it.)",
                  muted=True, font=FONT_S, wraplength=350).pack(fill="x")
        elif t == "launch":
            label(e, "Program, file, folder or web address:", muted=True).pack(fill="x")
            self.launch_var = tk.StringVar(value=b.get("target", ""))
            row = tk.Frame(e, bg=PANEL)
            row.pack(fill="x", pady=6)
            tip(tk.Entry(row, textvariable=self.launch_var, bg=PANEL2, fg=TEXT, insertbackground=TEXT,
                     relief="flat", font=FONT), "The program, file, folder or web address to open.").pack(side="left", fill="x", expand=True, ipady=4)
            btn(row, "Browse", self._browse_launch, tip_text='Find the program or file to open.').pack(side="left", padx=(6, 0))
            label(e, "Arguments (optional):", muted=True).pack(fill="x", pady=(6, 0))
            self.args_var = tk.StringVar(value=b.get("args", ""))
            tip(tk.Entry(e, textvariable=self.args_var, bg=PANEL2, fg=TEXT, insertbackground=TEXT,
                     relief="flat", font=FONT), "Extra command-line options for the program. Most people leave this blank.").pack(fill="x", pady=6, ipady=4)
        elif t == "media":
            label(e, "Media action:", muted=True).pack(fill="x")
            names = [v[1] for v in winapi.MEDIA.values()]
            self.media_box = ttk.Combobox(e, values=names, state="readonly", font=FONT)
            self.media_box.set(winapi.MEDIA.get(b.get("action", "play_pause"))[1])
            self.media_box.pack(fill="x", pady=6)
            tip(self.media_box, "Which media key to send.")
        elif t == "brightness":
            label(e, "What this key does to your screens' real brightness:", muted=True, wraplength=350).pack(fill="x")
            self.bright_box = ttk.Combobox(e, values=[a[1] for a in BRIGHTNESS_ACTIONS], state="readonly", font=FONT)
            self.bright_box.set(dict(BRIGHTNESS_ACTIONS).get(b.get("action", "toggle")))
            self.bright_box.pack(fill="x", pady=6)
            tip(self.bright_box, "Dimmer/Brighter keep stepping while you hold the key.")
        elif t == "macro":
            self._macro_editor(b)

    def _macro_editor(self, b):
        e = self.editor
        self.macro_steps = [dict(s) for s in b.get("steps", [])]
        top = tk.Frame(e, bg=PANEL)
        top.pack(fill="x")
        self.rec_btn = btn(top, "● Record", self.toggle_recording, tip_text='Record the keys you type into this macro. Click again to stop.')
        self.rec_btn.configure(fg=DANGER)
        self.rec_btn.pack(side="left")
        self.rec_delays = tk.BooleanVar(value=True)
        tip(ttk.Checkbutton(top, text="Record timing", variable=self.rec_delays),
            "On: keep the real gaps between your key presses. Off: play the keys back to back.").pack(side="left", padx=8)

        frame = tk.Frame(e, bg=PANEL)
        frame.pack(fill="both", expand=True, pady=6)
        self.step_tree = ttk.Treeview(frame, columns=("n", "what", "val"), show="headings", height=11)
        for col, w, txt in (("n", 34, "#"), ("what", 80, "STEP"), ("val", 200, "VALUE")):
            self.step_tree.heading(col, text=txt, anchor="w")
            self.step_tree.column(col, width=w, anchor="w", stretch=(col == "val"))
        self.step_tree.pack(side="left", fill="both", expand=True)
        tip(self.step_tree, "The macro's steps, played top to bottom. Double-click a step to edit it.")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.step_tree.yview)
        sb.pack(side="right", fill="y")
        self.step_tree.configure(yscrollcommand=sb.set)
        self.step_tree.bind("<Double-1>", lambda ev: self.edit_step())

        row = tk.Frame(e, bg=PANEL)
        row.pack(fill="x")
        btn(row, "Add", self.add_step, tip_text='Add a step after the selected one: tap, press, release, wait or type text.').pack(side="left")
        btn(row, "Edit", self.edit_step, tip_text='Edit the selected step. (You can also double-click it.)').pack(side="left", padx=4)
        btn(row, "Remove", self.remove_step, tip_text='Delete the selected step.').pack(side="left")
        btn(row, "▲", lambda: self.move_step(-1), tip_text='Move the selected step up.').pack(side="left", padx=(4, 0))
        btn(row, "▼", lambda: self.move_step(1), tip_text='Move the selected step down.').pack(side="left", padx=4)
        btn(row, "Clear all", self.clear_steps, danger=True, tip_text='Delete every step in this macro.').pack(side="right")

        row2 = tk.Frame(e, bg=PANEL)
        row2.pack(fill="x", pady=(10, 0))
        label(row2, "When pressed:", muted=True).pack(side="left")
        self.mode_box = ttk.Combobox(row2, values=[m[1] for m in MACRO_MODES], state="readonly", width=22, font=FONT)
        self.mode_box.set(dict(MACRO_MODES)[b.get("mode", "once")])
        self.mode_box.pack(side="left", padx=6)
        tip(self.mode_box, "Play once: one run per press.\nRepeat while held: loops until you let go.\n"
                           "Toggle repeat: press to start looping, press again to stop.")
        row3 = tk.Frame(e, bg=PANEL)
        row3.pack(fill="x", pady=(6, 0))
        label(row3, "Gap between repeats (ms):", muted=True).pack(side="left")
        self.loop_var = tk.StringVar(value=str(b.get("loop_delay_ms", 30)))
        tip(ttk.Spinbox(row3, from_=1, to=60000, textvariable=self.loop_var, width=8, font=FONT),
            "The pause between loops when the macro repeats, in milliseconds.").pack(side="left", padx=6)
        self._refresh_steps()

    def _refresh_steps(self, extra=None):
        t = self.step_tree
        t.delete(*t.get_children())
        for i, s in enumerate(self.macro_steps + (extra or [])):
            what, val = step_text(s)
            t.insert("", "end", iid=str(i), values=(i + 1, what, val))
        if extra:
            t.see(str(len(self.macro_steps) + len(extra) - 1))

    def _sel_step(self):
        sel = self.step_tree.selection()
        return int(sel[0]) if sel and int(sel[0]) < len(self.macro_steps) else None

    def add_step(self):
        d = StepDialog(self.root)
        self.root.wait_window(d)
        if d.result:
            i = self._sel_step()
            pos = len(self.macro_steps) if i is None else i + 1
            self.macro_steps.insert(pos, d.result)
            self._refresh_steps()
            self.step_tree.selection_set(str(pos))

    def edit_step(self):
        i = self._sel_step()
        if i is None:
            return
        d = StepDialog(self.root, self.macro_steps[i])
        self.root.wait_window(d)
        if d.result:
            self.macro_steps[i] = d.result
            self._refresh_steps()
            self.step_tree.selection_set(str(i))

    def remove_step(self):
        i = self._sel_step()
        if i is not None:
            del self.macro_steps[i]
            self._refresh_steps()

    def move_step(self, d):
        i = self._sel_step()
        if i is None or not (0 <= i + d < len(self.macro_steps)):
            return
        s = self.macro_steps
        s[i], s[i + d] = s[i + d], s[i]
        self._refresh_steps()
        self.step_tree.selection_set(str(i + d))

    def clear_steps(self):
        if self.macro_steps and messagebox.askyesno("Clear macro", "Remove every step?", parent=self.root):
            self.macro_steps = []
            self._refresh_steps()

    def toggle_recording(self):
        if self.recording:
            self.stop_recording()
            return
        if not self.engine.running:
            messagebox.showinfo("KeyForge", "Recording needs the driver running. Reboot once after installing "
                                "Interception, or add steps by hand with 'Add'.", parent=self.root)
            return
        self.recording = True
        self.rec_live = []
        self.engine.start_recording(with_delays=self.rec_delays.get())
        self.rec_btn.configure(text="■ Stop recording", bg="#3a1f25")
        self.err_lbl.configure(text="Recording - type on your keyboard. Keys don't reach other apps "
                                    "while recording. Click Stop when done.", fg=ACCENT)

    def stop_recording(self):
        if not self.recording:
            return
        self.recording = False
        steps = self.engine.stop_recording()
        self.macro_steps += steps
        self.rec_live = []
        try:
            self.rec_btn.configure(text="● Record", bg=PANEL2)
            self._refresh_steps()
            self.err_lbl.configure(text=f"Recorded {len(steps)} steps. Save binding to keep them.", fg=ACCENT)
        except tk.TclError:
            pass

    def _capture_remap(self):
        if not self.engine.running:
            messagebox.showinfo("KeyForge", "The driver isn't running yet - pick the key from the list.",
                                parent=self.root)
            return
        self.capture_target = "remap"
        self.engine.capture_next = True
        self.err_lbl.configure(text="Press the key to send...", fg=ACCENT)

    def _browse_launch(self):
        path = filedialog.askopenfilename(title="Pick a program or file", parent=self.root)
        if path:
            self.launch_var.set(os.path.normpath(path))

    def _build_binding(self):
        t = LABEL_ACTION[self.action.get()]
        if t == "":
            return None
        if t == "remap":
            return {"type": "remap", "keys": K.parse_combo(self.remap_var.get())}
        if t in ("disable", "layer"):
            return {"type": t}
        if t == "text":
            text = self.text_box.get("1.0", "end-1c")
            if not text:
                raise ValueError("Type some text first.")
            return {"type": "text", "text": text}
        if t == "launch":
            target = self.launch_var.get().strip()
            if not target:
                raise ValueError("Pick something to launch.")
            return {"type": "launch", "target": target, "args": self.args_var.get().strip()}
        if t == "media":
            rev = {v[1]: k for k, v in winapi.MEDIA.items()}
            return {"type": "media", "action": rev[self.media_box.get()]}
        if t == "brightness":
            return {"type": "brightness", "action": {v: k for k, v in BRIGHTNESS_ACTIONS}[self.bright_box.get()]}
        if t == "macro":
            if self.recording:
                self.stop_recording()
            if not self.macro_steps:
                raise ValueError("The macro has no steps - record some or add them.")
            try:
                gap = max(1, int(self.loop_var.get()))
            except ValueError:
                raise ValueError("Gap between repeats must be a number of ms.")
            mode = {v: k for k, v in MACRO_MODES}[self.mode_box.get()]
            return {"type": "macro", "steps": [dict(st) for st in self.macro_steps], "mode": mode,
                    "loop_delay_ms": gap}
        raise ValueError("Unknown action")

    def save_binding(self):
        if not self.selected:
            return
        try:
            b = self._build_binding()
        except ValueError as ex:
            self.err_lbl.configure(text=str(ex), fg=DANGER)
            return
        layer = self.profile()["layers"][self.layer]
        if b is None:
            layer.pop(self.selected, None)
        else:
            layer[self.selected] = b
        self.commit()
        self.redraw_keys()
        self._refresh_bind_tree()
        self.err_lbl.configure(text="Saved." if b else "Key reset to normal.", fg=ACCENT)

    def clear_binding(self):
        if not self.selected:
            return
        self.profile()["layers"][self.layer].pop(self.selected, None)
        self.commit()
        self.select_key(self.selected)
        self._refresh_bind_tree()
        self.err_lbl.configure(text="Key reset to normal.", fg=ACCENT)

    # ------------------------------------------------------------------ settings
    def _layout_changed(self):
        rev = {v: k for k, v in C.LAYOUTS}
        self.cfg["layout"] = rev[self.layout_box.get()]
        self.commit()
        self._draw_keyboard()
        self.redraw_keys()

    # ------------------------------------------------------------------ keyboards
    def _lookup_names(self):
        """Ask Windows for keyboard names in the background (it takes a few seconds)."""
        threading.Thread(target=lambda: self.events.put(("names", D.windows_names())), daemon=True).start()

    def known_keyboards(self):
        """{key: (name, plugged_in)} - connected keyboards first, then remembered chosen ones."""
        out = {}
        for k, g in D.group(self.devs, self.names).items():
            out[k] = (g["name"], True)
        for k in self.cfg.get("keyboards") or []:
            if k not in out:
                out[k] = (self.names.get(k) or D.fallback_name(k), False)
        return out

    def refresh_keyboard_summary(self):
        chosen = self.cfg.get("keyboards") or []
        kbs = self.known_keyboards()
        if not chosen:
            text, head = "Changing: every keyboard", "All keyboards"
        else:
            names = [kbs.get(k, (D.fallback_name(k), False)) for k in chosen]
            text = "Changing: " + ", ".join(n + ("" if on else " (not plugged in)") for n, on in names)
            head = names[0][0] if len(names) == 1 else f"{len(names)} keyboards"
        self.kb_lbl.configure(text=text)
        self.sub_lbl.configure(text="  " + head)
        n = len(D.group(self.devs))
        self.dev_lbl.configure(text=f"{n} keyboard{'s' if n != 1 else ''} plugged in." if self.devs else "")

    def _settings_changed(self):
        self.cfg["panic_hotkey"] = bool(self.panic.get())
        self.commit()

    def _autostart_on(self):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                winreg.QueryValueEx(k, "KeyForge")
            return True
        except OSError:
            return False

    def _autostart_changed(self):
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if self.autostart.get():
                if getattr(sys, "frozen", False):     # KeyForge.exe
                    cmd = f'"{sys.executable}" --tray'
                else:
                    pyw = sys.executable.replace("python.exe", "pythonw.exe")
                    cmd = f'"{pyw}" "{os.path.join(C.APP_DIR, "KeyForge.pyw")}" --tray'
                winreg.SetValueEx(k, "KeyForge", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, "KeyForge")
                except OSError:
                    pass

    def commit(self):
        self.engine.set_config(self.cfg)      # the engine always gets the change, even if the disk write fails
        try:
            C.save(self.cfg)
        except OSError as ex:
            from .engine import log
            log(f"saving profiles.json failed: {ex}")
            messagebox.showerror("KeyForge", f"Couldn't save your settings to profiles.json:\n{ex}\n\n"
                                 "They're active now but will be lost when KeyForge closes.", parent=self.root)

    # ------------------------------------------------------------------ engine events
    def _poll(self):
        try:
            for _ in range(500):
                ev = self.events.get_nowait()
                self._on_event(ev)
        except queue.Empty:
            pass
        try:
            while True:
                t = self.tray_events.get_nowait()
                if t == "show":
                    self.show()
                elif t == "bypass":
                    self.toggle_bypass()
                elif t == "unlock":
                    self.unlock_by_mouse()
                elif t == "bright_normal" and self.brightness:
                    self.brightness.act("normal")
                elif t == "quit":
                    self.quit()
                    return
        except queue.Empty:
            pass
        if not self.quitting:
            self.root.after(30, self._poll)

    def _on_event(self, ev):
        kind = ev[0]
        if kind == "status":
            text, ok = ev[1], ev[2]
            if not ok and "Driver not available" in text:
                from .interception import _service_running
                text = ("Driver installed - reboot to switch it on" if _service_running()
                        else "Interception driver not installed")
            self.status_lbl.configure(text=text, fg=TEXT if ok else MUTED)
            self.status_dot.configure(fg=ACCENT if ok else DANGER)
        elif kind == "key":
            name, down, matched = ev[1], ev[2], ev[3]
            if matched:
                self.flash_key(name, down)
            if down and self.kb_dialog is not None and len(ev) > 4:
                self.kb_dialog.typing(self.dev_keys.get(ev[4]))
        elif kind == "profile":
            pinned = self.cfg.get("pinned_profile") == ev[2]
            self.active_lbl.configure(text=f"Active: {ev[2]}" + ("  (set by hand)" if pinned else ""))
        elif kind == "foreground":
            self.fg_lbl.configure(text=f"Focused app: {ev[1]}")
        elif kind == "bypass":
            on = ev[1]
            self.bypass_btn.configure(text="BYPASS ON" if on else "Bypass: off",
                                      bg="#3a1f25" if on else PANEL2, fg=DANGER if on else TEXT)
        elif kind == "devices":
            self.devs = list(ev[1])
            self.dev_keys = {d: D.key_of(h) for d, h, _m in self.devs}
            new = {k for k in self.dev_keys.values() if k not in self.names} - self._names_asked
            if new:   # a keyboard we haven't named yet (e.g. just plugged in)
                self._names_asked |= new
                self._lookup_names()
            self.refresh_keyboard_summary()
        elif kind == "locked":
            self._show_banner(ev[1])
        elif kind == "osd":
            self._osd(ev[1])
        elif kind == "brightness":
            pass
        elif kind == "names":
            self.names.update(ev[1])
            saved = self.cfg.setdefault("keyboard_names", {})
            fresh = {k: self.names[k] for k in (self.cfg.get("keyboards") or [])
                     if k in self.names and saved.get(k) != self.names[k]}
            if fresh:   # remember chosen keyboards' names for next start / when unplugged
                saved.update(fresh)
                self.commit()
            self.refresh_keyboard_summary()
        elif kind == "record":
            if self.recording:
                self.rec_live.append(ev[1])
                try:
                    self._refresh_steps(extra=self.rec_live)
                except tk.TclError:
                    pass
        elif kind == "capture":
            name = ev[1]
            target, self.capture_target = self.capture_target, None
            if target == "select":
                self.root.after(10, lambda: self.select_key(name) if name not in K.UNBINDABLE else None)
            elif target == "shortcut" and self.shortcut_capture is not None:
                try:
                    self.shortcut_capture.captured(name, ev[2] if len(ev) > 2 else [])
                except tk.TclError:
                    pass
            elif target == "remap":
                try:
                    self.remap_var.set(name)
                    self.err_lbl.configure(text=f"Captured {name}. Save binding to keep it.", fg=ACCENT)
                except (tk.TclError, AttributeError):
                    pass

    def _poll_show_flag(self):
        if os.path.exists(SHOW_FLAG):
            try:
                os.remove(SHOW_FLAG)
            except OSError:
                pass
            self.show()
        if not self.quitting:
            self.root.after(500, self._poll_show_flag)

    # ------------------------------------------------------------------ window
    # ------------------------------------------------------------------ keyboard lock
    def _lock_setting_changed(self):
        self.cfg["lock"] = {"enabled": bool(self.lock_var.get()), "key": "ScrollLock"}
        self.commit()
        if not self.lock_var.get() and self.engine.locked:
            self.engine.set_locked(False)

    @staticmethod
    def _scroll_led():
        try:
            import ctypes
            return bool(ctypes.windll.user32.GetKeyState(0x91) & 1)
        except Exception:
            return False

    def _sync_lock_led(self):
        """Once at start-up, a Scroll Lock light that's already on means locked (like the old
        AutoHotkey tool). After that KeyForge's own Scroll Lock handling is in charge - it never
        unlocks on its own. This loop also keeps the banner up through sleep / the lock screen."""
        if not self.quitting:
            if not self._led_synced and self.engine.running:
                self._led_synced = True
                if (self.cfg.get("lock") or {}).get("enabled") and self._scroll_led():
                    self.engine.set_locked(True)
            if self.engine.locked and self.banner is not None:
                try:   # sleep / the lock screen can hide it - keep it up and on top
                    self.banner.deiconify()
                    self.banner.attributes("-topmost", True)
                    self.banner.lift()
                except tk.TclError:
                    pass
            self.root.after(500, self._sync_lock_led)

    def unlock_by_mouse(self):
        if self._scroll_led():
            self.engine.tap_key("ScrollLock")     # put the light out too, or it would re-lock
        self.engine.set_locked(False)

    def _show_banner(self, on):
        if not on:
            if self.banner is not None:
                self.banner.destroy()
                self.banner = None
            return
        if self.banner is not None:
            return
        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg="#c0392b")
        tk.Label(w, text="KEYBOARD LOCKED", bg="#c0392b", fg="white", font=("Segoe UI", 18, "bold"),
                 padx=26).pack(pady=(14, 0))
        tk.Label(w, text="Press Scroll Lock to unlock", bg="#c0392b", fg="white", font=("Segoe UI", 11),
                 padx=26).pack(pady=(0, 14))
        w.update_idletasks()
        x = (w.winfo_screenwidth() - w.winfo_reqwidth()) // 2
        w.geometry(f"+{x}+24")
        self.banner = w

    def _osd(self, text):
        if self.osd_win is not None:
            try:
                self.osd_win.destroy()
            except tk.TclError:
                pass
        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg="#2a2f39")
        tk.Label(w, text=text, bg="#2a2f39", fg=TEXT, font=("Segoe UI Semibold", 12), padx=16, pady=8).pack()
        w.update_idletasks()
        w.geometry(f"+{(w.winfo_screenwidth() - w.winfo_reqwidth()) // 2}+90")
        self.osd_win = w
        w.after(900, lambda: (w.destroy(), setattr(self, "osd_win", None) if self.osd_win is w else None))

    def open_brightness(self):
        if self.brightness is None:
            messagebox.showinfo("KeyForge", "Brightness control isn't available.", parent=self.root)
            return
        self._single(BrightnessDialog)

    def _single(self, cls):
        """Open a dialog, or bring the already-open one forward (two copies would fight)."""
        w = self._dialogs.get(cls)
        if w is not None and w.winfo_exists():
            w.deiconify()
            w.lift()
            w.focus_force()
            return w
        w = cls(self)
        self._dialogs[cls] = w
        return w

    def uninstall(self):
        script = os.path.join(C.APP_DIR, "Uninstall.bat")
        if not os.path.exists(script):
            messagebox.showerror("KeyForge", f"Uninstall.bat is missing from {C.APP_DIR}.", parent=self.root)
            return
        if not messagebox.askyesno(
                "Uninstall KeyForge",
                "Uninstall KeyForge from this PC?\n\nA window will open to finish it: KeyForge quits, your screens go "
                "back to normal brightness, 'Start with Windows' and the desktop shortcut are removed, and it asks "
                "whether to remove the keyboard driver too.\n\nYour bindings (profiles.json) are kept.",
                icon="warning", parent=self.root):
            return
        import subprocess
        subprocess.Popen(["cmd", "/c", "start", "Uninstall KeyForge", script], cwd=C.APP_DIR)
        self.quit()

    def toggle_bypass(self):
        self.engine.set_bypass(not self.engine.bypass)

    def hide(self):
        if self.recording:
            self.stop_recording()
        self.cancel_capture()
        self.root.withdraw()

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def quit(self):
        self.quitting = True
        if self.recording:
            self.stop_recording()
        self.root.destroy()
