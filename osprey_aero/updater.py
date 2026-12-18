"""Finds, downloads and starts updates from GitHub Releases.

The user is always asked first. Nothing here installs by itself: check()
only looks, and install() runs only when the person presses Update now.

An update is the installer attached to the newest GitHub Release. It
must be named like "Osprey-Pose-Assistant-Setup.exe". It is run quietly
and replaces the program files, then starts the program again. Settings
and saved poses live outside the program folder, so they are kept.
"""

import hashlib
import json
import os
import re
import subprocess
import threading
import time
import urllib.request

from . import version

API = "https://api.github.com/repos/%s/releases/latest"
ASSET_SUFFIX = "Setup.exe"
CACHE_SECONDS = 6 * 3600
TIMEOUT = 8

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def parse_version(text):
    """'v1.2.3' -> (1, 2, 3). Anything else -> None."""
    m = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", str(text or ""))
    return tuple(int(x) for x in m.groups()) if m else None


def pick_asset(release):
    for asset in release.get("assets") or []:
        name = str(asset.get("name", ""))
        if name.lower().endswith(ASSET_SUFFIX.lower()) \
                and asset.get("state", "uploaded") == "uploaded":
            return asset
    return None


def _http_json(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "OspreyDynamicModel-updater",
        "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def look(repo, current, fetch=_http_json):
    """One look at the newest release. Never raises.

    Returns a dict with ok, available, current, latest, notes, url, size,
    sha256 and error.
    """
    out = {"ok": False, "available": False, "current": current,
           "latest": current, "notes": "", "url": "", "size": 0,
           "sha256": "", "error": ""}
    if not repo or repo.startswith("YOUR-"):
        out["error"] = "The update source is not set up yet."
        return out
    try:
        release = fetch(API % repo)
    except Exception as exc:
        out["error"] = "Could not reach GitHub (%s)." % type(exc).__name__
        return out
    latest = parse_version(release.get("tag_name"))
    mine = parse_version(current)
    if latest is None or mine is None:
        out["error"] = "Could not read the version number."
        return out
    out["ok"] = True
    out["latest"] = ".".join(str(x) for x in latest)
    if release.get("draft") or release.get("prerelease") or latest <= mine:
        return out
    asset = pick_asset(release)
    if asset is None:
        out["error"] = "The newest release has no installer attached."
        out["ok"] = False
        return out
    url = str(asset.get("browser_download_url", ""))
    if not url.startswith("https://github.com/%s/releases/download/" % repo):
        out["error"] = "The installer link does not look right."
        out["ok"] = False
        return out
    digest = str(asset.get("digest") or "")
    out.update(available=True, url=url, size=int(asset.get("size") or 0),
               notes=str(release.get("body") or "")[:1500],
               sha256=digest[7:].lower() if digest.startswith("sha256:") else "")
    return out


def _default_launch(path):
    subprocess.Popen(
        [path, "/SILENT", "/SUPPRESSMSGBOXES", "/NOCANCEL",
         "/CLOSEAPPLICATIONS", "/NORESTART"],
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
        close_fds=True)


def _default_exit():
    os._exit(0)


class Updater:
    def __init__(self, repo=None, current=None, folder=None, fetch=_http_json,
                 opener=None, launch=_default_launch, exit_fn=_default_exit):
        self.repo = version.REPO if repo is None else repo
        self.current = version.__version__ if current is None else current
        self.folder = folder or os.path.join(
            os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
            "OspreyDynamicModel", "updates")
        self.fetch = fetch
        self.opener = opener or self._open
        self.launch = launch
        self.exit_fn = exit_fn
        self.lock = threading.RLock()
        self.info = None
        self.checked_at = 0.0
        self.state = {"state": "idle", "done": 0, "total": 0, "error": ""}

    @staticmethod
    def _open(url):
        req = urllib.request.Request(
            url, headers={"User-Agent": "OspreyDynamicModel-updater"})
        return urllib.request.urlopen(req, timeout=30)

    def check(self, force=False):
        with self.lock:
            fresh = time.time() - self.checked_at < CACHE_SECONDS
            if self.info is not None and fresh and not force:
                return dict(self.info)
        info = look(self.repo, self.current, self.fetch)
        with self.lock:
            if info["ok"] or force or self.info is None:
                self.info = info
                self.checked_at = time.time()
            return dict(self.info)

    def status(self):
        with self.lock:
            return dict(self.state)

    def _set(self, **kw):
        with self.lock:
            self.state.update(kw)

    def install(self):
        """Start the download. Returns False if one is already running or
        there is nothing to install."""
        with self.lock:
            info = self.info
            if not info or not info.get("available"):
                return False
            if self.state["state"] in ("downloading", "installing"):
                return False
            self.state = {"state": "downloading", "done": 0,
                          "total": info["size"], "error": ""}
        threading.Thread(target=self._run, args=(dict(info),),
                         daemon=True).start()
        return True

    def _run(self, info):
        try:
            os.makedirs(self.folder, exist_ok=True)
            name = "Osprey-Pose-Assistant-%s-Setup.exe" % info["latest"]
            final = os.path.join(self.folder, name)
            part = final + ".part"
            sha = hashlib.sha256()
            done = 0
            with self.opener(info["url"]) as resp, open(part, "wb") as fh:
                while True:
                    chunk = resp.read(262144)
                    if not chunk:
                        break
                    fh.write(chunk)
                    sha.update(chunk)
                    done += len(chunk)
                    self._set(done=done)
            if info["size"] and done != info["size"]:
                raise ValueError("The download was cut short.")
            if info["sha256"] and sha.hexdigest() != info["sha256"]:
                raise ValueError("The download did not match its checksum.")
            os.replace(part, final)
            self._set(state="installing")
            self.launch(final)
            # Give the installer a moment to start, then get out of its way.
            threading.Timer(1.5, self.exit_fn).start()
        except Exception as exc:
            self._set(state="error", error="%s" % (exc or type(exc).__name__))
