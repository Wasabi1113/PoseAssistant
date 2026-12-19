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
try { Wait-Process -Id $env:OSPREY_PID -Timeout 15 } catch {}
# The program's own window (Edge in app mode) keeps its profile folder locked,
# which is what made removal slow. Close just that window: only processes whose
# command line names a profile inside this program's own data folders.
foreach ($p in ($env:OSPREY_DATA -split '\|')) {
  if ($p -and (Test-Path -LiteralPath $p -PathType Container)) {
    $mark = '--user-data-dir=' + $p
    Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($mark) } |
      ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
  }
}
if (Test-Path -LiteralPath $env:OSPREY_UNINS) {
  Start-Process -FilePath $env:OSPREY_UNINS -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART' -Wait
}
for ($i = 0; $i -lt 15; $i++) {
  $left = $false
  foreach ($p in (($env:OSPREY_DATA -split '\|') + $env:OSPREY_APP)) { if ($p -and (Test-Path -LiteralPath $p)) { $left = $true } }
  if (-not $left) { break }
  foreach ($p in ($env:OSPREY_DATA -split '\|')) {
    if ($p -and (Test-Path -LiteralPath $p)) { Remove-Item -LiteralPath $p -Recurse -Force }
  }
  if ($env:OSPREY_APP -and (Test-Path -LiteralPath $env:OSPREY_APP)) { Remove-Item -LiteralPath $env:OSPREY_APP -Recurse -Force }
  Start-Sleep -Milliseconds 700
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
