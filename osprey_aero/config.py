"""
THE ONLY FILE YOU MIGHT EVER EDIT, AND MOSTLY YOU WILL NOT NEED TO.

It is a list. Each line in the list describes one number the program can
read and write in SOLIDWORKS. That is all it is.

One line looks like this:

    Var("cog_vertical",          <- a short name only the program uses
        "COG Vertical",          <- the global variable name in SOLIDWORKS,
                                    spelled exactly the same
        "COG, up from the datum",<- what the window prints next to the box
        "in",                    <- in or deg
        "Centre of gravity",     <- which grey box it sits in
        "Measured up from ...",  <- the grey help text
        minimum=0.0,             <- optional, warns below this
        default=20.00)           <- what the box shows before it reads the file

To add a new variable later, copy a line, change the six pieces, done. The
setup screen, the safety checks and the writing all pick it up on their
own. Nothing else in the program needs touching.

The two numbers at the bottom are not SOLIDWORKS variables. They are the
constants baked into your sketches. The program reads them out of the
assembly by itself, so the values here are only a fallback.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass
class Var:
    key: str
    sw_name: str
    label: str
    unit: str
    group: str
    note: str
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    default: float = 0.0


# ---------------------------------------------------------------------
# Set up once, when you point the program at a new car
# ---------------------------------------------------------------------
SETUP_VARS = [
    Var("ref_point_length", "Reference Point Length",
        "Datum, forward from Mid Origin", "in", "Datum",
        "Moves the datum origin forward from Mid Origin.",
        minimum=0.0, default=43.37),
    Var("ref_point_height", "Reference Point Height",
        "Datum, down from Mid Origin", "in", "Datum",
        "Moves the datum origin down from Mid Origin.",
        minimum=0.0, default=20.55),

    Var("cog_horizontal", "COG Horizontal",
        "COG, back from the datum", "in", "Centre of gravity",
        "Measured back along the car from the datum origin.",
        minimum=0.0, default=43.00),
    Var("cog_vertical", "COG Vertical",
        "COG, up from the datum", "in", "Centre of gravity",
        "Measured up from the datum origin.",
        minimum=0.0, default=20.00),

    Var("frh_height", "FRH Height",
        "Front ride height point, up from the datum", "in",
        "Ride height points",
        "How far the extreme front frame point sits above the datum line.",
        default=2.83),
    Var("rrh_height", "RRH Height",
        "Rear ride height point, up from the datum", "in",
        "Ride height points",
        "How far the extreme rear frame point sits above the datum line.",
        default=3.82),
    Var("frame_length", "Total length of frame",
        "Horizontal span between the two points", "in",
        "Ride height points",
        "Horizontal distance between the front and rear ride height points.",
        minimum=0.001, default=86.69),

    Var("roll_axis_height", "Roll Axis Height",
        "Roll axis, from the COG", "in", "Roll axis",
        "Negative puts the roll axis below the COG. The sketch adds its "
        "headroom on top, so anything at or below minus the headroom will "
        "not solve.",
        default=-10.0),
]


# ---------------------------------------------------------------------
# Changed per run
# ---------------------------------------------------------------------
POSE_VARS = [
    Var("front_ride_height", "Front Ride Height",
        "Front ride height", "in", "Pose",
        "Ground to the extreme front frame point. 0 breaks the model, so it "
        "stops at 0.25.",
        minimum=0.25, maximum=20.0, default=5.0),
    Var("rear_ride_height", "Rear Ride Height",
        "Rear ride height", "in", "Pose",
        "Ground to the extreme rear frame point. 0 breaks the model, so it "
        "stops at 0.25.",
        minimum=0.25, maximum=20.0, default=5.99),
    Var("roll_angle", "Roll Angle",
        "Roll (tilt)", "deg", "Pose",
        "Positive leans the car to the right. Roll and yaw together have a "
        "joint limit, see the note under the pose boxes.",
        minimum=-60.0, maximum=60.0, default=0.0),
    Var("yaw_angle", "Yaw Angle",
        "Yaw", "deg", "Pose",
        "Positive turns the nose to the right. The safe window comes from "
        "the offset in your Yaw sketch and is shown on the setup tab. "
        "Tested in your assembly up to 85 either way, 90 breaks the mates.",
        minimum=-85.0, maximum=85.0, default=0.0),
    Var("left_steer", "Left Steering Angle",
        "Left wheel steer", "deg", "Pose",
        "Positive turns the left front wheel to the right, negative to the "
        "left. Left and right are set separately so any Ackermann works.",
        minimum=-45.0, maximum=25.0, default=0.0),
    Var("right_steer", "Right Steering Angle",
        "Right wheel steer", "deg", "Pose",
        "Positive turns the right front wheel to the right, negative to the "
        "left.",
        minimum=-45.0, maximum=45.0, default=0.0),
]

# Measured in the real assembly (Dec 2026) by changing one value at a time and
# reading What's Wrong. Past these the old "Pitch,Roll Aero Vehicle Model"
# subassembly or the mates stop solving, and a model that has failed stays
# broken until it is closed without saving.
#   front and rear ride height: 0 fails, 0.25 to 20 passed
#   roll: -60 and 60 passed with yaw 0
#   yaw: 85 and -85 passed with roll 0, 90 failed
#   left steer: -45 to 25 passed, 30 failed. right steer: -45 to 45 passed
#   together: yaw 45 with roll -60 failed, yaw 60 with roll 30 failed,
#   yaw 40 with roll 15 passed. |yaw|/85 + |roll|/60 <= 1 fits all of those.
YAW_MAX = 85.0
ROLL_MAX = 60.0

ALL_VARS = SETUP_VARS + POSE_VARS
BY_KEY = {v.key: v for v in ALL_VARS}
BY_SW_NAME = {v.sw_name: v for v in ALL_VARS}


# ---------------------------------------------------------------------
# Constants baked into the sketches, not SOLIDWORKS variables.
# The program reads these out of the assembly. These are the fallback.
# ---------------------------------------------------------------------
YAW_SKETCH_OFFSET = 100.0   # the number added in "D1@Yaw sketch"
ROLL_HEADROOM = 60.0        # the number added inside the Roll_Height IIF
SAFE_MARGIN = 1.0           # how far to stay clear of a sketch flipping


def yaw_limits(offset=None, margin=None):
    """Lowest and highest yaw that keeps the sketch angle away from 0 and 180.

    With an offset of 100 this gives minus 99 up to 79.
    """
    offset = YAW_SKETCH_OFFSET if offset is None else float(offset)
    margin = SAFE_MARGIN if margin is None else float(margin)
    return (-(offset - margin), 180.0 - offset - margin)


def roll_axis_limits(headroom=None, margin=None):
    """Lowest roll axis height that still lets the roll sketch solve."""
    headroom = ROLL_HEADROOM if headroom is None else float(headroom)
    margin = SAFE_MARGIN if margin is None else float(margin)
    return (-(headroom - margin), 20.0)


# ---------------------------------------------------------------------
# Parasolid export
# ---------------------------------------------------------------------
DEFAULT_EXPORT_EXCLUDES = ["Track", "Straight Ground", "Cornering Ground"]

# Where the meshed sims go for the cluster to pick up. Only a default, the
# export page lets you point anywhere.
PRE_RUN_FOLDER = (
    r"H:\Shared drives\Osprey Racing\2026-2027 Osprey Racing Season"
    r"\Design\27-10000 Chassis Systems\27-11000 Aerodynamics"
    r"\Simulations\Pre-Run Simulations"
)

EXPORT_FORMATS = {
    "Parasolid binary  (.x_b)": ".x_b",
    "Parasolid text  (.x_t)": ".x_t",
    "STEP  (.step)": ".step",
    "IGES  (.iges)": ".iges",
    "STL mesh  (.stl)": ".stl",
    "3MF mesh  (.3mf)": ".3mf",
    "ACIS  (.sat)": ".sat",
}

# Kept so older settings files still load.
PARASOLID_FORMATS = EXPORT_FORMATS
