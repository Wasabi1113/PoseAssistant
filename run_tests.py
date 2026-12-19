"""Runs every test. Needs no SOLIDWORKS and no screen."""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = ["tests/test_maths.py", "tests/test_swget.py",
         "tests/test_server_api.py", "tests/test_updater.py",
         "tests/test_workspace.py", "tests/test_no_cad.py", "tests/test_selfremove.py", "tests/test_iss.py", "tests/test_abort.py", "tests/test_car_mesh.py"]


def main():
    failed = []
    for t in TESTS:
        print("=" * 64)
        print(t)
        print("=" * 64)
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, t)],
                           cwd=HERE)
        if r.returncode:
            failed.append(t)
        print()
    if failed:
        print("FAILED:", ", ".join(failed))
        return 1
    print("ALL TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
