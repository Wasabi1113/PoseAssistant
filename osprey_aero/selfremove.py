"""Removes this program and everything it saved or downloaded.

It starts a hidden PowerShell that waits for this program to exit, runs the
Inno Setup uninstaller quietly, and then deletes the leftover data folders
(settings and saved poses, the car cache, downloaded updates, the browser
window profile). Files the person exported and the shared Osprey workspace
folder are theirs and are never touched.
"""
import base64
import os
import subprocess
import tempfile

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000

SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
function Note($t) { if ($env:OSPREY_LOG) { Add-Content -LiteralPath $env:OSPREY_LOG -Value ((Get-Date -Format s) + '  ' + $t) } }
if ($env:OSPREY_LOG) { Remove-Item -LiteralPath $env:OSPREY_LOG -Force }
Note 'started, waiting for the program to close'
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
  Note ('running ' + $env:OSPREY_UNINS)
  $u = Start-Process -FilePath $env:OSPREY_UNINS -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART' -Wait -PassThru
  Note ('uninstaller ended with code ' + $u.ExitCode)
} else { Note ('no uninstaller at ' + $env:OSPREY_UNINS) }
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
Note ('done, something left over: ' + $left)
"""


def plan(app_dir, data_paths, pid=None):
    """What would be removed. Returns {"error": ...} when this is not an install."""
    unins = os.path.join(app_dir, "unins000.exe")
    if os.name != "nt" or not os.path.isfile(unins):
        return {"error": "This copy was not set up by the installer, so there is nothing to uninstall. "
                         "To remove it, close the program and delete its folder."}
    return {"unins": unins, "app": app_dir, "data": [p for p in data_paths if p],
            "pid": pid or os.getpid()}


def _powershell():
    root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or ""
    full = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return full if root and os.path.isfile(full) else "powershell.exe"


def start(p, popen=subprocess.Popen):
    """Launches the hidden cleanup. The caller must exit right afterwards.
    Returns "powershell" or "direct" for how it was started, or "" if not."""
    env = dict(os.environ)
    env["OSPREY_PID"] = str(p["pid"])
    env["OSPREY_UNINS"] = p["unins"]
    env["OSPREY_APP"] = p["app"]
    env["OSPREY_DATA"] = "|".join(p["data"])
    env["OSPREY_LOG"] = os.path.join(tempfile.gettempdir(), "pose_assistant_uninstall.log")
    # The script goes over as base64 so no quote or line break can be lost.
    # It gets a hidden console of its own (PowerShell will not start with no
    # console at all), does not use this program's handles, and does not sit
    # inside the install folder, which would keep that folder locked.
    encoded = base64.b64encode(SCRIPT.encode("utf-16-le")).decode("ascii")
    args = [_powershell(), "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
            "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded]
    kw = dict(env=env, cwd=tempfile.gettempdir(), close_fds=True,
              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    for flags in (base | CREATE_BREAKAWAY_FROM_JOB, base):
        try:
            popen(args, creationflags=flags, **kw)
            return "powershell"
        except OSError:
            continue
    # PowerShell is blocked or missing: at least run the uninstaller itself.
    try:
        popen([p["unins"], "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
              creationflags=base, **kw)
        return "direct"
    except OSError:
        return ""
