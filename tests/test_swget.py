import os, sys
sys.path.insert(0, os.path.abspath("."))
from osprey_aero.swlink import sw_get, Session, SolidWorksError

class PropStyle:
    """Like a COM propget: the attribute IS the value."""
    GetEquationMgr = "the-manager"
    GetCount = 11

class MethodStyle:
    """Like a COM method: the attribute is callable."""
    def GetEquationMgr(self):
        return "the-manager"

class Boom:
    def GetEquationMgr(self):
        raise RuntimeError("member not found")

class WithArgs:
    def GetRootComponent3(self, resolve):
        return ("root", resolve)

print("property style  ->", repr(sw_get(PropStyle(), "GetEquationMgr")))
assert sw_get(PropStyle(), "GetEquationMgr") == "the-manager"
assert sw_get(PropStyle(), "GetCount") == 11

print("method style    ->", repr(sw_get(MethodStyle(), "GetEquationMgr")))
assert sw_get(MethodStyle(), "GetEquationMgr") == "the-manager"

got = sw_get(Boom(), "GetEquationMgr")
print("callable that raises -> falls back to the bound attribute:", callable(got))
assert callable(got)

print("with args       ->", sw_get(WithArgs(), "GetRootComponent3", True))
assert sw_get(WithArgs(), "GetRootComponent3", True) == ("root", True)

try:
    sw_get(PropStyle(), "NotThere")
except AttributeError as e:
    print("missing member   -> AttributeError, as it should be")
else:
    raise SystemExit("should have raised")

# ---------------------------------------------------------------- saving
#
# The export died on "Type mismatch". SaveAs on the extension has been
# superseded twice and the argument list moved each time, so the session
# walks the shapes until one answers. These stand in for the builds.

class _TypeMismatch(Exception):
    pass


class _Ext:
    """An extension that only knows one of the three spellings."""

    def __init__(self, knows):
        self.knows = knows
        self.calls = []

    def _try(self, name, args):
        self.calls.append(name)
        if name != self.knows:
            raise _TypeMismatch("Type mismatch.")
        return True

    def SaveAs3(self, *a):
        return self._try("SaveAs3", a)

    def SaveAs2(self, *a):
        return self._try("SaveAs2", a)

    def SaveAs(self, *a):
        if self.knows == "SaveAs" and a[3] is None:
            raise _TypeMismatch("Type mismatch.")   # the bare-None bug
        return self._try("SaveAs", a)


class _Model:
    def __init__(self, ext):
        self.Extension = ext

    def SaveAs4(self, *a):
        raise _TypeMismatch("Type mismatch.")

    def SaveAs3(self, *a):
        raise _TypeMismatch("Type mismatch.")

    def SaveAs(self, *a):
        raise _TypeMismatch("Type mismatch.")


def _session(ext):
    s = Session()
    s._com = type("c", (), {"VT_BYREF": 16384, "VT_I4": 3, "VT_DISPATCH": 9})
    s._variant = lambda kind, val: ("variant", kind, val)
    s.model = _Model(ext)
    return s


print()
for build in ("SaveAs3", "SaveAs2", "SaveAs"):
    ext = _Ext(build)
    sess = _session(ext)
    assert sess._save_as("C:\\nowhere\\out.x_b") is True
    assert sess.last_saver.endswith(build), sess.last_saver
    print("a build that only has %-7s -> found it after %d tries"
          % (build, len(ext.calls)))

ext = _Ext("SaveAs3")
sess = _session(ext)
sess._save_as("a.x_b")
first = len(ext.calls)
sess._save_as("b.x_b")          # second export, same session
assert len(ext.calls) - first == 1, ext.calls
print("the winning shape is remembered, so later exports go straight to it")

sess = _session(_Ext("nothing works"))
try:
    sess._save_as("C:\\nowhere\\out.x_b")
except SolidWorksError as err:
    text = str(err)
    assert "Type mismatch" in text and "SaveAs4" in text, text
    print("when every route fails the error names each one it tried")
else:
    raise SystemExit("should have raised")


# ------------------------------------------------------- framing a picture
#
# Zoom to fit framed the wind tunnel, so the car was three pixels wide and
# before and after looked identical. The tunnel gets hidden first now.

class _Comp:
    def __init__(self, name):
        self.name = name
        self.Visible = 1


def _picture_session(names):
    sess = _session(_Ext("SaveAs3"))
    comps = [_Comp(n) for n in names]
    sess.top_level_components = lambda: [(c, c.name, False) for c in comps]
    sess._redraw_screen = lambda: None
    return sess, comps


sess, comps = _picture_session(
    ["Track", "Straight Ground", "Domain-1", "Static Assembly", "Wheels"])
put_back = sess._hide_for_picture(None)
assert put_back == [], "no list means hide nothing"

put_back = sess._hide_for_picture(["track", "ground", "domain"])
hidden = [c.name for c in comps if c.Visible == 0]
assert hidden == ["Track", "Straight Ground", "Domain-1"], hidden
assert [c.name for c in comps if c.Visible == 1] == ["Static Assembly",
                                                     "Wheels"]
print()
print("for a picture it hides %s" % ", ".join(hidden))

sess._show_again(put_back)
assert all(c.Visible == 1 for c in comps), "the tunnel never came back"
print("and puts every one of them back afterwards")


# ------------------------------------------------- never lock the shared file
#
# The old defaults opened the assembly with write access, saved it after
# every change and left it open. That is what put "opened for write access
# by Tseng" in front of everyone else, and it wrote the pose into the file.

import tempfile


class _App:
    def __init__(self):
        self.flags = None
        self.closed = []

    GetFirstDocument2 = None

    def OpenDoc6(self, path, kind, flags, cfg, e1, e2):
        self.flags = flags
        return type("Doc", (), {"GetTitle": "car.SLDASM"})()

    def CloseDoc(self, title):
        self.closed.append(title)


tmpfile = tempfile.NamedTemporaryFile(suffix=".SLDASM", delete=False).name
sess = _session(_Ext("SaveAs3"))
sess.app = _App()
sess.open_assembly(tmpfile)
assert sess.app.flags & 2, "not opened read only: %r" % sess.app.flags
print()
print("opens read only by default, flags %d" % sess.app.flags)

try:
    sess.save()
except SolidWorksError as err:
    assert "read only" in str(err)
    print("and refuses to save, saying why")
else:
    raise SystemExit("a read only open must not save")

sess.close()
assert sess.app.closed == ["car.SLDASM"], sess.app.closed
print("lets go of the file when the job is done")

sess2 = _session(_Ext("SaveAs3"))
sess2.app = _App()
sess2.open_assembly(tmpfile, read_only=False)
assert not sess2.app.flags & 2
print("read only can be turned off if somebody really wants write access")

mine = _session(_Ext("SaveAs3"))
mine.app = _App()
mine.model = type("Doc", (), {"GetTitle": "yours.SLDASM"})()
mine.opened_by_us = False
mine.close()
assert mine.app.closed == [], "closed a document it did not open"
print("never closes a document you already had open")
os.remove(tmpfile)

print("\nsw_get OK")
