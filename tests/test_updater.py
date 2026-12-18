"""The update logic, with a fake GitHub. No network, no Windows needed."""
import hashlib
import io
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from osprey_aero import updater  # noqa: E402

FAILS = []
REPO = "osprey/dynamic-model"
DATA = b"installer bytes" * 5000


def check(name, cond):
    print(("  ok   " if cond else "  FAIL ") + name)
    if not cond:
        FAILS.append(name)


def release(tag="v1.1.0", digest=None, size=len(DATA), url=None, **kw):
    asset = {"name": "Osprey-Pose-Assistant-Setup.exe", "state": "uploaded",
             "size": size, "browser_download_url": url or (
                 "https://github.com/%s/releases/download/%s/"
                 "Osprey-Pose-Assistant-Setup.exe" % (REPO, tag))}
    if digest:
        asset["digest"] = digest
    rel = {"tag_name": tag, "body": "notes", "assets": [asset]}
    rel.update(kw)
    return rel


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def main():
    check("parse v1.2.3", updater.parse_version("v1.2.3") == (1, 2, 3))
    check("parse junk", updater.parse_version("nightly") is None)

    look = lambda rel, cur="1.0.0": updater.look(REPO, cur, lambda u: rel)
    check("newer is offered", look(release())["available"])
    check("same version is not", not look(release("v1.0.0"))["available"])
    check("older is not", not look(release("v0.9.0"))["available"])
    check("1.10 beats 1.9", look(release("v1.10.0"), "1.9.0")["available"])
    check("draft ignored", not look(release(draft=True))["available"])
    check("prerelease ignored", not look(release(prerelease=True))["available"])
    check("no installer attached", look({"tag_name": "v2.0.0", "assets": []})["error"] != "")
    check("foreign download link refused",
          not look(release(url="https://evil.example.com/x/Setup.exe"))["ok"])

    def boom(url):
        raise OSError("offline")
    r = updater.look(REPO, "1.0.0", boom)
    check("offline is quiet", not r["ok"] and not r["available"] and r["error"])
    check("placeholder repo is quiet",
          updater.look("YOUR-GITHUB-NAME/x", "1.0.0")["error"] != "")

    tmp = tempfile.mkdtemp()
    launched, exited = [], []

    def make(rel, opener=None):
        return updater.Updater(
            repo=REPO, current="1.0.0", folder=tmp, fetch=lambda u: rel,
            opener=opener or (lambda u: Resp(DATA)),
            launch=launched.append, exit_fn=lambda: exited.append(1))

    def wait(u):
        for _ in range(100):
            if u.status()["state"] in ("installing", "error"):
                break
            time.sleep(0.05)
        return u.status()

    u = make(release(digest="sha256:" + hashlib.sha256(DATA).hexdigest()))
    check("install before check does nothing", u.install() is False)
    check("check finds update", u.check()["available"])
    check("install starts", u.install() is True)
    st = wait(u)
    check("download then installer launched",
          st["state"] == "installing" and len(launched) == 1
          and open(launched[0], "rb").read() == DATA)
    time.sleep(1.8)
    check("program exits after launching installer", exited == [1])

    launched.clear()
    u = make(release(digest="sha256:" + "0" * 64))
    u.check()
    u.install()
    st = wait(u)
    check("bad checksum refused", st["state"] == "error" and not launched)

    u = make(release(size=len(DATA) + 1))
    u.check()
    u.install()
    st = wait(u)
    check("short download refused", st["state"] == "error" and not launched)

    calls = []
    u = updater.Updater(repo=REPO, current="1.0.0", folder=tmp,
                        fetch=lambda url: calls.append(1) or release())
    u.check()
    u.check()
    check("check is cached", len(calls) == 1)
    u.check(force=True)
    check("force checks again", len(calls) == 2)

    if FAILS:
        print("FAILED:", FAILS)
        return 1
    print("updater ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
