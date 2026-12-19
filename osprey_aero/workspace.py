"""Leaves small files in the shared Osprey workspace for the other programs.

The launcher starts this program with OSPREY_WORKSPACE set. When the
variable is missing (started by hand) nothing is written.
"""
import json
import os
import time

from . import version


def folder():
    path = os.environ.get("OSPREY_WORKSPACE", "").strip()
    if not path:
        return ""
    return os.path.join(path, "shared")


CAR_MESH_LIMIT = 200 * 1024 * 1024


def game_folder():
    """Where the game looks for the team car. The launcher's folder when it
    started this program, otherwise the usual place in Documents."""
    return folder() or os.path.join(os.path.expanduser("~"), "Documents",
                                    "Osprey Aero Workspace", "shared")


def publish_car_mesh(data):
    """Write shared/car_mesh.bin for Driver View. Returns (ok, path or reason).
    The file stays on this PC and the shared workspace, never in a repo."""
    if not isinstance(data, (bytes, bytearray)) or data[:4] != b"OCAR" or len(data) < 16:
        return False, "That is not a car file."
    if len(data) > CAR_MESH_LIMIT:
        return False, "The car is too heavy. Capture it at Draft quality."
    shared = game_folder()
    try:
        os.makedirs(shared, exist_ok=True)
        tmp = os.path.join(shared, "car_mesh.bin.tmp")
        with open(tmp, "wb") as fh:
            fh.write(data)
        path = os.path.join(shared, "car_mesh.bin")
        os.replace(tmp, path)
        return True, path
    except OSError as exc:
        return False, "Could not write to %s (%s)." % (shared, exc.strerror or exc)


def publish_pose(values):
    """Atomically write shared/pose.json. Returns True if it was written."""
    shared = folder()
    if not shared or not isinstance(values, dict):
        return False
    pose = {}
    for key, val in values.items():
        try:
            pose[str(key)] = float(val)
        except (TypeError, ValueError):
            continue
    doc = {"schema": 1, "app": "pose-assistant", "version": version.__version__,
           "time": time.time(), "pose": pose}
    try:
        os.makedirs(shared, exist_ok=True)
        tmp = os.path.join(shared, "pose.json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        os.replace(tmp, os.path.join(shared, "pose.json"))
        return True
    except OSError:
        return False
