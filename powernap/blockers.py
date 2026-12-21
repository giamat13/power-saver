"""What counts as 'in use': program catalog, scripts by path, presence sources, Windows requests."""
import json, os, re, time, urllib.request, winreg
from datetime import datetime, timezone
import psutil
from . import actions, settings

HERE = os.path.dirname(__file__)
PY = {"python.exe", "pythonw.exe", "py.exe", "python3.exe"}
_cache = {}


def catalog(cfg):
    return json.load(open(os.path.join(HERE, "catalog.json"), encoding="utf-8")) + cfg["custom_catalog"]


def installed_names():
    names = set()
    for hive, path in [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                       (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                       (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]:
        try:
            k = winreg.OpenKey(hive, path)
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    names.add(winreg.QueryValueEx(winreg.OpenKey(k, winreg.EnumKey(k, i)), "DisplayName")[0].lower())
                except OSError:
                    pass
        except OSError:
            pass
    return names


def norm(p):
    return os.path.normpath(p).lower().rstrip("\\")


def script_key(p):
    """Script path (or working folder for python -m) from a python command line."""
    cmd = p.info["cmdline"] or []
    if not cmd or os.path.basename(cmd[0]).lower() not in PY:
        return None
    args, cwd = cmd[1:], p.info.get("cwd") or ""
    for i, a in enumerate(args):
        if a == "-m":
            return norm(cwd) + "\\" if cwd else None
        if a == "-c":
            return None
        if a.lower().endswith(".py"):
            return norm(a if os.path.isabs(a) else os.path.join(cwd, a))
    return None


def rule_for(path, rules):
    """The most specific rule wins (longest matching folder/file)."""
    best = None
    for k, r in rules.items():
        k = norm(k)
        if (path == k or path.startswith(k + "\\") or path.rstrip("\\") == k) and (best is None or len(k) > len(best[0])):
            best = (k, r)
    return best[1] if best else None


class Scanner:
    def __init__(self):
        self.procs = {}  # pid -> Process, kept so cpu_percent works between calls

    def _cpu(self, pids):
        t = 0.0
        for pid in pids:
            try:
                p = self.procs.get(pid) or self.procs.setdefault(pid, psutil.Process(pid))
                t += p.cpu_percent(None)
            except psutil.Error:
                self.procs.pop(pid, None)
        return t

    def scan(self, cfg):
        """Returns (reasons, info). info feeds the UI: running catalog items and scripts."""
        me = os.getpid(); infos, kids = {}, {}
        for p in psutil.process_iter(["pid", "ppid", "name", "cmdline", "cwd", "exe"]):
            infos[p.pid] = p
            kids.setdefault(p.info["ppid"], []).append(p.pid)

        def tree(roots):
            seen, todo = set(), list(roots)
            while todo:
                x = todo.pop()
                if x not in seen:
                    seen.add(x); todo += kids.get(x, [])
            return seen

        reasons, running, trees, blk = [], {}, {}, []
        for e in catalog(cfg):
            roots = []
            for pid, p in infos.items():
                nm = (p.info["name"] or "").lower()
                cl = " ".join(p.info["cmdline"] or []).lower()
                ex = (p.info["exe"] or "").lower()
                if nm in e.get("procs", []) or any(c.lower() in cl for c in e.get("cmd", [])) \
                        or any(c in ex for c in e.get("path", [])):
                    roots.append(pid)
            if not roots:
                continue
            tp = tree(roots); trees[e["id"]] = tp; cpu = self._cpu(tp)
            running[e["id"]] = round(cpu, 1)
            if e["id"] in cfg["blocked"] and (e["rule"] == "open" or cpu > cfg["proc_cpu_pct"]):
                reasons.append(e["name"]); blk.append(e["id"])
        scripts = {}
        for pid, p in infos.items():
            k = script_key(p) if pid != me else None
            if k and "power-saver" not in k:
                scripts.setdefault(k, []).append(pid)
        script_info = []
        for k, pids in scripts.items():
            r = rule_for(k, cfg["script_rules"]); cpu = self._cpu(tree(pids))
            script_info.append(dict(path=k, rule=r, cpu=round(cpu, 1), pids=pids))
            if r and r.get("block") and (r.get("when") == "open" or cpu > cfg["proc_cpu_pct"]):
                reasons.append("סקריפט " + os.path.basename(k.rstrip("\\")) or k)
        # drop dead processes from the cache
        for pid in [x for x in self.procs if x not in infos]:
            self.procs.pop(pid)
        return reasons, dict(running=running, scripts=script_info, blocking=blk), trees, infos


def _cached(key, ttl, fn):
    t, v = _cache.get(key, (0, None))
    if time.time() - t > ttl:
        v = fn(); _cache[key] = (time.time(), v)
    return v


def _aw():
    try:
        base = "http://localhost:5600/api/0/buckets/"
        b = json.load(urllib.request.urlopen(base, timeout=1))
        k = next(x for x in b if x.startswith("aw-watcher-afk"))
        ev = json.load(urllib.request.urlopen(base + k + "/events?limit=1", timeout=1))[0]
        end = datetime.fromisoformat(ev["timestamp"].replace("Z", "+00:00")).timestamp() + ev["duration"]
        return ev["data"]["status"] == "not-afk" and time.time() - end < 180
    except Exception:
        return None  # not running: ignored, never blocks sleep


def _stt():
    d = os.path.join(os.environ.get("APPDATA", ""), "screen-time-track")
    try:
        pid = json.load(open(os.path.join(d, "running.flag")))["pid"]
        if not psutil.pid_exists(pid):
            return None
        # shortcut: the data file only changes while it counts active time (read-only check)
        return time.time() - os.path.getmtime(os.path.join(d, "screen-time-data.json")) < 180
    except Exception:
        return None


def presence(cfg):
    """(reasons, availability). Only fresh data counts; missing sources are ignored."""
    aw = _cached("aw", 15, _aw); st = _cached("stt", 15, _stt); r = []
    if cfg["src_aw"] and aw:
        r.append("ActivityWatch")
    if cfg["src_stt"] and st:
        r.append("screen-time-track")
    return r, dict(aw=aw is not None, stt=st is not None)


def _requests():
    out = actions.run(["powercfg", "/requests"])
    if "administrator" in out.lower():
        return None
    found = []
    for sec in re.split(r"\n(?=[A-Z]+:)", out):
        head = sec.split(":")[0]
        if head not in ("DISPLAY", "SYSTEM", "EXECUTION"):
            continue
        for line in sec.splitlines()[1:]:
            line = line.strip()
            if line and line != "None." and (not line.startswith("[DRIVER]") or "audio" in line.lower()):
                found.append(line)
    return found


def windows_requests():
    """Programs asking Windows to stay awake (also catches audio). Needs admin; else None."""
    return _cached("req", 15, _requests)
