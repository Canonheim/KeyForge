# KeyForge

A kernel-level key remapping and macro tool for **any keyboard**, in the vein of G HUB. It's built from scratch on the Interception driver.

## Install on a new PC
1. Install **Python 3.10+** from [python.org](https://www.python.org/downloads/), ticking "Add python.exe to PATH". KeyForge needs nothing else; it uses only Python's built-in modules.
2. Download this repo (Code, then Download ZIP, or `git clone https://github.com/Canonheim/KeyForge`) to a folder you'll keep.
3. Double-click **Setup.bat**. It installs the Interception driver (click Yes on the admin prompt) and puts a KeyForge shortcut on the desktop.
4. **Reboot once**, so the driver switches on. Then open KeyForge from the desktop shortcut.
5. Optional: in Settings, turn on "Start with Windows".

Your bindings live in `profiles.json`, which isn't in the repo. To carry them over, copy that file into the new PC's KeyForge folder. Screen brightness re-learns each monitor's "normal" on first run.

## KeyForge.exe
`build.ps1` builds **KeyForge.exe**, plus an `_internal` folder with Python built in, into this folder. Run `python -m pip install pyinstaller` first. Task Manager then shows the app as "KeyForge" with its icon instead of "Python", and a PC with the exe doesn't need Python at all. Setup.bat, Start KeyForge.bat and "Start with Windows" use the exe whenever it's there. The exe isn't committed (it's about 24 MB); build it, or copy the exe plus `_internal` from another PC. Quit KeyForge before rebuilding.

## Uninstall
Click **Uninstall KeyForge...** in Settings, or double-click **Uninstall.bat**. It does the following:
- quits KeyForge
- puts every screen back to normal brightness
- removes "Start with Windows" and the desktop shortcut
- asks whether to remove the Interception driver too (admin prompt, then reboot)

The KeyForge folder, with your bindings in `profiles.json`, is left for you to delete. `Uninstall.bat -DryRun` shows what it would do without changing anything, and `-KeepDriver` leaves the driver installed.

## How it works
- The **Interception** driver (oblitum, v1.0.1, signed) is a filter that sits under Windows' keyboard class driver.
- KeyForge reads every keystroke from it before Windows does. It applies the active profile to the keyboards you chose and leaves the rest untouched. Remapped keys and macro keys are sent back in as hardware input, so games see them as real keypresses.
- Mice are never filtered. If KeyForge ever hangs, the mouse still works and you can quit it from the tray.

## Use
- Open it from the **KeyForge** desktop shortcut (or `Start KeyForge.bat`). Closing the window hides it to the tray. Right-click the tray icon to quit.
- Click a key on the picture, or use "Pick key by pressing it". Choose an action, then **Save binding**. Hover over anything for a tip.
- The actions are: remap to a key or combo (F13-F24 included), macro (record or build by hand; play once, repeat while held, or toggle), type text, launch an app/file/URL, media control, Shift layer (hold-to-switch, like G-Shift), and disable.
- **Keyboards:** Settings, then **Choose keyboards...**. Pick "Every keyboard", or tick only the ones KeyForge should change. Press a key and its row lights up, so you can tell them apart. Keyboards are matched by USB vendor/product ID, so all of a keyboard's interfaces count as one. Bluetooth and laptop keyboards work too.
- **Picture:** full size, tenkeyless, or 60%. This only changes the drawing; every key works either way.
- **Profiles:** "Default" is used unless a profile's app (by exe name) is focused, and it switches automatically. **Set as active** pins a profile regardless of app; click it again to undo.
- **Keyboard lock (cat guard):** with "Scroll Lock locks the keyboard" on, pressing Scroll Lock blocks every key on **every** keyboard except Scroll Lock itself. A red banner shows while it's locked. The mouse keeps working, and the tray icon has "Unlock keyboard". If the Scroll Lock light is already on when KeyForge starts, it starts locked.
- **Shortcuts:** key combos like Ctrl+Alt+Down that work in every profile. Modifiers count from either side. Set them under Settings, then **Shortcuts...**.
- **Screen brightness:** sets your monitors' real backlight over DDC/CI, so it covers Chrome and games and never shows in captures. Each screen goes to a percentage of its own "normal". Default shortcuts are **Ctrl+Alt+Down** (dimmer, 10% steps; one more at 10% gives minimum, every screen at 1), **Ctrl+Alt+Up** (brighter) and **Ctrl+Alt+0** (toggle dim/normal). Settings, then **Brightness...**, has presets and "Re-capture normal". State is kept in `brightness.json`. It needs monitors with DDC/CI, which most desktop monitors have (sometimes behind an on/off setting in the monitor's menu). Laptop built-in screens don't support it, so there the brightness shortcuts do nothing. Quitting KeyForge leaves the screens at their current level; the tray item "Screen brightness: back to normal" restores them.
- **Ctrl+Alt+F12** toggles BYPASS on the chosen keyboards, which makes every key normal and releases anything KeyForge was holding.
- "Start with Windows" adds `HKCU\...\Run\KeyForge`, which starts it hidden in the tray.

## Files
- `profiles.json`: profiles, bindings, chosen keyboards, and the picture setting (written atomically; safe to back up or hand-edit)
- `brightness.json`: brightness level and each screen's normal
- `keyforge.log`: engine start/stop and any errors (a key that errors is forwarded unchanged)
- `driver/`: interception.dll, the installer, and the LGPL licence (free for non-commercial use)
- `driver_check.py`: lists the keyboards the driver sees and echoes 10 s of keystrokes
- `tests/`: engine tests with a fake driver (`python -m unittest discover -s tests`); `build.ps1` runs them and won't build if any fail
- `profiles.json.broken`: if `profiles.json` was ever unreadable (a bad hand edit), the bad copy is kept here and KeyForge starts with fresh settings

## Limits
- **Fn**, and dedicated gaming keys (G1-G6, wheels), are handled inside the keyboard or sent through the maker's own channel, so Windows never sees them as keys and they can't be bound. Some media buttons are the same. **Pause** is left alone.
- Gaming mice and receivers can appear in the keyboard list because they have keyboard parts. Leave them unticked.
- Some anti-cheats flag Interception (Vanguard/Valorant for sure, sometimes EAC/FACEIT). Use bypass or quit KeyForge for those games. The driver itself stays installed.
- Typed text and media keys go through Windows' SendInput, so admin-elevated windows ignore them. Remaps and macros work everywhere.
- Interception has a known slot leak: plugging and unplugging keyboards many times without a reboot can stop new keyboards working until you restart.
- Uninstall the driver: run `driver\install-interception.exe /uninstall` from an admin prompt, then reboot.
