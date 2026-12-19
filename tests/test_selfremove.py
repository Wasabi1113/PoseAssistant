import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from osprey_aero import selfremove

d = tempfile.mkdtemp()
# not an install (no uninstaller, and not Windows here): refused with a clear message
p = selfremove.plan(d, ["a", "b"])
assert "error" in p and "installer" in p["error"], p

# pretend it is an install
open(os.path.join(d, "unins000.exe"), "w").close()
real = os.name
selfremove.os.name = "nt"
try:
    p = selfremove.plan(d, ["C:\\data", "", "C:\\settings.json"], pid=123)
finally:
    selfremove.os.name = real
assert p["pid"] == 123 and p["data"] == ["C:\\data", "C:\\settings.json"], p
calls = []
assert selfremove.start(p, popen=lambda args, **kw: calls.append((args, kw))) == "powershell"
args, kw = calls[0]
assert os.path.basename(args[0].replace("\\", "/")).lower() == "powershell.exe" and "Hidden" in args
assert kw["env"]["OSPREY_PID"] == "123" and kw["env"]["OSPREY_UNINS"].endswith("unins000.exe")
assert kw["env"]["OSPREY_DATA"] == "C:\\data|C:\\settings.json"
assert kw["creationflags"] & 0x08000000, "must not show a window"
# the script never builds paths from text it was given, only from env vars
assert "$env:OSPREY_UNINS" in selfremove.SCRIPT and "C:\\" not in selfremove.SCRIPT
import base64
assert args[-2] == "-EncodedCommand" and base64.b64decode(args[-1]).decode("utf-16-le") == selfremove.SCRIPT
assert not kw["creationflags"] & 0x00000008, "PowerShell does not start when fully detached"
assert kw["cwd"] and not kw["cwd"].startswith(d), "must not sit inside the install folder"
assert kw["env"]["OSPREY_LOG"].endswith("_uninstall.log")
# PowerShell blocked: the uninstaller is started directly instead
seen = []
def blocked(a, **k):
    seen.append(a[0])
    if "powershell" in a[0].lower(): raise OSError("blocked")
assert selfremove.start(p, popen=blocked) == "direct" and seen[-1].endswith("unins000.exe")
def dead(a, **k): raise OSError("no")
assert selfremove.start(p, popen=dead) == ""
print("selfremove ok")
