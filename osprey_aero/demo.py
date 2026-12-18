"""
A pretend SOLIDWORKS, for trying the window without it.

Run with:  python run_osprey_aero.py --demo

It holds the twelve variables in memory, rebuilds instantly, and writes a
sample geometry file if one is pointed to with OSPREY_DEMO_STEP. The tests
use the same class.
"""

import os
import shutil
import time

from . import config
from .swlink import SolidWorksError


class DemoSession:
    last_saver = "demo"

    def __init__(self, visible=True, may_start=True):
        self.globals = {v.sw_name: float(v.default) for v in config.ALL_VARS}
        self.model = None
        self.opened_by_us = False
        self.read_only = True
        self.delay = float(os.environ.get("OSPREY_DEMO_DELAY", "0.2"))
        self.log = []

    def connect(self):
        time.sleep(self.delay)

    def find_open(self, path):
        return None

    def open_assembly(self, path, read_only=True):
        if path and not os.path.exists(path) and \
                not os.environ.get("OSPREY_DEMO_ANYPATH"):
            raise SolidWorksError("No file at:\n%s" % path)
        self.read_only = read_only
        self.model = object()
        self.opened_by_us = True
        self.log.append(("open", path, read_only))

    def read_globals(self):
        return dict(self.globals)

    def top_level_components(self):
        return [(None, "D15 Frame", False), (None, "Engine", False),
                (None, "Track", False), (None, "Straight Ground", False)]

    def read_sketch_constants(self):
        return {"yaw_offset": 100.0, "roll_headroom": 60.0}

    def write_globals(self, pairs):
        missing = []
        for name, value, unit in pairs:
            if name not in self.globals:
                missing.append(name)
            else:
                self.globals[name] = float(value)
        self.log.append(("write", [p[0] for p in pairs]))
        return missing

    def rebuild(self):
        time.sleep(self.delay)

    def save(self):
        if self.read_only:
            raise SolidWorksError("read only")

    def export_parasolid(self, out_path, exclude_names=(),
                         suppress_hidden=True, keep_only=""):
        sample = os.environ.get("OSPREY_DEMO_STEP")
        if not sample or not os.path.isfile(sample):
            with open(out_path, "wb") as fh:
                fh.write(b"demo")
        else:
            shutil.copyfile(sample, out_path)
        left = [n for _, n, _ in self.top_level_components()
                if any(n.lower().startswith(w.lower())
                       for w in exclude_names if w)
                or (keep_only and n.lower() != keep_only.strip().lower())]
        self.log.append(("export", out_path))
        return out_path, left

    def close(self, keep_open=False):
        self.log.append(("close", keep_open))
