"""Discrete graphics card: detect, measure, turn off/on. NOT tested on real hardware yet (no card installed)."""
import json
from . import actions


def find():
    out = actions.run(["powershell", "-NoProfile", "-Command",
                       "Get-CimInstance Win32_VideoController | Select Name,PNPDeviceID,CurrentHorizontalResolution | ConvertTo-Json"])
    try:
        d = json.loads(out); d = d if isinstance(d, list) else [d]
    except ValueError:
        return None
    for g in d:
        n = (g.get("Name") or "").lower()
        if any(x in n for x in ("nvidia", "geforce", "radeon rx", "arc a")):
            # a card with a live resolution is driving a screen: turning it off would blank it
            return dict(name=g["Name"], id=g["PNPDeviceID"], drives_screen=bool(g.get("CurrentHorizontalResolution")))
    return None


def util():
    try:
        return float(actions.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"]).split()[0])
    except (IndexError, ValueError, OSError):
        return None


def set_enabled(dev_id, on):
    actions.run(["pnputil", "/enable-device" if on else "/disable-device", dev_id])
