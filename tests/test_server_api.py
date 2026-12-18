"""Drives the local server with the fake SOLIDWORKS. No Windows needed."""
import http.client
import json
import os
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["OSPREY_DEMO_ANYPATH"] = "1"
os.environ["OSPREY_DEMO_DELAY"] = "0"

from osprey_aero import server  # noqa: E402
from osprey_aero.demo import DemoSession  # noqa: E402

FAILS = []


def check(name, cond):
    print(("  ok   " if cond else "  FAIL ") + name)
    if not cond:
        FAILS.append(name)


def main():
    tmp = tempfile.mkdtemp()
    store = server.Store(settings_path=os.path.join(tmp, "s.json"),
                         cache_dir=tmp, factory=DemoSession)
    srv = server.make_server(store, port=0, token="TOK")
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    host = "127.0.0.1:%d" % port

    def call(method, path, body=None, token="TOK", hostname=host, origin=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        h = {"Host": hostname}
        if token:
            h["X-Token"] = token
        if origin:
            h["Origin"] = origin
        data = None
        if body is not None:
            data = json.dumps(body)
            h["Content-Type"] = "application/json"
        c.request(method, path, data, h)
        r = c.getresponse()
        raw = r.read()
        try:
            return r.status, json.loads(raw)
        except ValueError:
            return r.status, raw

    st, page = call("GET", "/", token=None)
    check("index served and token injected", st == 200 and b"TOK" in page
          and b"__TOKEN__" not in page)
    check("api without token refused", call("GET", "/api/state", token=None)[0] == 403)
    check("api with wrong token refused", call("GET", "/api/state", token="x")[0] == 403)
    check("foreign Host refused",
          call("GET", "/api/state", hostname="evil.example.com")[0] == 403)
    check("foreign Origin refused on POST",
          call("POST", "/api/settings", {"fmt": "x"}, origin="http://evil.example.com")[0] == 403)
    st, state = call("GET", "/api/state")
    check("state has config", st == 200 and len(state["setup_vars"]) == 8
          and len(state["pose_vars"]) == 6)
    check("path traversal blocked",
          call("GET", "/../server.py", token=None)[0] == 404)

    st, r = call("POST", "/api/calc", {"values": {"front_ride_height": 7, "rear_ride_height": 6,
                                                  "frame_length": 80, "frh_height": 2.8,
                                                  "rrh_height": 3.8}, "yaw_offset": 100,
                                       "roll_headroom": 60})
    check("calc answers", st == 200 and "warnings" in r)

    def wait_job():
        for _ in range(100):
            st, j = call("GET", "/api/job?since=0")
            if not j["job"]["busy"] and j["job"]["result"]:
                return j["job"]["result"]
            time.sleep(0.1)
        return None

    call("POST", "/api/settings", {"assembly": "C:/x/Dynamic.SLDASM"})
    call("POST", "/api/connect", {})
    res = wait_job()
    check("connect ok", res and res["ok"] and len(res["data"]["found"]) >= 12)

    call("POST", "/api/apply", {"what": "pose", "keys": ["front_ride_height"],
                                "values": {"front_ride_height": 8.0}})
    res = wait_job()
    check("apply ok", res and res["ok"] and res["name"] == "pose")

    call("POST", "/api/settings", {"export_dir": tmp})
    call("POST", "/api/export", {"values": {}})
    res = wait_job()
    check("export ok", res and res["ok"] and os.path.isfile(res["data"]["path"]))

    from osprey_aero import updater
    store.updater = updater.Updater(
        repo="osprey/x", current="1.0.0", folder=tmp,
        fetch=lambda u: {"tag_name": "v1.2.0", "assets": [{
            "name": "Pose-Assistant-Setup.exe", "size": 1,
            "browser_download_url": "https://github.com/osprey/x/releases/"
            "download/v1.2.0/Pose-Assistant-Setup.exe"}]})
    st, r = call("POST", "/api/uninstall", {})
    check("uninstall refused when not an installed copy",
          st == 200 and r.get("ok") is False and "installer" in r.get("error", ""))
    check("uninstall needs the token", call("POST", "/api/uninstall", {}, token=None)[0] == 403)
    check("still running after the refusal", call("GET", "/api/state")[0] == 200)

    st, r = call("POST", "/api/update/check", {"force": True})
    check("update check endpoint", st == 200 and r["available"] and r["latest"] == "1.2.0")
    check("update status endpoint", call("GET", "/api/update/status")[1]["state"] == "idle")
    check("update endpoints need the token",
          call("POST", "/api/update/install", {}, token=None)[0] == 403)

    srv.shutdown()
    if FAILS:
        print("FAILED:", FAILS)
        return 1
    print("server api ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
