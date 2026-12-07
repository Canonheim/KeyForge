"""After the reboot: proves the Interception driver works. Lists keyboards, then shows
10 seconds of keystrokes (passing every one straight through, nothing changed).

    python driver_check.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from keyforge import keys as K, devices as D  # noqa: E402
from keyforge.interception import Interception, KEY_UP, KEY_E0, KEY_E1  # noqa: E402

ic = Interception()
print("Driver open. Keyboard devices:")
for dev in range(1, 11):
    hw = ic.hardware_id(dev)
    if hw:
        print(f"  {dev}: {hw}   [{D.key_of(hw)}]")
print("\nType on any keyboard for 10 seconds (keys work normally)...")
ic.capture_keyboards(True)
end = time.time() + 10
try:
    while time.time() < end:
        dev = ic.wait(100)
        if dev <= 0:
            continue
        s = ic.receive(dev)
        if not s:
            continue
        ic.send(dev, *s)
        code, state, _ = s
        name = "Pause/E1" if state & KEY_E1 else K.name_of(code, state & KEY_E0)
        print(f"  dev {dev}  {name or hex(code):<10} {'up' if state & KEY_UP else 'down'}")
finally:
    ic.close()
print("Done.")
