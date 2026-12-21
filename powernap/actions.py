"""Everything that changes Windows lives here, with a backup of the original values."""
import ctypes, json, os, re, subprocess, sys
from . import settings

NOWIN = 0x08000000
BACKUP = os.path.join(settings.DIR, "windows_backup.json")


def run(args, timeout=30):
    return subprocess.run(args, capture_output=True, text=True, errors="replace",
                          timeout=timeout, creationflags=NOWIN).stdout


def is_admin():
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def screen_off():
    ctypes.windll.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)


def sleep():  # blocks until the PC wakes. Hibernate=False means real sleep
    ctypes.windll.powrprof.SetSuspendState(0, 0, 0)


def hibernate():
    run(["shutdown", "/h"])


def sleep_support():
    return run(["powercfg", "/a"]).split("not available")[0].strip()


def hibernate_on():
    return "Hibernate" in run(["powercfg", "/a"]).split("not available")[0]


def _load():
    try:
        return json.load(open(BACKUP, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(b):
    os.makedirs(settings.DIR, exist_ok=True)
    json.dump(b, open(BACKUP, "w", encoding="utf-8"))


def get_idx(sub, name):
    out = run(["powercfg", "/query", "SCHEME_CURRENT", sub, name])
    m = re.search(r"AC Power Setting Index:\s*0x([0-9a-f]+)", out), re.search(r"DC Power Setting Index:\s*0x([0-9a-f]+)", out)
    return [int(x.group(1), 16) if x else None for x in m]


def set_power(sub, name, val):
    """Set a Windows power value on AC and battery, saving the original the first time."""
    b = _load(); key = f"{sub}/{name}"
    if key not in b:
        b[key] = get_idx(sub, name); _save(b)
    for flag in ("/setacvalueindex", "/setdcvalueindex"):
        run(["powercfg", flag, "SCHEME_CURRENT", sub, name, str(val)])
    run(["powercfg", "/setactive", "SCHEME_CURRENT"])


def restore_power():
    b = _load()
    for key, (ac, dc) in b.items():
        sub, name = key.split("/")
        for flag, v in (("/setacvalueindex", ac), ("/setdcvalueindex", dc)):
            if v is not None:
                run(["powercfg", flag, "SCHEME_CURRENT", sub, name, str(v)])
    run(["powercfg", "/setactive", "SCHEME_CURRENT"])
    _save({}); return bool(b)


def restore_key(sub, name):
    b = _load(); ac, dc = b.pop(f"{sub}/{name}", (None, None))
    for flag, v in (("/setacvalueindex", ac), ("/setdcvalueindex", dc)):
        if v is not None:
            run(["powercfg", flag, "SCHEME_CURRENT", sub, name, str(v)])
    run(["powercfg", "/setactive", "SCHEME_CURRENT"]); _save(b)


def launch_cmd():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    main = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "main.py"))
    return f'"{sys.executable.replace("python.exe", "pythonw.exe")}" "{main}"'


def autostart_on():
    return "PowerNap" in run(["schtasks", "/query", "/tn", "PowerNap"])


def set_autostart(on):
    if not on:
        run(["schtasks", "/delete", "/tn", "PowerNap", "/f"]); return "בוטל"
    for lvl in (["/rl", "highest"], []):  # highest needs admin; fall back to normal
        run(["schtasks", "/create", "/tn", "PowerNap", "/sc", "onlogon", "/f", *lvl, "/tr", launch_cmd()])
        if autostart_on():
            return "הוגדר בהרשאה גבוהה" if lvl else "הוגדר בהרשאה רגילה (ללא מנהל חלק מהתכונות לא יעבדו)"
    return "נכשל"
