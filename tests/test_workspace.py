import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from osprey_aero import workspace

os.environ.pop("OSPREY_WORKSPACE", None)
assert workspace.publish_pose({"yaw": 1}) is False
d = tempfile.mkdtemp()
os.environ["OSPREY_WORKSPACE"] = d
assert workspace.publish_pose({"yaw": "1.5", "roll": 2, "bad": "x"}) is True
doc = json.load(open(os.path.join(d, "shared", "pose.json")))
assert doc["schema"] == 1 and doc["pose"] == {"yaw": 1.5, "roll": 2.0}, doc
assert not os.path.exists(os.path.join(d, "shared", "pose.json.tmp"))
print("workspace ok")
