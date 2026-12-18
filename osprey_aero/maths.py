"""Pose maths. No SOLIDWORKS needed, so this part is unit testable."""

import math


def pitch_angle(front_ride_height, rear_ride_height, frame_length,
                frh_height=0.0, rrh_height=0.0):
    """Chassis pitch in degrees. Positive is nose up.

    The two ride heights are taken at the extreme front and extreme rear
    points of the frame. Those points sit at different heights on the
    chassis, FRH Height and RRH Height above the datum line, so each offset
    comes off before the angle is taken.
    """
    if not frame_length or frame_length <= 0:
        return None
    front_datum = front_ride_height - (frh_height or 0.0)
    rear_datum = rear_ride_height - (rrh_height or 0.0)
    return math.degrees(math.atan((front_datum - rear_datum) / frame_length))


def extreme_point_angle(front_ride_height, rear_ride_height, frame_length):
    """Angle of the line joining the two extreme frame points."""
    if not frame_length or frame_length <= 0:
        return None
    return math.degrees(
        math.atan((front_ride_height - rear_ride_height) / frame_length)
    )


def level_rear_height(front_ride_height, frh_height, rrh_height):
    """Rear ride height that makes the chassis level for a given front."""
    return front_ride_height - (frh_height or 0.0) + (rrh_height or 0.0)


def attitude_word(pitch):
    if pitch is None:
        return ""
    if abs(pitch) < 1e-9:
        return "level"
    return "nose up" if pitch > 0 else "nose down"


def roll_axis_dimension(roll_axis_height, headroom=None):
    """The driven dimension the sketch uses, matching the IIF guard."""
    from . import config
    if headroom is None:
        headroom = config.ROLL_HEADROOM
    value = (roll_axis_height or 0.0) + float(headroom)
    return 0.01 if value <= 0 else value


def yaw_sketch_dimension(yaw_angle, offset=None):
    """The driven angle the yaw sketch uses."""
    from . import config
    if offset is None:
        offset = config.YAW_SKETCH_OFFSET
    return float(offset) + (yaw_angle or 0.0)


def check_values(values, yaw_offset=None, roll_headroom=None):
    """Return a list of warnings. Empty list means everything looks fine.

    values is a dict keyed the same way as config.BY_KEY. yaw_offset and
    roll_headroom come from the sketches, read out of the assembly when the
    program connects.
    """
    from . import config

    yaw_offset = (config.YAW_SKETCH_OFFSET if yaw_offset is None
                  else float(yaw_offset))
    roll_headroom = (config.ROLL_HEADROOM if roll_headroom is None
                     else float(roll_headroom))

    # Limits that move with the sketches rather than sitting in the table.
    yaw_low, yaw_high = config.yaw_limits(yaw_offset)
    roll_low, roll_high = config.roll_axis_limits(roll_headroom)
    live = {
        "yaw_angle": (yaw_low, yaw_high),
        "roll_axis_height": (roll_low, roll_high),
    }

    warnings = []
    for key, raw in values.items():
        var = config.BY_KEY.get(key)
        if var is None or raw is None:
            continue
        low, high = live.get(key, (var.minimum, var.maximum))
        if low is not None and raw < low:
            warnings.append(
                "%s is %.3f, below the lowest safe value of %.3f."
                % (var.label, raw, low)
            )
        if high is not None and raw > high:
            warnings.append(
                "%s is %.3f, above the highest safe value of %.3f."
                % (var.label, raw, high)
            )

    yaw = values.get("yaw_angle")
    if yaw is not None:
        dim = yaw_sketch_dimension(yaw, yaw_offset)
        # Strictly outside, so the endpoints the margin allows stay usable.
        eps = 1e-9
        if dim < config.SAFE_MARGIN - eps or dim > 180.0 - config.SAFE_MARGIN + eps:
            warnings.append(
                "Yaw of %.2f drives the sketch angle to %.2f degrees. "
                "SOLIDWORKS flips the angle near 0 and 180, so the car may "
                "swing the wrong way." % (yaw, dim)
            )

    roll_axis = values.get("roll_axis_height")
    if roll_axis is not None:
        if roll_axis_dimension(roll_axis, roll_headroom) <= 0.02:
            warnings.append(
                "Roll Axis Height of %.3f collapses the roll sketch. "
                "Keep it above %.1f." % (roll_axis, -roll_headroom)
            )

    length = values.get("frame_length")
    if length is not None and length <= 0:
        warnings.append("Total length of frame must be above zero.")

    return warnings


def ackermann(left, right, wheelbase, track):
    """How much Ackermann the two wheel angles add up to.

    Positive angles turn right. Returns a dict with the inside and outside
    angle, the angle the outside wheel should have for 100 percent Ackermann,
    the actual and ideal difference, and the percent. Returns None when the
    wheels are straight or the car dimensions are missing.
    """
    import math
    if left is None or right is None or not wheelbase or not track:
        return None
    if abs(left) < 1e-6 and abs(right) < 1e-6:
        return None
    turn_right = (left + right) >= 0
    inner, outer = (right, left) if turn_right else (left, right)
    # Work with positive numbers, the side only decides which wheel is inside.
    i, o = abs(inner), abs(outer)
    cot = lambda a: 1.0 / math.tan(math.radians(a))
    if i < 1e-6:
        return None
    ideal_o = math.degrees(math.atan(1.0 / (cot(i) + track / float(wheelbase))))
    ideal_diff = i - ideal_o
    diff = i - o
    pct = None if ideal_diff < 1e-6 else 100.0 * diff / ideal_diff
    return {"inside": "right" if turn_right else "left",
            "inner": i, "outer": o, "ideal_outer": ideal_o,
            "diff": diff, "ideal_diff": ideal_diff, "percent": pct}


def _ideal_outer(inner, wheelbase, track):
    import math
    cot = 1.0 / math.tan(math.radians(inner))
    return math.degrees(math.atan(1.0 / (cot + track / float(wheelbase))))


def _outer_from_inner(inner, wheelbase, track, pct):
    """Outside wheel angle for a given inside angle (both positive degrees).
    pct is the same percent that ackermann() reports: 100 is the true
    Ackermann angle, 0 is parallel steer."""
    if inner < 1e-9:
        return 0.0
    p = pct / 100.0
    return inner - p * (inner - _ideal_outer(inner, wheelbase, track))


def linked_steer(driver, angle, wheelbase, track, pct=100.0):
    """The other front wheel when the two are tied together like a rack.

    driver is "left" or "right", the wheel you set. angle is its signed angle,
    positive turns right. Returns the other wheel's signed angle. pct is the
    Ackermann percent, 0 to 100. With no wheelbase or track it returns the
    same angle (parallel steer).
    """
    if not wheelbase or not track or abs(angle) < 1e-9:
        return 0.0 if abs(angle) < 1e-9 else angle
    pct = max(0.0, min(100.0, float(pct)))
    a = abs(angle)
    turn_right = angle > 0
    # Which wheel is inside the turn: the right one when turning right.
    driver_inside = (driver == "right") == turn_right
    if driver_inside:
        other = _outer_from_inner(a, wheelbase, track, pct)
    else:
        lo, hi = a, 89.999
        if _outer_from_inner(hi, wheelbase, track, pct) < a:
            other = hi
        else:
            for _ in range(80):
                mid = 0.5 * (lo + hi)
                if _outer_from_inner(mid, wheelbase, track, pct) < a:
                    lo = mid
                else:
                    hi = mid
            other = 0.5 * (lo + hi)
    return other if turn_right else -other


def limit_problems(values):
    """Plain sentences for every pose value outside what the assembly can
    solve. Empty list means fine. values is keyed like config.BY_KEY."""
    from . import config
    out = []
    for v in config.POSE_VARS:
        x = values.get(v.key)
        if x is None:
            continue
        if v.minimum is not None and x < v.minimum:
            out.append("%s %.2f is below the lowest the assembly solves, %.2f %s."
                       % (v.label, x, v.minimum, v.unit))
        if v.maximum is not None and x > v.maximum:
            out.append("%s %.2f is above the highest tested, %.2f %s."
                       % (v.label, x, v.maximum, v.unit))
    yaw, roll = values.get("yaw_angle"), values.get("roll_angle")
    if yaw is not None and roll is not None:
        used = abs(yaw) / config.YAW_MAX + abs(roll) / config.ROLL_MAX
        if used > 1.0 + 1e-9:
            out.append("Yaw %.1f with roll %.1f together is past what the mates "
                       "solve. Keep |yaw|/%.0f + |roll|/%.0f at or under 1 "
                       "(now %.2f)." % (yaw, roll, config.YAW_MAX,
                                        config.ROLL_MAX, used))
    return out
