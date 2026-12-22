"""Settings and log files (one JSON file, easy to export)."""
import json, os, time

DIR = os.path.join(os.environ.get("APPDATA", "."), "PowerNap")
SETTINGS_FILE = os.path.join(DIR, "settings.json")
LOG_FILE = os.path.join(DIR, "log.txt")

# key: (default, min, max, label, unit)
SPEC = {
    "saver_min": (10, 1, 120, "אחרי כמה דקות בלי שימוש לחיסכון (כיבוי מסך)", "דקות"),
    "sleep_min": (20, 1, 240, "אחרי כמה דקות בלי שימוש לשינה", "דקות"),
    "hibernate_hours": (3, 1, 24, "אחרי כמה שעות בשינה להיברנייט", "שעות"),
    "input_grace_sec": (30, 5, 600, "נגיעה במקלדת/עכבר נחשבת שימוש עד", "שניות"),
    "cpu_pct": (25, 5, 100, "עומס מעבד שנחשב שימוש", "%"),
    "net_kbps": (500, 50, 100000, "רשת (הורדה/העלאה) שנחשבת שימוש", "KB/ש׳"),
    "poll_sec": (5, 1, 60, "כל כמה שניות לבדוק", "שניות"),
    "proc_cpu_pct": (10, 1, 100, "תוכנה מהרשימה נחשבת פעילה מעל עומס מעבד של", "%"),
    "task_end_min": (3, 1, 30, "שינה אחרי שמשימה נגמרת (אם לא ליד המחשב)", "דקות"),
    "nap_warn_sec": (60, 10, 300, "אזהרה לפני שינה", "שניות"),
    "cpu_low_min": (5, 1, 60, "חשמל המעבד: עומס נמוך כמה דקות לפני הפעלה", "דקות"),
    "eco_min": (5, 1, 60, "מצב יעילות: תוכנה בלי פעילות כמה דקות", "דקות"),
    "refresh_hold_sec": (30, 5, 300, "קצב רענון: כמה זמן להישאר בחלון לפני הורדה", "שניות"),
    "gpu_low_pct": (10, 1, 50, "כרטיס מסך: עומס נמוך מ-", "%"),
    "gpu_low_min": (5, 1, 60, "כרטיס מסך: כמה דקות רצופות לפני כיבוי", "דקות"),
    "idle_w": (50, 10, 500, "הערכה: הספק המחשב כשהוא ער ולא בשימוש", "וואט"),
    "sleep_w": (2, 0, 50, "הערכה: הספק בשינה", "וואט"),
    "monitor_w": (25, 0, 200, "הערכה: הספק המסך כשהוא דלוק", "וואט"),
    "lights_min": (5, 1, 60, "כיבוי תאורה: כמה דקות לא ליד המחשב", "דקות"),
    "bt_min": (5, 1, 60, "כיבוי Bluetooth: כמה דקות בלי התקן מחובר", "דקות"),
    "price_agorot": (65, 1, 500, "מחיר חשמל לקוט״ש", "אגורות"),
}
DEFAULTS = {k: v[0] for k, v in SPEC.items()}
DEFAULTS.update(
    mode="balanced", dry_run=True, blocked=[], script_rules={}, custom_catalog=[],
    src_aw=True, src_stt=True, src_cpu=True, src_net=True, src_win=True, f_task_end=True, f_wake=True, f_waste=True,
    f_cpu=False, f_refresh=False, f_eco=False, f_wifi=False, gpu_off=False,
    f_lights=True, f_bt=False, f_usb=False, f_disk=False, profiles={}, active_profile="", schedule=[], rules=[],
    notify_nap=True, notify_script=True, notify_actions=False, seen_scripts=[],
    refresh_rules={}, refresh_default_hz=60, eco_list=[], gpu_apps=[], waste_ignore=[])
# on/off features shown in the "more savings" tab: key -> (label, effect on performance)
FEATURES = {
    "f_task_end": ("שינה כשמשימה נגמרת (עם אזהרה וביטול)", "אין"),
    "f_wake": ("דוח מי מעיר את המחשב", "אין"),
    "f_waste": ("דוח מי מבזבז חשמל כשאני לא ליד המחשב", "אין"),
    "f_cpu": ("חשמל המעבד: הגבלה וביטול טורבו כשהעומס נמוך", "ניכרת: כמה שניות עד חזרה לכוח מלא"),
    "f_refresh": ("קצב רענון המסך לפי התוכנה בחזית", "קטנה: הבהוב קצר בהחלפה"),
    "f_eco": ("מצב יעילות לתוכנות שלא בשימוש", "אין"),
    "f_wifi": ("כיבוי Wi-Fi כשיש כבל רשת", "אין (דורש הרשאת מנהל)"),
    "f_lights": ("כיבוי תאורה כשאני לא ליד המחשב (דורש OpenRGB)", "אין"),
    "f_bt": ("כיבוי Bluetooth כשאין התקן מחובר", "אין (דורש הרשאת מנהל)"),
    "f_usb": ("הרדמת התקני USB שלא בשימוש", "ניכרת: השהיה בגישה הראשונה, עלול לנתק התקנים"),
    "f_disk": ("הרדמת דיסק קשיח (רק HDD)", "ניכרת: השהיה בגישה הראשונה"),
    "gpu_off": ("כיבוי כרטיס מסך נפרד בסרק", "ניכרת: דורש כרטיס נפרד והרשאת מנהל"),
}
MODE_SCALE = {"max_saving": 0.5, "balanced": 1.0, "performance": 3.0}


TYPES = {k: type(v) for k, v in DEFAULTS.items()}


def load():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return {**DEFAULTS, **json.load(f)}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save(s):
    os.makedirs(DIR, exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)


def write_log(text):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}"
    os.makedirs(DIR, exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    return line


def read_log(n=300):
    try:
        with open(LOG_FILE, encoding="utf-8") as f:
            return f.read().splitlines()[-n:]
    except OSError:
        return []


PROFILE_KEYS = [k for k in DEFAULTS if k in SPEC or k.startswith("f_") or k in ("mode", "gpu_off", "blocked")]
