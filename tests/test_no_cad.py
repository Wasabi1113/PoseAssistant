import os, shutil, sys, tempfile
here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(here, "tools"))
import check_no_cad as c

assert c.main(here) == 0, "the project itself must be clean"
d = tempfile.mkdtemp()
os.makedirs(os.path.join(d, "a", "b"))
for bad in ("a/b/Frame.SLDASM", "wing.step", "x/car.json"):
    p = os.path.join(d, bad)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").close()
    assert os.path.relpath(p, d) in c.scan(d), bad
open(os.path.join(d, "notes.txt"), "w").close()
assert "notes.txt" not in c.scan(d)
shutil.rmtree(d)
print("no cad check ok")
