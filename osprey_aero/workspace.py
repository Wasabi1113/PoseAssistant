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
