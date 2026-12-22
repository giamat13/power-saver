"""The engine: the only part that decides. With dry_run on it only measures and logs."""
import ctypes, threading, time
import psutil
from . import actions, blockers, extras, settings, stats


class _LII(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def idle_seconds():
    lii = _LII(ctypes.sizeof(_LII), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii))
    return ((ctypes.windll.kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF) / 1000


class Engine(threading.Thread):
    def __init__(self, cfg, on_log, notify=lambda t: None):
        super().__init__(daemon=True)
        self.base, self.cfg, self.on_log, self.notify = cfg, dict(cfg), on_log, notify
        self._names = set(); self._quiet = 0.0; self._rule_prev = set(); self._profile = None
        self.level = "active"
        self.pause_until = 0.0
        self.status = {}
        self.info = {}
        self._stop = threading.Event()
        self.scanner = blockers.Scanner()
        self.extras = extras.Extras(self)
        self._last_active = self._t0 = self._last_tick = time.time()
        self._net = psutil.net_io_counters(); self._net_t = time.time()
        self._was_blocking = False; self._task_pending = False; self._warned = False
        self._applied_hib = None

    def say(self, kind, text):
        if self.cfg.get("notify_" + kind):
            self.notify(text)

    @staticmethod
    def _in_window(start, end, now):
        """True if the local time is inside start-end (may cross midnight). Empty = always."""
        if not start or not end:
            return True
        lt = time.localtime(now); m = lt.tm_hour * 60 + lt.tm_min
        h = lambda t: int(t[:2]) * 60 + int(t[3:5])
        a, b = h(start), h(end)
        return a <= m < b if a <= b else m >= a or m < b

    def _schedule_profile(self, now):
        b = self.base; wd = time.localtime(now).tm_wday  # Monday = 0
        for sc in b["schedule"]:
            if sc.get("on", True) and (not sc.get("days") or wd in sc["days"]) \
                    and self._in_window(sc.get("start"), sc.get("end"), now) \
                    and (not sc.get("app") or sc["app"].lower() in self._names):
                return sc["profile"]
        return b["active_profile"]

    def _rules(self, now):
        """Evaluate the sentence rules. Returns (reasons, profile override, actions that just became true)."""
        reasons, prof, fire, cur = [], None, [], set()
        for r in self.base["rules"]:
            if not r.get("on", True) or not self._in_window(r.get("start"), r.get("end"), now):
                continue
            ok = self._quiet >= r.get("n", 30) * 60 if r.get("cond") == "idle" else r.get("app", "").lower() in self._names
            if not ok:
                continue
            cur.add(r["id"]); then = r.get("then")
            if then == "no_sleep":
                reasons.append("כלל: " + r.get("name", "אל תרדם"))
            elif then == "profile":
                prof = r.get("profile")
            elif then == "gpu_on":
                self.extras.gpu_manual_rule = True
            elif r["id"] not in self._rule_prev:
                fire.append((then, r.get("name", then)))
        self._rule_prev = cur
        if not any(r.get("then") == "gpu_on" and r["id"] in cur for r in self.base["rules"]):
            self.extras.gpu_manual_rule = False
        return reasons, prof, fire

    def log(self, text):
        self.on_log(settings.write_log(text))

    def pause(self, seconds):
        self.pause_until = time.time() + seconds if seconds else 0.0
        self.log(f"הושהה ל-{int(seconds // 60)} דקות" if seconds else "ההשהיה בוטלה")

    def cancel_nap(self):
        self._last_active = time.time(); self._task_pending = False; self._warned = False
        self.log("השינה בוטלה")

    def stop(self):
        self._stop.set()

    def _net_kbps(self):
        now, n = time.time(), psutil.net_io_counters()
        kb = (n.bytes_recv + n.bytes_sent - self._net.bytes_recv - self._net.bytes_sent) / 1024
        rate = kb / max(now - self._net_t, 0.1)
        self._net, self._net_t = n, now
        return rate

    def apply_hibernate_timer(self):
        """Windows itself moves from sleep to hibernate after N hours."""
        h = self.cfg["hibernate_hours"] * 3600
        if not self.cfg["dry_run"] and self._applied_hib != h:
            actions.set_power("SUB_SLEEP", "HIBERNATEIDLE", h); self._applied_hib = h
            self.log(f"הוגדר ב-Windows: היברנייט אחרי {self.cfg['hibernate_hours']} שעות בשינה")

    def run(self):
        self.log("PowerNap הופעל " + ("(מצב מדידה בלבד, שום דבר לא משתנה במחשב)" if self.cfg["dry_run"] else "(מצב אמיתי)"))
        while not self._stop.wait(self.cfg["poll_sec"]):
            try:
                self._tick()
            except Exception as x:
                self.log(f"שגיאה במנוע: {x}")

    def _tick(self):
        now = time.time()
        rule_reasons, rule_prof, fire = self._rules(now)
        prof = rule_prof or self._schedule_profile(now)
        if prof != self._profile:
            self._profile = prof; self.log("פרופיל פעיל: " + (prof or "ברירת מחדל"))
        self.cfg = c = {**self.base, **self.base["profiles"].get(prof, {})}
        dt, self._last_tick = now - self._last_tick, now
        if dt > max(60, c["poll_sec"] * 6):  # the PC was asleep: count it and start fresh
            if not c["dry_run"]:
                stats.add("r_sleep", dt)
                w = extras.wake_info()["last"].replace("\n", " ")[:200]
                self.log(f"המחשב התעורר אחרי {dt / 60:.0f} דקות. {w}")
            self._last_active = now; self.level = "active"; return
        cpu, net, idle = psutil.cpu_percent(), self._net_kbps(), idle_seconds()
        reasons = []
        if idle < c["input_grace_sec"]:
            reasons.append("מקלדת/עכבר")
        if c["src_cpu"] and cpu > c["cpu_pct"]:
            reasons.append(f"מעבד {cpu:.0f}%")
        if c["src_net"] and net > c["net_kbps"]:
            reasons.append(f"רשת {net:.0f}KB/ש׳")
        block, self.info, trees, infos = self.scanner.scan(c)
        self._names = {(i.info["name"] or "").lower() for i in infos.values()}
        new = [x["path"] for x in self.info["scripts"] if x["rule"] is None and x["path"] not in c["seen_scripts"]]
        if new:
            self.base["seen_scripts"] += new; settings.save(self.base)
            self.say("script", "סקריפט חדש רץ: " + new[0].rstrip("\\").split("\\")[-1] + ". לחסום שינה בגללו? פתח את PowerNap.")
        pres, avail = blockers.presence(c)
        req = blockers.windows_requests()
        self.info.update(avail=avail, requests=req, admin=actions.is_admin())
        present = bool(pres) or idle < c["input_grace_sec"]
        reasons += rule_reasons + ["תוכנה: " + b for b in block] + ["נוכחות: " + p for p in pres] + ["Windows: " + r for r in (req or []) if c["src_win"]]
        blocking = bool(block)
        # a task that blocked sleep just ended while I am away -> short countdown to sleep
        if self._was_blocking and not blocking and not present and not pres:
            self._task_pending = c["f_task_end"]
        if idle < c["input_grace_sec"] or pres:
            self._task_pending = False
        self._was_blocking = blocking
        if reasons:
            self._last_active = now
        quiet = self._quiet = now - self._last_active
        scale = settings.MODE_SCALE.get(c["mode"], 1.0)
        t_saver = c["saver_min"] * 60 * scale
        t_sleep = t_saver + c["sleep_min"] * 60 * scale
        if self._task_pending:
            t_sleep = min(t_sleep, c["task_end_min"] * 60)
            t_saver = min(t_saver, t_sleep)
        t_hib = t_sleep + c["hibernate_hours"] * 3600
        paused = now < self.pause_until
        want = "active"
        if not paused:
            want = ("hibernate" if quiet >= t_hib else "sleep" if quiet >= t_sleep
                    else "saver" if quiet >= t_saver else "active")
        nap_in = t_sleep - quiet if not paused and not reasons else None
        if nap_in is not None and nap_in <= c["nap_warn_sec"] and not self._warned and want != "sleep":
            self._warned = True; self.say("nap", f"המחשב יירדם בעוד {int(max(nap_in, 0))} שניות. נגיעה במקלדת מבטלת.")
        if not reasons or nap_in is None:
            pass
        if reasons:
            self._warned = False
        self.status = dict(level="paused" if paused else want, cpu=cpu, net=net, idle=idle, quiet=quiet,
                           reasons=reasons, stages=[t_saver, t_sleep, t_hib], nap_in=nap_in if nap_in is not None and nap_in <= c["nap_warn_sec"] else None,
                           dry=c["dry_run"], task_pending=self._task_pending)
        if want != "active" and not paused:
            stats.add(("d_" if c["dry_run"] else "r_") + want, dt)
        if want != self.level:
            mins = int(quiet // 60)
            msgs = {"saver": f"{'היה ' if c['dry_run'] else ''}מכבה את המסך כי אין פעילות {mins} דקות",
                    "sleep": f"{'היה ' if c['dry_run'] else ''}מעביר לשינה כי אין פעילות {mins} דקות",
                    "hibernate": f"{'היה ' if c['dry_run'] else ''}מעביר להיברנייט כי אין פעילות {mins} דקות",
                    "active": "חזר למצב רגיל בגלל: " + (", ".join(reasons) or "השהיה")}
            self.log(msgs[want]); self.level = want
            if not c["dry_run"] and not paused:
                if want == "saver":
                    actions.screen_off()
                elif want == "sleep":
                    self.apply_hibernate_timer(); self._last_tick = time.time(); actions.sleep()
        for then, name in fire:
            if paused or then not in ("sleep", "hibernate", "screen_off"):
                continue
            self.log(("היה מבצע" if c["dry_run"] else "מבצע") + f" לפי כלל '{name}': {then}")
            if not c["dry_run"]:
                self.say("actions", f"PowerNap: {name}")
                if then == "screen_off":
                    actions.screen_off()
                elif then == "hibernate":
                    actions.hibernate()
                else:
                    self._last_tick = time.time(); actions.sleep()
        self.extras.tick(dict(cpu=cpu, idle=idle, quiet=quiet, blocking=blocking, present=present or bool(pres),
                              infos=infos, trees=trees, blockers_by={i: True for i in self.info.get("blocking", [])}))

    def undo_all(self):
        """Give back every Windows setting PowerNap changed."""
        self.extras.restore_all(); r = actions.restore_power(); self._applied_hib = None
        self.log("בוטלו כל השינויים בהגדרות Windows" if r else "לא היו שינויים לבטל")
