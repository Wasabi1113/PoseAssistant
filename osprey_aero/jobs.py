"""
The slow work. Each job talks to SOLIDWORKS, reports progress as it goes,
and hands back a plain dictionary the window can show.

Nothing in here knows about the web page. The server runs one job at a time
on a worker thread and passes in an emit function for progress lines.
"""

import os
import traceback

from . import config, maths
from .swlink import Session, SolidWorksError, diagnose


class JobFailed(Exception):
    """Carries the text the person should read."""


def _session(opts, factory=None):
    make = factory or Session
    return make(visible=not opts.get("hidden", False),
                may_start=opts.get("may_start", True))


def _guard(fn):
    """Turn any failure into text, and never let a thread die silently."""
    def run(*args, **kwargs):
        try:
            return {"ok": True, "error": None, "data": fn(*args, **kwargs)}
        except JobFailed as exc:
            return {"ok": False, "error": str(exc), "data": {}}
        except SolidWorksError as exc:
            return {"ok": False, "error": str(exc), "data": {}}
        except Exception:
            return {"ok": False,
                    "error": traceback.format_exc(limit=4), "data": {}}
    run.__name__ = fn.__name__
    return run


def _need_path(opts):
    path = (opts.get("assembly") or "").strip()
    if not path:
        raise JobFailed("Pick your assembly first, on the Assembly page.")
    return path


def _open(s, opts, emit):
    path = _need_path(opts)
    emit("Looking for a running SOLIDWORKS.")
    s.connect()
    if s.find_open(path) is not None:
        emit("Already open in SOLIDWORKS, using that copy.")
    else:
        seen = getattr(s, "last_open_list", [])
        emit("Not among the %d open documents. Opening it read only. On a "
             "shared drive this can take a few minutes." % len(seen))
    s.open_assembly(path, opts.get("read_only", True))
    return path


@_guard
def connect(opts, emit, factory=None):
    s = _session(opts, factory)
    _open(s, opts, emit)
    emit("Reading the global variables.")
    found = s.read_globals()
    emit("Reading the components.")
    comps = [{"name": n, "hidden": bool(h)}
             for _, n, h in s.top_level_components()]
    emit("Reading the sketch constants (stops after 20 seconds on a big assembly).")
    try:
        constants = s.read_sketch_constants()
    except Exception:
        constants = {}
    s.close(keep_open=opts.get("keep_open", False))
    known = set(config.BY_SW_NAME)
    emit("Read %d variables and %d components." % (len(found), len(comps)))
    return {
        "found": found,
        "components": comps,
        "constants": constants or {},
        "unknown": sorted(n for n in found if n not in known),
        "missing": [v.sw_name for v in config.ALL_VARS
                    if v.sw_name not in found],
    }


@_guard
def apply_values(opts, emit, keys, values, factory=None):
    """Write some of the variables into the assembly and rebuild."""
    var_list = [config.BY_KEY[k] for k in keys if k in config.BY_KEY]
    bad = [v.label for v in var_list if values.get(v.key) is None]
    if bad:
        raise JobFailed("These boxes are empty or not numbers: %s."
                        % ", ".join(bad))
    pose_vals = {v.key: float(values[v.key]) for v in var_list
                 if v.group == "Pose"}
    problems = maths.limit_problems(pose_vals)
    if problems:
        raise JobFailed("Not applied, nothing was changed in SOLIDWORKS:\n\n"
                        + "\n".join(problems))
    s = _session(opts, factory)
    _open(s, opts, emit)
    emit("Writing the values.")
    missing = s.write_globals(
        [(v.sw_name, float(values[v.key]), v.unit) for v in var_list])
    emit("Rebuilding. This is the slow part.")
    s.rebuild()
    if opts.get("save_file") and not opts.get("read_only", True):
        s.save()
    after = s.read_globals()
    s.close(keep_open=opts.get("keep_open", False))
    pitch = _pitch(after)
    emit("Applied.%s" % ("" if pitch is None else
                         " Pitch %+.3f deg, %s."
                         % (pitch, maths.attitude_word(pitch))))
    return {"missing": missing, "globals": after, "pitch": pitch}


def _pitch(found):
    def get(key):
        return found.get(config.BY_KEY[key].sw_name)
    front, rear = get("front_ride_height"), get("rear_ride_height")
    length = get("frame_length")
    if front is None or rear is None or not length:
        return None
    return maths.pitch_angle(front, rear, length,
                             get("frh_height") or 0.0,
                             get("rrh_height") or 0.0)


@_guard
def capture(opts, emit, out_path, factory=None):
    """Have SOLIDWORKS write a STEP of the car as it stands, for the viewer.

    Also reads the variables back so the viewer knows which pose is baked
    into the geometry and can move the car relative to it.
    """
    s = _session(opts, factory)
    _open(s, opts, emit)
    emit("Asking SOLIDWORKS for a STEP of everything in the assembly. "
         "Nothing is hidden or suppressed, so the model does not rebuild. "
         "The viewer separates the track and ground from the car.")
    written, left_out = s.export_parasolid(out_path, (), suppress_hidden=False,
                                           keep_only="")
    globals_now = s.read_globals()
    s.close(keep_open=opts.get("keep_open", False))
    size = os.path.getsize(written) if os.path.isfile(written) else 0
    emit("Got it, %.1f MB. Left out: %s." % (
        size / 1048576.0, ", ".join(left_out) or "nothing"))
    return {"path": written, "size": size, "left_out": left_out,
            "globals": globals_now, "saver": getattr(s, "last_saver", None)}


def export_name(opts, values):
    name = (opts.get("name") or "").strip() or "osprey_car"
    if opts.get("stamp", True):
        name += "_yaw%+.1f_roll%+.1f_fr%.2f_rr%.2f" % (
            values.get("yaw_angle") or 0, values.get("roll_angle") or 0,
            values.get("front_ride_height") or 0,
            values.get("rear_ride_height") or 0)
        name = name.replace(".", "p").replace("+", "pos").replace("-", "neg")
    ext = config.EXPORT_FORMATS.get(opts.get("fmt"), ".x_b")
    return name + ext


@_guard
def export_file(opts, emit, values, factory=None):
    path = _need_path(opts)
    folder = (opts.get("export_dir") or "").strip() or os.path.dirname(path)
    if not os.path.isdir(folder):
        raise JobFailed(
            "That folder does not exist or is not reachable:\n\n%s\n\nIf it "
            "is the shared drive, check it is mounted." % folder)
    out_path = os.path.join(folder, export_name(opts, values))
    s = _session(opts, factory)
    _open(s, opts, emit)
    excludes = [x.strip() for x in str(opts.get("excludes", "")).split(",")]
    emit("Exporting to %s" % os.path.basename(out_path))
    written, left_out = s.export_parasolid(
        out_path, excludes, suppress_hidden=opts.get("drop_hidden", True),
        keep_only=str(opts.get("car_component", "") or "").strip())
    s.close(keep_open=opts.get("keep_open", False))
    size = os.path.getsize(written) if os.path.isfile(written) else 0
    emit("Written: %s" % os.path.basename(written))
    return {"path": written, "size": size, "left_out": left_out}


@_guard
def run_diagnosis(opts, emit):
    emit("Running diagnosis.")
    rows = diagnose(opts.get("assembly", ""),
                    want_hidden=opts.get("hidden", False))
    return {"rows": [{"ok": ok, "label": label, "detail": detail}
                     for ok, label, detail in rows]}
