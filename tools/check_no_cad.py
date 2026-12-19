"""Fails if any CAD, mesh or simulation file is in this project folder.

The team's car geometry lives only on the shared Google Drive and in each
person's local cache. It must never be committed, packed into the
installer or released. This runs with the tests, so the GitHub build stops
before anything is published.

Usage:  python tools/check_no_cad.py
"""
import os
import sys

BAD_EXT = {
    ".sldprt", ".sldasm", ".slddrw", ".sldlfp", ".step", ".stp", ".iges", ".igs",
    ".stl", ".3mf", ".obj", ".glb", ".gltf", ".fbx", ".dae", ".ply", ".3dm",
    ".x_t", ".x_b", ".sat", ".sab", ".dxf", ".dwg", ".prt", ".asm", ".drw",
    ".catpart", ".catproduct", ".ipt", ".iam", ".f3d", ".jt", ".brep",
    ".sim", ".cgns", ".vtk", ".vtu", ".ccm", ".ccmp",
}
BAD_NAMES = {"car.json", "car.step", "pose.json", "geometry.json", "car_mesh.bin"}
SKIP_DIRS = {".git", "python", "__pycache__", "dist", "node_modules"}


def scan(root):
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            low = name.lower()
            if os.path.splitext(low)[1] in BAD_EXT or low in BAD_NAMES:
                found.append(os.path.relpath(os.path.join(folder, name), root))
    return found


def main(root=None):
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    found = scan(root)
    if found:
        print("CAD or model files found in the project. Remove them and keep them on the Drive:")
        for f in found:
            print("  " + f)
        return 1
    print("No CAD or model files in the project.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
