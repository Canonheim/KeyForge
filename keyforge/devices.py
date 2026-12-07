"""Which physical keyboard a device belongs to, and what it's called.

Interception gives each keyboard *interface* a hardware id, e.g.
    HID\\VID_2516&PID_003B&REV_1202&MI_00
    HID\\VID_2516&PID_003B&REV_1202&MI_02&Col03      (same keyboard, second interface)
    HID\\{00001124-...}_VID&0002046d_PID&b35b        (Bluetooth)
    ACPI\\PNP0303                                     (laptop / PS-2 keyboard)
A keyboard's "key" groups those: "VID_2516&PID_003B", or the bare id when there's no VID/PID.
"""
import re
import subprocess

_VIDPID = re.compile(r"VID[_&](?:0002)?([0-9A-F]{4})[^\\]*?PID[_&]([0-9A-F]{4})", re.I)

VENDORS = {
    "046D": "Logitech", "2516": "Cooler Master", "1B1C": "Corsair", "1532": "Razer",
    "0951": "HyperX", "03F0": "HyperX / HP", "1038": "SteelSeries", "3434": "Keychron",
    "05AC": "Apple", "045E": "Microsoft", "320F": "Glorious", "1E7D": "ROCCAT",
    "0B05": "ASUS", "04F2": "Chicony", "413C": "Dell", "17EF": "Lenovo", "24AE": "Rapoo",
    "04D9": "Generic", "258A": "Generic", "0C45": "Generic", "1A2C": "Generic",
}

GENERIC_NAMES = {
    "usb input device", "usb composite device", "hid keyboard device", "hid-compliant device",
    "hid-compliant consumer control device", "hid-compliant vendor-defined device",
    "hid-compliant system controller", "usb receiver", "",
}


def key_of(hwid):
    """Group id for a keyboard interface's hardware id."""
    m = _VIDPID.search(hwid or "")
    if m:
        return f"VID_{m.group(1).upper()}&PID_{m.group(2).upper()}"
    return (hwid or "").upper()


def fallback_name(key):
    m = re.match(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", key)
    if m:
        vendor = VENDORS.get(m.group(1), "")
        vendor = "" if vendor == "Generic" else vendor
        return f"{vendor + ' ' if vendor else ''}keyboard ({m.group(1)}:{m.group(2)})"
    if "PNP03" in key or key.startswith("ACPI"):
        return "Built-in keyboard (laptop / PS-2)"
    return key or "Unknown keyboard"


def windows_names(timeout=30):
    """{key: friendly name} for connected USB devices, read from Windows (takes a few seconds)."""
    ps = (
        "Get-PnpDevice -PresentOnly | ? { $_.InstanceId -match "
        "'^[A-Z]+\\\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4}\\\\' } | % { "
        "$d=(Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName DEVPKEY_Device_BusReportedDeviceDesc "
        "-EA SilentlyContinue).Data; \"$($_.InstanceId)`t$d`t$($_.FriendlyName)\" }"
    )
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=timeout, creationflags=0x08000000).stdout  # CREATE_NO_WINDOW
    except Exception:
        return {}
    names = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        inst, bus, friendly = parts[0], parts[1].strip(), parts[2].strip()
        k = key_of(inst)
        best = friendly if friendly.lower() not in GENERIC_NAMES else (bus if bus.lower() not in GENERIC_NAMES else "")
        if best and k not in names:
            names[k] = best
    return names


def group(devs, names=None):
    """[(dev, hwid, matched)] -> {key: {"name", "devs": [...], "matched": bool}} in first-seen order."""
    names = names or {}
    out = {}
    for dev, hw, matched in devs:
        k = key_of(hw)
        g = out.setdefault(k, {"name": names.get(k) or fallback_name(k), "devs": [], "matched": matched})
        g["devs"].append(dev)
        g["matched"] = g["matched"] or matched
    return out
