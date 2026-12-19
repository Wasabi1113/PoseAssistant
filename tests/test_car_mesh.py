"""Sending the car to the driving game writes one file in the workspace."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from osprey_aero import workspace

tmp = tempfile.mkdtemp()
os.environ["OSPREY_WORKSPACE"] = tmp
good = b"OCAR" + b"\x01\0\0\0" + b"\x02\0\0\0" + b"{}" + b"\0\0" + b"\0" * 8
ok, path = workspace.publish_car_mesh(good)
assert ok and path == os.path.join(tmp, "shared", "car_mesh.bin") and open(path, "rb").read() == good
assert not os.path.exists(path + ".tmp")
assert workspace.publish_car_mesh(b"not a car at all....")[0] is False
assert workspace.publish_car_mesh("text")[0] is False
old = workspace.CAR_MESH_LIMIT; workspace.CAR_MESH_LIMIT = 10
assert workspace.publish_car_mesh(good)[0] is False
workspace.CAR_MESH_LIMIT = old
del os.environ["OSPREY_WORKSPACE"]
assert workspace.game_folder().endswith(os.path.join("Osprey Aero Workspace", "shared"))
print("car mesh ok")
