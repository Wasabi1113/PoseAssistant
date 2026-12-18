"""
Starts the server and opens the window.

The window is Microsoft Edge in app mode, which is a plain window with no
address bar or tabs. Every Windows PC already has Edge, so nothing extra is
installed. If Edge is missing we try Chrome, then the default browser.
"""

import os
import subprocess
import sys
import threading
import time
import traceback
import webbrowser

from . import server, winfront

APP_DIR = os.path.join(os.environ.get("LOCALAPPDATA")
                       or os.path.expanduser("~"), "OspreyDynamicModel")


def _log_crash(text):
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        with open(os.path.join(APP_DIR, "crash.log"), "a",
                  encoding="utf-8") as fh:
            fh.write("%s\n%s\n\n" % (time.ctime(), text))
    except Exception:
        pass


def find_browser():
    """Edge first, then Chrome. Returns a path or None."""
    roots = [os.environ.get("ProgramFiles(x86)"),
             os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")]
    tails = [("Microsoft", "Edge", "Application", "msedge.exe"),
             ("Google", "Chrome", "Application", "chrome.exe")]
    for tail in tails:
        for root in roots:
            if root:
                path = os.path.join(root, *tail)
                if os.path.isfile(path):
                    return path
    return None


def open_window(url, size=(1560, 960)):
    exe = find_browser()
    if exe:
        profile = os.path.join(APP_DIR, "window")
        try:
            os.makedirs(profile, exist_ok=True)
            subprocess.Popen([
                exe, "--app=%s" % url,
                "--window-size=%d,%d" % size,
                "--user-data-dir=%s" % profile,
                "--no-first-run", "--no-default-browser-check",
                "--disable-sync", "--disable-features=Translate,msImplicitSignin,msEdgeSignin"])
            winfront.bring_to_front_later("Pose Assistant")
            return "app window"
        except Exception:
            _log_crash(traceback.format_exc())
    webbrowser.open(url)
    return "browser tab"


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if sys.platform != "win32" and "--anyway" not in argv:
        print("This drives SOLIDWORKS, which needs Windows.")
        print("To look at the window without it, run with --demo.")
        if "--demo" not in argv:
            return 1

    factory = None
    if "--demo" in argv:
        from .demo import DemoSession
        factory = DemoSession

    store = server.Store(factory=factory)
    port = 0
    for i, a in enumerate(argv):
        if a == "--port" and i + 1 < len(argv):
            port = int(argv[i + 1])
    srv = server.make_server(store, port=port)
    url = "http://127.0.0.1:%d/" % srv.server_address[1]
    print("Pose Assistant is at", url)

    if "--no-window" not in argv:
        threading.Timer(0.4, lambda: print("Opened as", open_window(url))
                        ).start()
    try:
        if "--no-exit" in argv:
            srv.serve_forever()
        else:
            server.serve_until_closed(srv, store)
    except KeyboardInterrupt:
        pass
    except Exception:
        _log_crash(traceback.format_exc())
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
