import json, os, time
from . import settings

FILE = os.path.join(settings.DIR, "stats.json")


def _load():
    try:
        return json.load(open(FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def add(key, seconds):
    """key like r_sleep (real) or d_saver (simulated, measure-only mode)."""
    d = _load(); day = d.setdefault(time.strftime("%Y-%m-%d"), {})
    day[key] = day.get(key, 0) + seconds
    os.makedirs(settings.DIR, exist_ok=True)
    json.dump(d, open(FILE, "w", encoding="utf-8"))


def report(cfg):
    out = []
    for day, v in sorted(_load().items())[-30:]:
        row = {"day": day}
        for kind in ("r", "d"):
            sl = v.get(f"{kind}_sleep", 0) + v.get(f"{kind}_hibernate", 0); sv = v.get(f"{kind}_saver", 0)
            kwh = (sl * (cfg["idle_w"] - cfg["sleep_w"]) + sv * cfg["monitor_w"]) / 3.6e6
            row[kind] = dict(sleep_h=sl / 3600, saver_h=sv / 3600, kwh=kwh, money=kwh * cfg["price_agorot"] / 100)
        out.append(row)
    return out
