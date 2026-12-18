# Osprey Racing Pose Assistant

Drives the parametric aero SolidWorks assembly (yaw, roll, front/rear ride
height + 8 setup variables) from one window with a live, shaded 3D car.

## How it is built
- `osprey_aero/` Python package. A tiny local HTTP server (127.0.0.1 only,
  per-run token, Host/Origin checks) plus an Edge/Chrome `--app` window.
- `osprey_aero/web/` the UI: `index.html`, `style.css`, `app.js`,
  `viewer.js` (three.js), `orient.js` (auto orientation), `pose.js`
  (pose maths), `vendor/` (three.js, OpenCascade WASM STEP reader).
- `swlink.py` SolidWorks COM. Opens the assembly **read only**, never saves.
- `jobs.py` connect / apply / capture / export / diagnose.
- `demo.py` fake SolidWorks: `python run_osprey_aero.py --demo --anyway`.

## Live model
Capture exports a STEP; the browser reads it with OpenCascade, detects up
axis, length axis and nose from the geometry, and moves it with the same
pitch/roll/yaw/heave maths as the assembly. It is an approximation until
Apply + Capture. Flip toggles fix a mirrored direction once.

## Bundled Python
`python/` is a portable Windows Python 3.12 (python-build-standalone) with pywin32 unpacked into it, so the zip runs with no install. `Osprey Pose Assistant.bat` launches it. Nothing there is edited, so it can be replaced by any 3.12 x64 build.

## Steering
Left and right wheel steer are separate pose variables (`Left Steering Angle`, `Right Steering Angle`). Positive turns right. `maths.ackermann` and the Steering card compute percent Ackermann from the two angles, wheelbase and front track.

## Installer and updates
`installer/osprey.iss` (Inno Setup) builds the installer, `.github/workflows/release.yml` builds it on every `v*` tag and `osprey_aero/updater.py` offers it to running copies. See `RELEASING.md`.

## Tests
`python run_tests.py` (no SolidWorks needed).

## Still to do
STAR-CCM+ Replace Part macro (needs a recorded .java macro), part-name
rules, HPC pickup watcher.

## Keeping the car private

The program code is public. The car is not. CAD, meshes and simulation files stay on the team Google Drive and in each person's own local cache, never in this repo.

- `.gitignore` blocks all common CAD and model file types.
- `python run_tests.py` runs `tools/check_no_cad.py`, so the GitHub build stops before publishing if a model file got in.
- The installer leaves those file types out of what it packs.
- Never paste a Drive link or folder id into the code. Each person points the program at their own synced Drive folder in the app.
