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
selfremove.start(p, popen=lambda args, **kw: calls.append((args, kw)))
args, kw = calls[0]
assert args[0] == "powershell.exe" and "Hidden" in args
assert kw["env"]["OSPREY_PID"] == "123" and kw["env"]["OSPREY_UNINS"].endswith("unins000.exe")
assert kw["env"]["OSPREY_DATA"] == "C:\\data|C:\\settings.json"
assert kw["creationflags"] & 0x08000000, "must not show a window"
# the script never builds paths from text it was given, only from env vars
assert "$env:OSPREY_UNINS" in selfremove.SCRIPT and "C:\\" not in selfremove.SCRIPT
print("selfremove ok")
