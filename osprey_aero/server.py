"""
The local server behind the window.

The window is a web page. This serves it, answers its questions and runs the
SOLIDWORKS jobs. Everything stays on this computer: it listens on 127.0.0.1
only, and every request has to carry a token that only the page we served
knows, so another website open in the browser cannot reach in and drive
SOLIDWORKS.
"""

import json
import mimetypes
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import config, jobs, maths, selfremove, updater, version, workspace

VERSION = "web " + version.__version__
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
SETTINGS = os.path.join(os.path.expanduser("~"),
                        ".osprey_dynamic_model.json")
SETTINGS_REV = 6

mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")

DEFAULTS = {
    "assembly": "",
    "hidden": False,
    "read_only": True,
    "keep_open": False,
    "save_file": False,
    "may_start": True,
    "car_component": "",
    "scenery_ratio": 2.2,
    "scenery_forced": {},
    "excludes": ", ".join(config.DEFAULT_EXPORT_EXCLUDES),
    "export_dir": config.PRE_RUN_FOLDER,
    "fmt": list(config.EXPORT_FORMATS)[0],
    "name": "osprey_car",
    "stamp": True,
    "drop_hidden": True,
    "yaw_offset": config.YAW_SKETCH_OFFSET,
    "roll_headroom": config.ROLL_HEADROOM,
    "values": {},
    "poses": {},
    "flip_nose": False,       # flips the nose the geometry points to
    "auto_capture": False,
    "flip_roll": False,
    "flip_steer": False,
    "wheelbase": None,
    "track_width": None,
    "dims_manual": False,
    "linked_steer": True,
    "fun": False,
    "static_pose": {},      # the parked, not moving stance the reset buttons return to
    "ack_pct": 100,
    "flip_yaw": False,
}

# Only these may be changed from the page.
EDITABLE = set(DEFAULTS)


class Store:
    """Settings, the run log and the one job that may run at a time."""

    def __init__(self, settings_path=SETTINGS, cache_dir=None,
                 factory=None):
        self.path = settings_path
        self.factory = factory
        self.lock = threading.RLock()
        self.settings = self._load()
        self.log_lines = []
        self.job = {"name": None, "busy": False, "result": None, "id": 0}
        self.geometry = None
        self.cache_dir = cache_dir or os.path.join(
            os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
            "OspreyDynamicModel", "cache")
        os.makedirs(self.cache_dir, exist_ok=True)
        self._load_geometry()
        self.last_ping = 0.0
        self.seen_ping = False
        self.updater = updater.Updater()
        self.say("Ready. Open the Assembly page and press Connect.")

    # -- settings -------------------------------------------------------
    def _load(self):
        data = {}
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:
            data = {}
        # Older revisions left the assembly open and saved it after every
        # change. Those were stored as the user's choice, so reset them.
        if data.get("rev", 1) < 2:
            data["keep_open"] = False
            data["save_file"] = False
            data["read_only"] = True
        if data.get("rev", 1) < 6:
            data["fun"] = False
        if data.get("rev", 1) < 4:
            data["car_component"] = ""
            data["excludes"] = DEFAULTS["excludes"]
        out = dict(DEFAULTS)
        out.update({k: v for k, v in data.items() if k in DEFAULTS})
        if "parasolid_dir" in data and not data.get("export_dir"):
            out["export_dir"] = data["parasolid_dir"]
        return out

    def save(self):
        with self.lock:
            payload = dict(self.settings)
            payload["rev"] = SETTINGS_REV
        try:
            with open(self.path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
        except Exception:
            pass

    def update(self, patch):
        with self.lock:
            for key, value in (patch or {}).items():
                if key in EDITABLE:
                    self.settings[key] = value
        self.save()

    # -- the last captured geometry survives a restart --------------------
    def _meta_path(self):
        return os.path.join(self.cache_dir, "car.json")

    def _load_geometry(self):
        try:
            with open(self._meta_path(), encoding="utf-8") as fh:
                geo = json.load(fh)
            if os.path.isfile(geo["path"]):
                self.geometry = geo
        except Exception:
            self.geometry = None

    def set_geometry(self, geo):
        self.geometry = geo
        try:
            with open(self._meta_path(), "w", encoding="utf-8") as fh:
                json.dump(geo, fh)
        except Exception:
            pass

    # -- log ------------------------------------------------------------
    def say(self, text):
        with self.lock:
            self.log_lines.append((len(self.log_lines), time.time(), text))

    def lines_since(self, n):
        with self.lock:
            return [{"i": i, "t": t, "text": x}
                    for i, t, x in self.log_lines if i >= n]

    # -- jobs -----------------------------------------------------------
    def start(self, name, fn):
        """Run fn(emit) on a worker thread. Only one job at a time."""
        with self.lock:
            if self.job["busy"]:
                return False
            self.job = {"name": name, "busy": True, "result": None,
                        "id": self.job["id"] + 1}
            job_id = self.job["id"]

        def work():
            try:
                result = fn(self.say)
            except Exception as exc:                 # last resort
                result = {"ok": False, "error": str(exc), "data": {}}
            with self.lock:
                # Stopped by the user, or replaced by a newer job: this
                # late answer is thrown away.
                if self.job["id"] != job_id or not self.job["busy"]:
                    return
                if not result.get("ok"):
                    self.say("%s failed." % name.capitalize())
                    for line in str(result.get("error") or "").splitlines():
                        if line.strip():
                            self.say("   " + line.rstrip())
                result["name"] = name
                result["id"] = job_id
                self.job = {"name": name, "busy": False, "result": result,
                            "id": job_id}

        threading.Thread(target=work, daemon=True).start()
        return True

    def abort(self):
        """Give up on the running job. SOLIDWORKS cannot be interrupted in
        the middle of a call, so the worker is left to finish by itself and
        its answer is ignored. Returns False when nothing was running."""
        with self.lock:
            if not self.job["busy"]:
                return False
            name, job_id = self.job["name"], self.job["id"]
            self.say("%s stopped by you. If SOLIDWORKS is still busy, give "
                     "it a moment or close it before trying again."
                     % str(name).capitalize())
            self.job = {"name": name, "busy": False, "id": job_id,
                        "result": {"ok": False, "aborted": True, "data": {},
                                   "error": "Stopped.", "name": name,
                                   "id": job_id}}
            return True

    def job_state(self):
        with self.lock:
            return dict(self.job)

    # -- what the page needs on load -----------------------------------
    def describe(self):
        def var(v, kind):
            return {"key": v.key, "sw_name": v.sw_name, "label": v.label,
                    "unit": v.unit, "group": v.group, "note": v.note,
                    "minimum": v.minimum, "maximum": v.maximum,
                    "default": v.default, "kind": kind}
        with self.lock:
            return {
                "version": VERSION,
                "settings": dict(self.settings),
                "setup_vars": [var(v, "setup") for v in config.SETUP_VARS],
                "pose_vars": [var(v, "pose") for v in config.POSE_VARS],
                "formats": list(config.EXPORT_FORMATS),
                "yaw_max": config.YAW_MAX,
                "roll_max": config.ROLL_MAX,
                "job": self.job_state(),
                "log": self.lines_since(0),
                "geometry": self.geometry,
                "platform": os.name,
            }


def calc(values, yaw_offset, roll_headroom):
    """Everything derived from the numbers. Mirrored in the page so the
    model can move at full speed, and checked against this in the tests."""
    def num(key):
        v = values.get(key)
        return None if v is None else float(v)

    front, rear = num("front_ride_height"), num("rear_ride_height")
    length = num("frame_length")
    frh = num("frh_height") or 0.0
    rrh = num("rrh_height") or 0.0
    out = {"pitch": None, "word": "", "level_rear": None, "extreme": None}
    if front is not None and rear is not None and length:
        pitch = maths.pitch_angle(front, rear, length, frh, rrh)
        out.update(pitch=pitch, word=maths.attitude_word(pitch),
                   level_rear=maths.level_rear_height(front, frh, rrh),
                   extreme=maths.extreme_point_angle(front, rear, length))
    yaw_offset = float(yaw_offset)
    roll_headroom = float(roll_headroom)
    out["yaw_limits"] = list(config.yaw_limits(yaw_offset))
    out["roll_limits"] = list(config.roll_axis_limits(roll_headroom))
    out["warnings"] = maths.check_values(
        {k: float(x) for k, x in values.items() if x is not None},
        yaw_offset=yaw_offset, roll_headroom=roll_headroom)
    return out


def browse(kind, start=""):
    """A native file or folder picker. A web page cannot hand back a full
    path, so the server asks Windows for one."""
    import subprocess
    if os.name != "nt":
        return {"path": "", "error": "The picker only works on Windows."}
    start = (start or "").replace("'", "''")
    head = ("Add-Type -AssemblyName System.Windows.Forms;"
            "$f = New-Object System.Windows.Forms.Form;"
            "$f.TopMost = $true; $f.ShowInTaskbar = $false; $f.Opacity = 0;"
            "$f.StartPosition = 'CenterScreen'; $f.Show(); $f.Activate();")
    if kind == "folder":
        ps = (head + "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
              "$d.SelectedPath = '%s';"
              "if ($d.ShowDialog($f) -eq 'OK') { $d.SelectedPath }; $f.Close()" % start)
    else:
        ps = (head + "$d = New-Object System.Windows.Forms.OpenFileDialog;"
              "$d.Filter = 'SOLIDWORKS assembly (*.sldasm)|*.sldasm|All files|*.*';"
              "$d.InitialDirectory = '%s';"
              "if ($d.ShowDialog($f) -eq 'OK') { $d.FileName }; $f.Close()" % start)
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                       "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    if not os.path.isfile(exe):
        exe = "powershell"
    try:
        out = subprocess.run(
            [exe, "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass",
             "-Command", ps],
            capture_output=True, text=True, timeout=600,
            creationflags=0x08000000)
        err = (out.stderr or "").strip()
        if out.returncode != 0 and not out.stdout.strip():
            return {"path": "", "error": "The file picker failed: %s. Paste the "
                    "path into the box instead." % (err[:200] or out.returncode)}
        return {"path": out.stdout.strip(), "error": ""}
    except Exception as exc:
        return {"path": "", "error": "%s. Paste the path into the box instead." % exc}


# ----------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "OspreyLocal"
    protocol_version = "HTTP/1.1"

    # set by make_server
    store = None
    token = ""
    allowed_hosts = ()

    def log_message(self, *a):
        pass

    # -- plumbing -------------------------------------------------------
    def _host_ok(self):
        return (self.headers.get("Host") or "").lower() in self.allowed_hosts

    def _send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _authed(self, query):
        given = self.headers.get("X-Token") or (query.get("t") or [""])[0]
        return secrets.compare_digest(given, self.token)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 2_000_000:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    # -- GET ------------------------------------------------------------
    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "bad host"})
        url = urlparse(self.path)
        query = parse_qs(url.query)
        path = url.path

        if path.startswith("/api/") or path.startswith("/geometry/"):
            if not self._authed(query):
                return self._send(403, {"error": "bad token"})
            if path == "/api/state":
                return self._send(200, self.store.describe())
            if path == "/api/ping":
                self.store.last_ping = time.time()
                self.store.seen_ping = True
                return self._send(200, {"ok": True})
            if path == "/api/update/status":
                return self._send(200, self.store.updater.status())
            if path == "/api/job":
                since = int((query.get("since") or ["0"])[0])
                return self._send(200, {
                    "job": self.store.job_state(),
                    "lines": self.store.lines_since(since),
                    "geometry": self.store.geometry})
            if path.startswith("/geometry/"):
                return self._geometry(path)
            return self._send(404, {"error": "no such call"})
        return self._static(path)

    def _geometry(self, path):
        geo = self.store.geometry
        if not geo or not os.path.isfile(geo["path"]):
            return self._send(404, {"error": "no geometry captured yet"})
        with open(geo["path"], "rb") as fh:
            data = fh.read()
        self._send(200, data, "application/octet-stream")

    def _static(self, path):
        if path in ("", "/"):
            path = "/index.html"
        rel = os.path.normpath(path.lstrip("/")).replace("\\", "/")
        full = os.path.normpath(os.path.join(WEB_DIR, rel))
        if not full.startswith(os.path.normpath(WEB_DIR) + os.sep) \
                or not os.path.isfile(full):
            return self._send(404, "not found", "text/plain")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        with open(full, "rb") as fh:
            data = fh.read()
        if rel == "index.html":
            data = data.replace(b"__TOKEN__", self.token.encode())
        self._send(200, data, ctype)

    # -- POST -----------------------------------------------------------
    def do_POST(self):
        if not self._host_ok():
            return self._send(403, {"error": "bad host"})
        url = urlparse(self.path)
        if not self._authed(parse_qs(url.query)):
            return self._send(403, {"error": "bad token"})
        origin = self.headers.get("Origin")
        if origin and origin.lower().replace("http://", "") \
                not in self.allowed_hosts:
            return self._send(403, {"error": "bad origin"})

        if url.path == "/api/game/car":
            # the car for the driving game arrives as raw bytes, not JSON
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > workspace.CAR_MESH_LIMIT:
                return self._send(200, {"ok": False, "error": "The car is too heavy. Capture it at Draft quality."})
            ok, info = workspace.publish_car_mesh(self.rfile.read(n))
            if ok:
                self.store.say("Car sent to Driver View: %s" % info)
            return self._send(200, {"ok": ok, "path": info if ok else "", "error": "" if ok else info})

        body = self._body()
        store = self.store
        path = url.path

        if path == "/api/settings":
            store.update(body)
            return self._send(200, {"ok": True})
        if path == "/api/calc":
            return self._send(200, calc(
                body.get("values") or {},
                body.get("yaw_offset", config.YAW_SKETCH_OFFSET),
                body.get("roll_headroom", config.ROLL_HEADROOM)))
        if path == "/api/browse":
            return self._send(200, browse(body.get("kind", "file"),
                                          body.get("start", "")))
        if path == "/api/update/check":
            return self._send(200, store.updater.check(
                force=bool(body.get("force"))))
        if path == "/api/update/install":
            return self._send(200, {"started": store.updater.install()})
        if path == "/api/uninstall":
            local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
            plan = selfremove.plan(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                [os.path.join(local, "OspreyDynamicModel"), SETTINGS])
            if plan.get("error"):
                return self._send(200, {"ok": False, "error": plan["error"]})
            if not selfremove.start(plan):
                return self._send(200, {"ok": False, "error": "Windows would not start the cleanup. Remove it in Settings, Apps instead."})
            self._send(200, {"ok": True})
            threading.Timer(0.8, os._exit, args=(0,)).start()
            return
        if path == "/api/abort":
            return self._send(200, {"ok": True, "stopped": store.abort()})
        if path == "/api/log":
            store.say(str(body.get("text", ""))[:300])
            return self._send(200, {"ok": True})

        launch = {
            "/api/connect": self._job_connect,
            "/api/apply": self._job_apply,
            "/api/capture": self._job_capture,
            "/api/export": self._job_export,
            "/api/diagnose": self._job_diagnose,
        }.get(path)
        if launch is None:
            return self._send(404, {"error": "no such call"})
        if body.get("settings"):
            store.update(body["settings"])
        started = launch(body)
        if not started:
            return self._send(409, {"error": "Something is already running."})
        return self._send(200, {"started": True})

    def _opts(self):
        with self.store.lock:
            return dict(self.store.settings)

    def _job_connect(self, body):
        opts = self._opts()
        self.store.say("Reading the assembly.")
        return self.store.start("connect", lambda emit: jobs.connect(
            opts, emit, self.store.factory))

    def _job_apply(self, body):
        opts = self._opts()
        keys = body.get("keys") or [v.key for v in config.POSE_VARS]
        values = body.get("values") or {}
        what = body.get("what", "pose")
        self.store.say("Applying %s to SOLIDWORKS." % what)
        def work(emit):
            result = jobs.apply_values(opts, emit, keys, values, self.store.factory)
            if what == "pose" and isinstance(result, dict) and result.get("ok"):
                workspace.publish_pose(values)
            return result

        return self.store.start("setup" if what == "setup" else "pose", work)

    def _job_capture(self, body):
        opts = self._opts()
        out = os.path.join(self.store.cache_dir, "car.step")
        self.store.say("Capturing the geometry.")

        def run(emit):
            result = jobs.capture(opts, emit, out, self.store.factory)
            if result["ok"]:
                data = result["data"]
                self.store.set_geometry({
                    "path": data["path"], "size": data["size"],
                    "left_out": data["left_out"],
                    "globals": data["globals"], "at": time.time(),
                    "name": os.path.basename(data["path"]),
                    "rev": int(time.time() * 1000)})
            return result
        return self.store.start("capture", run)

    def _job_export(self, body):
        opts = self._opts()
        values = body.get("values") or {}
        self.store.say("Exporting.")
        return self.store.start("export", lambda emit: jobs.export_file(
            opts, emit, values, self.store.factory))

    def _job_diagnose(self, body):
        opts = self._opts()
        self.store.say("Running diagnosis.")
        return self.store.start("diagnose",
                                lambda emit: jobs.run_diagnosis(opts, emit))


def make_server(store, port=0, token=None):
    token = token or secrets.token_urlsafe(24)
    handler = type("OspreyHandler", (Handler,), {})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    port = server.server_address[1]
    handler.store = store
    handler.token = token
    handler.allowed_hosts = ("127.0.0.1:%d" % port, "localhost:%d" % port)
    server.token = token
    return server


def serve_until_closed(server, store, idle_seconds=300.0, first_ping=180.0):
    """Run until the window has been closed for a while."""
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    started = time.time()
    while thread.is_alive():
        time.sleep(1.0)
        now = time.time()
        if store.seen_ping:
            # A minimized window pings only about once a minute, and a long
            # SOLIDWORKS job must never be cut off, so wait generously.
            if store.job_state().get("busy"):
                continue
            if now - store.last_ping > idle_seconds:
                break
        elif now - started > first_ping:
            break
    server.shutdown()
