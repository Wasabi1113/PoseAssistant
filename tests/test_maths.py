"""Pose maths and the limit checks. No SOLIDWORKS, no display."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from osprey_aero import config, maths, swlink

L, FRH, RRH = 86.69, 2.83, 3.82
BASE = dict(front_ride_height=5, rear_ride_height=5.99, roll_angle=0,
            frame_length=L, frh_height=FRH, rrh_height=RRH,
            roll_axis_height=-10, cog_vertical=20, cog_horizontal=43,
            ref_point_length=43.37, ref_point_height=20.55)


def main():
    print("pitch, offsets taken off first")
    for f, r, want in [(5, 20, -9.180), (8, 12, -1.989), (20, 5, 10.451)]:
        got = maths.pitch_angle(f, r, L, FRH, RRH)
        print("   front %-4s rear %-4s -> %+7.3f  %s"
              % (f, r, got, maths.attitude_word(got)))
        assert abs(got - want) < 1e-3, (f, r, got, want)

    print("\nlevel when rear is FRH to RRH higher than front")
    for f in (2, 5, 8):
        r = maths.level_rear_height(f, FRH, RRH)
        assert abs(maths.pitch_angle(f, r, L, FRH, RRH)) < 1e-12
    print("   level rear for front 5 is %.2f"
          % maths.level_rear_height(5, FRH, RRH))

    print("\nyaw window follows the sketch offset")
    for off, lo, hi in [(100, -99, 79), (140, -139, 39), (90, -89, 89)]:
        assert config.yaw_limits(off) == (lo, hi)
        for yaw, ok in [(lo - 1, False), (lo, True), (hi, True),
                        (hi + 1, False)]:
            w = maths.check_values(dict(BASE, yaw_angle=yaw),
                                   yaw_offset=off, roll_headroom=60)
            assert bool(w) != ok, (off, yaw, w)
        print("   offset %-4s -> %+5.0f to %+5.0f, endpoints allowed"
              % (off, lo, hi))

    print("\nroll guard follows the headroom")
    for head in (60, 40):
        lo, hi = config.roll_axis_limits(head)
        for val, ok in [(lo - 1, False), (lo, True), (hi + 1, False)]:
            w = maths.check_values(dict(BASE, yaw_angle=0,
                                        roll_axis_height=val),
                                   yaw_offset=100, roll_headroom=head)
            assert bool(w) != ok, (head, val, w)
        print("   headroom %-4s -> floor at %+6.1f" % (head, lo))

    print("\nthe sketch dimensions the equations actually drive")
    assert maths.roll_axis_dimension(-10, 60) == 50.0
    assert maths.roll_axis_dimension(-60, 60) == 0.01
    assert maths.yaw_sketch_dimension(0, 100) == 100.0
    assert maths.yaw_sketch_dimension(-90, 100) == 10.0
    print("   roll -10 -> 50,  roll -60 -> 0.01 guard,  yaw -90 -> 10")

    print("\nequation text round trips")
    for v in (0, -10, 43.37, 86.69, 2.83):
        text = '"X" = %s%s' % (swlink.format_number(v), "in")
        back = swlink._first_number(text.partition("=")[2])
        assert abs(back - v) < 1e-9, (v, text, back)
    assert swlink._first_number(' = - 10in') == -10.0
    print("   including the negative with a space, '= - 10in'")

    print("\ncomponent names lose their instance suffix")
    for raw, want in [("Track-<1>", "Track"), ("Track<1>", "Track"),
                      ("Straight Ground<2>", "Straight Ground")]:
        assert swlink._strip_instance(raw) == want
    print("   Track-<1> and Track<1> both become Track")

    print("\nclean set raises nothing")
    assert maths.check_values(BASE, yaw_offset=100, roll_headroom=60) == []

    print("\nackermann percent")
    a = maths.ackermann(15.74, 20.0, 60, 48)
    assert a["inside"] == "right" and abs(a["percent"] - 100) < 0.5, a
    assert abs(maths.ackermann(20.0, 20.0, 60, 48)["percent"]) < 1e-6
    b = maths.ackermann(-20.0, -15.74, 60, 48)
    assert b["inside"] == "left" and abs(b["percent"] - 100) < 0.5, b
    assert maths.ackermann(0, 0, 60, 48) is None
    print("   100 percent, 0 percent parallel, left turn mirrored")


    print("\nlinked steering")
    for drv, ang in (("left", 20.0), ("left", -20.0), ("right", 20.0), ("right", -12.0), ("left", 5.0)):
        oth = maths.linked_steer(drv, ang, 62, 48, 100)
        l, r = (ang, oth) if drv == "left" else (oth, ang)
        a = maths.ackermann(l, r, 62, 48)
        assert abs(a["percent"] - 100) < 0.05, (drv, ang, oth, a)
        assert (oth > 0) == (ang > 0)
        p0 = maths.linked_steer(drv, ang, 62, 48, 0)
        assert abs(p0 - ang) < 1e-9, p0
        p50 = maths.linked_steer(drv, ang, 62, 48, 50)
        l, r = (ang, p50) if drv == "left" else (p50, ang)
        assert abs(maths.ackermann(l, r, 62, 48)["percent"] - 50) < 0.05
    assert maths.linked_steer("left", 0, 62, 48) == 0.0
    # mirror: left wheel at +20 is the same geometry as right wheel at -20
    assert abs(maths.linked_steer("left", 20, 62, 48) + maths.linked_steer("right", -20, 62, 48)) < 1e-9
    print("   100, 50 and 0 percent hold for either wheel driving, both turn directions")

    print("\nmeasured limits")
def test_limits():
    ok = {"front_ride_height": 5, "rear_ride_height": 6, "roll_angle": 15,
          "yaw_angle": 40, "left_steer": 0, "right_steer": 0}
    assert maths.limit_problems(ok) == []
    assert maths.limit_problems(dict(ok, front_ride_height=0))
    assert maths.limit_problems(dict(ok, yaw_angle=90, roll_angle=0))
    assert maths.limit_problems(dict(ok, yaw_angle=45, roll_angle=-60))
    assert maths.limit_problems(dict(ok, yaw_angle=60, roll_angle=30))
    assert maths.limit_problems(dict(ok, left_steer=30))
    assert maths.limit_problems(dict(ok, yaw_angle=85, roll_angle=0)) == []
    assert maths.limit_problems(dict(ok, yaw_angle=0, roll_angle=-60)) == []
    print("   0 and 90 rejected, 85 and -60 allowed, combined rule holds")

    print("\nMATHS OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
