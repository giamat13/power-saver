"""Local web server: serves the HTML UI and a small JSON API. Localhost only + secret token."""
import json, os, secrets, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import actions, blockers, extras, gpu, settings, stats

WEB = os.path.join(getattr(__import__("sys"), "_MEIPASS", os.path.join(os.path.dirname(__file__), "..")), "web")
TOKEN = secrets.token_hex(16)


def start(cfg, engine):
    sysinfo = {}
    installed = blockers.installed_names()

    def refresh_sys():
        sysinfo.update(autostart=actions.autostart_on(), admin=actions.is_admin(),
                       sleep_support=actions.sleep_support(), hibernate=actions.hibernate_on(), gpu=gpu.find(),
                       lights=bool(extras.openrgb()), hdd=extras.has_hdd())

    refresh_sys()

    def state():
        cat = [dict(e, installed=any(h in n for h in e.get("hint", []) for n in installed) or e["id"] in engine.info.get("running", {}),
                    running=engine.info.get("running", {}).get(e["id"])) for e in blockers.catalog(cfg)]
        return dict(cfg=cfg, spec=settings.SPEC, features=settings.FEATURES, status=engine.status,
                    paused=engine.pause_until, log=settings.read_log(300), catalog=cat,
                    info=engine.info, sys=sysinfo)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _send(self, body, ctype="application/json"):
            b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(200); self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

        def do_GET(self):
            if self.path != "/" and self.headers.get("X-Token") != TOKEN:
                return self.send_error(403)
            if self.path == "/api/report":
                self._send(stats.report(cfg))
            elif self.path == "/api/wake":
                self._send(extras.wake_info())
            elif self.path == "/api/waste":
                self._send(engine.extras.waste_report())
            elif self.path == "/api/procs":
                self._send(sorted({(p.info["name"] or "") for p in __import__("psutil").process_iter(["name"])}, key=str.lower))
            elif self.path == "/api/export":
                self._send(cfg)
            elif self.path == "/":
                with open(os.path.join(WEB, "index.html"), "rb") as f:
                    self._send(f.read().replace(b"__TOKEN__", TOKEN.encode()), "text/html")
            elif self.path == "/api/state" and self.headers.get("X-Token") == TOKEN:
                self._send(state())
            else:
                self.send_error(404)

        def do_POST(self):
            if self.headers.get("X-Token") != TOKEN:
                return self.send_error(403)
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if self.path == "/api/set" and d.get("key") in settings.SPEC:
                _, lo, hi, _, _ = settings.SPEC[d["key"]]
                cfg[d["key"]] = max(lo, min(hi, int(d["value"])))
            elif self.path == "/api/mode" and d.get("mode") in settings.MODE_SCALE:
                cfg["mode"] = d["mode"]; engine.log("מצב שונה ל: " + d["mode"])
            elif self.path == "/api/pause":
                engine.pause(int(d.get("seconds", 0)))
            elif self.path == "/api/cfg" and d.get("key") in settings.DEFAULTS and \
                    isinstance(d.get("value"), settings.TYPES[d["key"]]):
                cfg[d["key"]] = d["value"]
                if d["key"] == "dry_run":
                    engine.log("עבר ל" + ("מצב מדידה בלבד" if d["value"] else "מצב אמיתי: PowerNap משנה את המחשב"))
            elif self.path == "/api/import" and isinstance(d.get("cfg"), dict):
                for k, v in d["cfg"].items():
                    if k in settings.DEFAULTS and isinstance(v, settings.TYPES[k]):
                        cfg[k] = v
                engine.log("ההגדרות יובאו")
            elif self.path == "/api/action" and d.get("name") in ("sleep", "hibernate", "screen_off"):
                engine.log("פעולה ידנית: " + d["name"])
                threading.Thread(target={"sleep": actions.sleep, "hibernate": actions.hibernate,
                                         "screen_off": actions.screen_off}[d["name"]], daemon=True).start()
            elif self.path == "/api/cancel_nap":
                engine.cancel_nap()
            elif self.path == "/api/autostart":
                engine.log("הפעלה עם Windows: " + actions.set_autostart(bool(d.get("on")))); refresh_sys()
            elif self.path == "/api/undo_all":
                engine.undo_all()
            elif self.path == "/api/profile_save" and d.get("name"):
                cfg["profiles"][d["name"]] = {k: cfg[k] for k in settings.PROFILE_KEYS}
                engine.log("נשמר פרופיל: " + d["name"])
            elif self.path == "/api/profile_delete":
                cfg["profiles"].pop(d.get("name"), None)
                cfg["active_profile"] = "" if cfg["active_profile"] == d.get("name") else cfg["active_profile"]
            elif self.path == "/api/bt_on":
                engine.extras.bt_restore()
            elif self.path == "/api/gpu_on":
                engine.extras.gpu_manual = bool(d.get("on", True))
            elif self.path == "/api/wake_disable" and d.get("name") in extras.wake_info()["armed"]:
                actions.run(["powercfg", "/devicedisablewake", d["name"]]); engine.log("מנע התעוררות מ: " + d["name"])
            elif self.path == "/api/reset":
                keep = {k: cfg[k] for k in ("mode", "dry_run", "blocked", "script_rules", "custom_catalog")}
                cfg.update(settings.DEFAULTS); cfg.update(keep)
                engine.log("כל ההגדרות אופסו")
            else:
                return self.send_error(400)
            settings.save(cfg); self._send(state())

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]
