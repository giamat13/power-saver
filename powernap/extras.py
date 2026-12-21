"""Optional extra savings. Every one is off by default and respects measure-only mode."""
import collections, ctypes, os, time
import psutil
from ctypes import wintypes as w
from . import actions, blockers, gpu, settings


class DEVMODE(ctypes.Structure):
    _fields_ = [("n", w.WCHAR * 32), ("spec", w.WORD), ("drv", w.WORD), ("size", w.WORD), ("extra", w.WORD),
                ("fields", w.DWORD), ("pos", w.LONG * 2), ("orient", w.DWORD), ("fixed", w.DWORD),
                ("color", ctypes.c_short), ("duplex", ctypes.c_short), ("yres", ctypes.c_short),
                ("tt", ctypes.c_short), ("collate", ctypes.c_short), ("form", w.WCHAR * 32), ("log", w.WORD),
                ("bpp", w.DWORD), ("w", w.DWORD), ("h", w.DWORD), ("flags", w.DWORD), ("freq", w.DWORD),
                ("rest", w.DWORD * 8)]


class _PT(ctypes.Structure):
    _fields_ = [("Version", w.ULONG), ("ControlMask", w.ULONG), ("StateMask", w.ULONG)]


def foreground_pid():
    pid = w.DWORD(); ctypes.windll.user32.GetWindowThreadProcessId(ctypes.windll.user32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value


def set_eco(pid, on):
    h = ctypes.windll.kernel32.OpenProcess(0x0200 | 0x1000, False, pid)  # set info | query limited
    if not h:
        return
    st = _PT(1, 1, 1 if on else 0)
    ctypes.windll.kernel32.SetProcessInformation(h, 4, ctypes.byref(st), ctypes.sizeof(st))
    ctypes.windll.kernel32.CloseHandle(h)
    try:
        psutil.Process(pid).nice(psutil.IDLE_PRIORITY_CLASS if on else psutil.NORMAL_PRIORITY_CLASS)
    except psutil.Error:
        pass


def refresh_rates():
    dm = DEVMODE(); dm.size = ctypes.sizeof(DEVMODE)
    ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(dm))
    cur, rates, i = dm, set(), 0
    m = DEVMODE(); m.size = ctypes.sizeof(DEVMODE)
    while ctypes.windll.user32.EnumDisplaySettingsW(None, i, ctypes.byref(m)):
        if (m.w, m.h, m.bpp) == (cur.w, cur.h, cur.bpp):
            rates.add(m.freq)
        i += 1
    return cur, sorted(rates)


def set_refresh(hz):
    dm, rates = refresh_rates()
    if hz not in rates:
        hz = min(rates, key=lambda r: abs(r - hz))
    if dm.freq == hz:
        return dm.freq
    dm.freq = hz; dm.fields = 0x400000
    ctypes.windll.user32.ChangeDisplaySettingsExW(None, ctypes.byref(dm), None, 0, None)
    return hz


class Extras:
    def __init__(self, eng):
        self.e = eng
        self.cpu_low_since = None; self.cpu_applied = False
        self.recent_fg = collections.deque(); self.last_hz_change = 0; self.hz_original = None
        self.eco_quiet = {}; self.eco_on = set()
        self.wifi_off = None; self.wifi_warned = False
        self.gpu_low_since = None; self.gpu_dev = None; self.gpu_disabled = False; self.gpu_manual = False; self.gpu_manual_rule = False
        self.waste = collections.Counter(); self._dry_seen = {}
        self.lights_off = False; self.bt_since = None; self.bt_off = None; self.bt_checked = 0; self.bt_state = None
        self.usb_on = False; self.disk_on = False

    def act(self, what, fn):
        """Run fn for real, or just log it in measure-only mode."""
        if self.e.cfg["dry_run"]:
            if time.time() - self._dry_seen.get(what, 0) > 1800:  # same line at most every 30 min
                self._dry_seen[what] = time.time(); self.e.log("היה " + what)
            return False
        self.e.log(what); fn(); return True

    def tick(self, ctx):
        for f in (self.cpu_power, self.refresh, self.eco, self.wifi, self.gpu, self.wastes, self.lights, self.bluetooth, self.usb_disk):
            try:
                f(ctx)
            except Exception as x:  # one broken feature must never stop the engine
                self.e.log(f"שגיאה ב-{f.__name__}: {x}")

    # --- CPU power: lower the cap and turn off turbo while the load is low
    def cpu_power(self, ctx):
        c = self.e.cfg
        if not c["f_cpu"]:
            return self.cpu_restore()
        low = ctx["cpu"] < c["cpu_pct"] / 2 and not ctx["blocking"]
        if low and not self.cpu_applied:
            self.cpu_low_since = self.cpu_low_since or time.time()
            if time.time() - self.cpu_low_since >= c["cpu_low_min"] * 60:
                def go():
                    actions.set_power("SUB_PROCESSOR", "PROCTHROTTLEMAX", 60)
                    actions.set_power("SUB_PROCESSOR", "PERFBOOSTMODE", 0)
                if self.act("הגביל את המעבד ל-60% וכיבה טורבו כי העומס נמוך", go):
                    self.cpu_applied = True
        elif not low:
            self.cpu_low_since = None; self.cpu_restore()

    def cpu_restore(self):
        if self.cpu_applied:
            self.cpu_applied = False; self.e.log("החזיר את הגדרות המעבד")
            actions.restore_key("SUB_PROCESSOR", "PROCTHROTTLEMAX"); actions.restore_key("SUB_PROCESSOR", "PERFBOOSTMODE")

    # --- refresh rate: highest rule among recently used windows, switching at most once a minute
    def refresh(self, ctx):
        c = self.e.cfg
        if not c["f_refresh"] or c["dry_run"] and not c["refresh_rules"]:
            return
        now = time.time()
        try:
            name = psutil.Process(foreground_pid()).name().lower()
        except psutil.Error:
            return
        self.recent_fg.append((now, name))
        while self.recent_fg and now - self.recent_fg[0][0] > c["refresh_hold_sec"]:
            self.recent_fg.popleft()
        want = max([c["refresh_rules"].get(n, c["refresh_default_hz"]) for _, n in self.recent_fg] or [c["refresh_default_hz"]])
        cur, rates = refresh_rates()
        if not rates or now - self.last_hz_change < 60:
            return
        want = min(rates, key=lambda r: abs(r - want))
        if want != cur.freq:
            self.hz_original = self.hz_original or cur.freq
            self.last_hz_change = now
            self.act(f"שינה קצב רענון ל-{want}Hz (חלון: {name})", lambda: set_refresh(want))

    # --- efficiency mode for idle background programs
    def eco(self, ctx):
        c, now = self.e.cfg, time.time()
        if not c["f_eco"]:
            return self.eco_restore()
        fg = foreground_pid(); infos = ctx["infos"]
        for item in c["eco_list"]:
            pids = ctx["trees"].get(item) or {p for p, i in infos.items() if (i.info["name"] or "").lower() == item.lower()}
            if not pids:
                continue
            busy = fg in pids or ctx["blockers_by"].get(item) or self.e.scanner._cpu(pids) > 2
            if busy:
                self.eco_quiet.pop(item, None)
                if item in self.eco_on:
                    self.eco_on.discard(item); self.e.log(f"החזיר למצב רגיל: {item}")
                    [set_eco(p, False) for p in pids]
            else:
                t = self.eco_quiet.setdefault(item, now)
                if now - t >= c["eco_min"] * 60 and item not in self.eco_on:
                    if self.act(f"העביר ל״מצב יעילות״: {item}", lambda: [set_eco(p, True) for p in pids]):
                        self.eco_on.add(item)

    def eco_restore(self):
        for item in list(self.eco_on):
            self.eco_on.discard(item); self.e.log(f"החזיר למצב רגיל: {item}")
        self.eco_quiet.clear()

    # --- Wi-Fi off while the network cable is healthy
    def wifi(self, ctx):
        c = self.e.cfg
        if not c["f_wifi"]:
            return
        st = psutil.net_if_stats()
        eth = any(s.isup and s.speed > 0 and ("ethernet" in n.lower()) for n, s in st.items())
        wifi = next((n for n in st if "wi-fi" in n.lower() or "wireless" in n.lower()), None)
        if not wifi:
            return
        if eth and st[wifi].isup and self.wifi_off is None:
            if not c["dry_run"] and not actions.is_admin():
                if not self.wifi_warned:
                    self.wifi_warned = True; self.e.log("כיבוי Wi-Fi דורש הרשאת מנהל")
                return
            if self.act("כיבה Wi-Fi כי יש כבל רשת", lambda: actions.run(["netsh", "interface", "set", "interface", wifi, "disable"])):
                self.wifi_off = wifi
        elif not eth and self.wifi_off:
            self.e.log("הדליק Wi-Fi כי הכבל התנתק"); actions.run(["netsh", "interface", "set", "interface", self.wifi_off, "enable"]); self.wifi_off = None

    def restore_all(self):
        self.cpu_restore(); self.eco_restore(); self.bt_restore()
        if self.wifi_off:
            actions.run(["netsh", "interface", "set", "interface", self.wifi_off, "enable"]); self.wifi_off = None
        if self.hz_original:
            set_refresh(self.hz_original); self.hz_original = None
        if self.gpu_disabled and self.gpu_dev:
            gpu.set_enabled(self.gpu_dev["id"], True); self.gpu_disabled = False

    # --- discrete graphics card
    def gpu(self, ctx):
        c = self.e.cfg
        if not c["gpu_off"]:
            return
        self.gpu_dev = self.gpu_dev or gpu.find()
        d = self.gpu_dev
        if not d or d["drives_screen"]:
            return  # no card, or the screen is plugged into it: never switch it off
        names = {(i.info["name"] or "").lower() for i in ctx["infos"].values()}
        wanted = c["mode"] == "performance" or self.gpu_manual or self.gpu_manual_rule or any(a.lower() in names for a in c["gpu_apps"])
        if self.gpu_disabled:
            if wanted:
                self.e.log("הדליק את כרטיס המסך"); gpu.set_enabled(d["id"], True); self.gpu_disabled = False
            return
        u = gpu.util()
        if u is None or wanted or u >= c["gpu_low_pct"]:
            self.gpu_low_since = None; return
        self.gpu_low_since = self.gpu_low_since or time.time()
        if time.time() - self.gpu_low_since >= c["gpu_low_min"] * 60:
            if self.act(f"כיבה את כרטיס המסך (עומס {u:.0f}%)", lambda: gpu.set_enabled(d["id"], False)):
                self.gpu_disabled = True

    # --- lights (only through OpenRGB; Logitech G HUB has no public control API)
    def lights(self, ctx):
        c, exe = self.e.cfg, openrgb()
        away = not ctx["present"] and ctx["idle"] >= c["lights_min"] * 60
        if not c["f_lights"] or not exe:
            away = False
        if away and not self.lights_off:
            def go():
                actions.run([exe, "--save-profile", "powernap_prev"]); actions.run([exe, "--noautoconnect", "--color", "000000"])
            if self.act("כיבה תאורה כי אני לא ליד המחשב", go):
                self.lights_off = True
        elif not away and self.lights_off:
            self.lights_off = False; self.e.log("החזיר תאורה"); actions.run([exe, "--profile", "powernap_prev"])

    # --- Bluetooth radio, only when no device is connected
    def bluetooth(self, ctx):
        c, now = self.e.cfg, time.time()
        if not c["f_bt"]:
            return self.bt_restore()
        if self.bt_off or now - self.bt_checked < 60:
            return
        self.bt_checked = now
        st = bt_state()
        if not st or not st["radio"]:
            return
        if st["connected"]:
            self.bt_since = None; return
        self.bt_since = self.bt_since or now
        if now - self.bt_since >= c["bt_min"] * 60:
            if not c["dry_run"] and not actions.is_admin():
                self.e.log("כיבוי Bluetooth דורש הרשאת מנהל"); self.bt_since = now + 3600; return
            if self.act("כיבה Bluetooth כי אין התקן מחובר", lambda: bt_set(st["radio"], False)):
                self.bt_off = st["radio"]

    def bt_restore(self):
        if self.bt_off:
            self.e.log("הדליק Bluetooth"); bt_set(self.bt_off, True); self.bt_off = None
        self.bt_since = None

    # --- USB selective suspend and hard-disk sleep (a disk timeout only helps real HDDs)
    def usb_disk(self, ctx):
        c = self.e.cfg
        for flag, attr, sub, name, val, label in (("f_usb", "usb_on", "2a737441-1930-4402-8d77-b2bebba308a3", "48e6b7a6-50f5-4782-a5d4-53bb8f07e226", 1, "הרדמת USB"),
                                                  ("f_disk", "disk_on", "SUB_DISK", "DISKIDLE", 600, "הרדמת דיסק קשיח אחרי 10 דקות")):
            on = getattr(self, attr)
            if c[flag] and not on:
                if flag == "f_disk" and not has_hdd():
                    if not getattr(self, "_nohdd", False):
                        self._nohdd = True; self.e.log("אין דיסק קשיח רגיל (רק SSD), PowerNap לא נוגע בדיסקים")
                    continue
                if self.act(label, lambda: actions.set_power(sub, name, val)):
                    setattr(self, attr, True)
            elif not c[flag] and on:
                setattr(self, attr, False); self.e.log("ביטל: " + label); actions.restore_key(sub, name)

    # --- who wastes power while I am away
    def wastes(self, ctx):
        c = self.e.cfg
        if not c["f_waste"] or ctx["idle"] < c["input_grace_sec"] * 2 or ctx["present"]:
            return
        for p in ctx["infos"].values():
            try:
                cpu = self.e.scanner.procs.get(p.pid) or self.e.scanner.procs.setdefault(p.pid, psutil.Process(p.pid))
                v = cpu.cpu_percent(None)
                if v > 3 and p.pid != os.getpid():
                    self.waste[(p.info["name"] or "?")] += v / 100 * c["poll_sec"]
            except psutil.Error:
                pass

    def waste_report(self):
        ign = {x.lower() for x in self.e.cfg["waste_ignore"]}
        return [dict(name=n, cpu_sec=round(s)) for n, s in self.waste.most_common(30) if n.lower() not in ign][:10]


def openrgb():
    import shutil
    for p in (shutil.which("OpenRGB"), os.path.expandvars(r"%ProgramFiles%\OpenRGB\OpenRGB.exe"),
              os.path.expandvars(r"%LOCALAPPDATA%\Programs\OpenRGB\OpenRGB.exe")):
        if p and os.path.exists(p):
            return p


def _ps(script):
    return actions.run(["powershell", "-NoProfile", "-Command", script], 40).strip()


def bt_state():
    out = _ps("""$d=Get-PnpDevice -Class Bluetooth -Status OK -EA 0
$radio=($d|?{$_.InstanceId -like 'USB*'}|select -First 1).InstanceId
$c=$false;foreach($x in ($d|?{$_.InstanceId -like 'BTHENUM*' -or $_.InstanceId -like 'BTHLE*'})){
 if((Get-PnpDeviceProperty -InstanceId $x.InstanceId -KeyName '{83DA6326-97A6-4088-9453-A1923F573B29} 15' -EA 0).Data -eq $true){$c=$true}}
"$radio|$c" """).splitlines()
    if not out or "|" not in out[-1]:
        return None
    r, c = out[-1].split("|")
    return dict(radio=r, connected=c.strip().lower() == "true")


def bt_set(radio, on):
    _ps(f"{'Enable' if on else 'Disable'}-PnpDevice -InstanceId '{radio}' -Confirm:$false")


def has_hdd():
    return "HDD" in _ps("Get-PhysicalDisk | Select -Expand MediaType")


def wake_info():
    last = actions.run(["powercfg", "/lastwake"]).strip()
    armed = [x.strip() for x in actions.run(["powercfg", "/devicequery", "wake_armed"]).splitlines() if x.strip() and x.strip() != "NONE"]
    return dict(last=last, armed=[a for a in armed if not any(k in a.lower() for k in ("keyboard", "mouse", "hid-compliant"))])
