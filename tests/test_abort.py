"""Stopping a stuck job frees the program and ignores the late answer."""
import os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from osprey_aero import server

tmp = tempfile.mkdtemp()
store = server.Store(settings_path=os.path.join(tmp, "s.json"), cache_dir=tmp)
assert store.abort() is False, "nothing to stop when idle"

gate = threading.Event()
def stuck(emit):
    gate.wait(5)
    return {"ok": True, "data": {"late": True}}

assert store.start("capture", stuck)
assert store.job_state()["busy"]
assert store.abort() is True
st = store.job_state()
assert not st["busy"] and st["result"]["aborted"] and not st["result"]["ok"]

# A new job may start straight away, and the old one's answer is dropped.
assert store.start("connect", lambda emit: {"ok": True, "data": {"n": 1}})
gate.set()
time.sleep(0.4)
st = store.job_state()
assert not st["busy"] and st["result"]["name"] == "connect" and st["result"]["data"] == {"n": 1}, st
print("abort ok")
