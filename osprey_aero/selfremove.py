"""Removes this program and everything it saved or downloaded.

It starts a hidden PowerShell that waits for this program to exit, runs the
Inno Setup uninstaller quietly, and then deletes the leftover data folders
(settings and saved poses, the car cache, downloaded updates, the browser
window profile). Files the person exported and the shared Osprey workspace
folder are theirs and are never touched.
"""
import os
import subprocess

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008

SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
try { Wait-Process -Id $env:OSPREY_PID -Timeout 30 } catch {}
Start-Sleep -Seconds 1
if (Test-Path -LiteralPath $env:OSPREY_UNINS) {
  Start-Process -FilePath $env:OSPREY_UNINS -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART' -Wait
}
for ($i = 0; $i -lt 8; $i++) {
  foreach ($p in ($env:OSPREY_DATA -split '\|')) {
    if ($p -and (Test-Path -LiteralPath $p)) { Remove-Item -LiteralPath $p -Recurse -Force }
  }
  if ($env:OSPREY_APP -and (Test-Path -LiteralPath $env:OSPREY_APP)) { Remove-Item -LiteralPath $env:OSPREY_APP -Recurse -Force }
  Start-Sleep -Seconds 2
}
"""


def plan(app_dir, data_paths, pid=None):
    """What would be removed. Returns {"error": ...} when this is not an install."""
    unins = os.path.join(app_dir, "unins000.exe")
    if os.name != "nt" or not os.path.isfile(unins):
        return {"error": "This copy was not set up by the installer, so there is nothing to uninstall. "
                         "To remove it, close the program and delete its folder."}
    return {"unins": unins, "app": app_dir, "data": [p for p in data_paths if p],
            "pid": pid or os.getpid()}


def start(p, popen=subprocess.Popen):
    """Launches the hidden cleanup. The caller must exit right afterwards."""
    env = dict(os.environ)
    env["OSPREY_PID"] = str(p["pid"])
    env["OSPREY_UNINS"] = p["unins"]
    env["OSPREY_APP"] = p["app"]
    env["OSPREY_DATA"] = "|".join(p["data"])
    popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
           "-ExecutionPolicy", "Bypass", "-Command", SCRIPT],
          env=env, creationflags=CREATE_NO_WINDOW | DETACHED_PROCESS, close_fds=True)
