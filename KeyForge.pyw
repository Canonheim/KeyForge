"""KeyForge - kernel-level key remapping and macros for any keyboard (Interception driver).

Run:  pythonw KeyForge.pyw          (window)
      pythonw KeyForge.pyw --tray   (start hidden in the tray, used by 'Start with Windows')
      KeyForge.exe --restore-brightness   (screens back to normal, then exit; used by Uninstall)
"""
import os
import queue
import sys
import traceback

if getattr(sys, "frozen", False):          # running as KeyForge.exe
    HERE = os.path.dirname(os.path.abspath(sys.executable))
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from keyforge import config as C, winapi  # noqa: E402
from keyforge.engine import Engine, log  # noqa: E402
from keyforge.interception import Interception  # noqa: E402


def restore_brightness():
    """--restore-brightness: put every screen back to its normal level, then exit (used by Uninstall)."""
    from keyforge.brightness import Brightness
    b = Brightness(None)
    if not b.state.get("baseline"):
        return 0                      # brightness was never used on this PC
    b.state["scale"], b.state["min_mode"] = 100, False
    b._save()
    return 0 if b.apply() else 1


def main():
    if "--restore-brightness" in sys.argv:
        sys.exit(restore_brightness())
    if not winapi.claim_single_instance():
        # already running (maybe hidden in the tray): ask it to show itself
        open(os.path.join(HERE, ".show_request"), "w").close()
        return

    try:  # crisp text on high-DPI screens
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    import tkinter as tk
    from keyforge.gui import App
    from keyforge.tray import TrayIcon

    cfg = C.load()
    events = queue.Queue()
    tray_events = queue.Queue()
    from keyforge.brightness import Brightness
    brightness = Brightness(events)
    brightness.start()
    engine = Engine(cfg, backend_factory=Interception, events=events)
    engine.brightness = brightness
    engine.start()
    tray = TrayIcon(tray_events, icon_path=os.path.join(HERE, "assets", "keyforge.ico"),
                    tip="KeyForge", bypass_state=lambda: engine.bypass, locked_state=lambda: engine.locked)
    tray.start()
    try:
        root = tk.Tk()
        App(root, cfg, engine, events, tray_events, brightness=brightness)
        if "--tray" in sys.argv:
            root.withdraw()
        root.mainloop()
    except Exception:
        log("gui crashed:\n" + traceback.format_exc())
        raise
    finally:
        engine.stop()
        tray.stop()
        brightness.stop()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        # no console under pythonw / the exe: log it and say so instead of silently not opening
        log("KeyForge failed to start:\n" + traceback.format_exc())
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, "KeyForge couldn't start. The details are in keyforge.log "
                                             "in the KeyForge folder.", "KeyForge", 0x10)
        except Exception:
            pass
