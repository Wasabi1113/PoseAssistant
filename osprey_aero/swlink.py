"""
Everything that talks to SOLIDWORKS.

Nothing in here touches geometry. It only reads and rewrites the global
variables, rebuilds, saves pictures, and writes a Parasolid file.
"""

import os
import time
import re

SW_DOC_ASSEMBLY = 2
SW_OPEN_SILENT = 1
SW_OPEN_READONLY = 2
SW_SAVE_SILENT = 1
SW_ALL_CONFIGURATION = 2
SW_VIEW_ISOMETRIC = 7

# swComponentSuppressionState_e
SW_SUPPRESSED = 0
SW_RESOLVED = 3

# swComponentVisibilityState_e
SW_HIDDEN = 0
SW_VISIBLE = 1

# Anything matching these is taken out of the picture before it is
# framed. Leave the tunnel in and zoom to fit gives you a speck in the
# middle of a box, which is why before and after looked the same.
PICTURE_HIDE = ("track", "straight ground", "ground", "domain",
                "enclosure", "wind tunnel", "windtunnel", "boundary",
                "fluid", "air")


class SolidWorksError(Exception):
    pass


def sw_get(obj, name, *args):
    """Read a SOLIDWORKS member whether it is a property or a method.

    Late bound COM cannot tell the two apart up front. Calling a property
    like a method gives "Member not found", which is what bit us on
    GetEquationMgr. This tries the honest way round: fetch the attribute,
    and only call it if it turns out to be callable.
    """
    value = getattr(obj, name)
    if args:
        return value(*args)
    if callable(value):
        try:
            return value()
        except Exception:
            return value
    return value


def _short(exc):
    """One readable line out of a COM blow-up."""
    text = str(exc).strip().replace("\n", " ")
    for word in ("Type mismatch", "Member not found",
                 "Invalid number of parameters",
                 "Unknown name", "Exception occurred"):
        if word.lower() in text.lower():
            return word
    return text[:90]


def _strip_instance(name):
    """Component name without its <1> instance suffix."""
    return re.sub(r"-?<\d+>$", "", name or "").strip()


def _first_number(text):
    """Pull the first number out of an equation right hand side."""
    buf = ""
    seen_digit = False
    for ch in str(text):
        if ch.isdigit() or ch == ".":
            buf += ch
            seen_digit = True
        elif ch == "-" and not buf:
            buf += ch
        elif seen_digit:
            break
        elif not ch.isspace() and ch not in "=+":
            buf = ""
    try:
        return float(buf)
    except ValueError:
        return None


def format_number(value):
    return ("%.6f" % float(value)).rstrip("0").rstrip(".") or "0"


class Session:
    _saver_memo = None          # the SaveAs shape that worked, kept across jobs
    """One connection to SOLIDWORKS and one open assembly."""

    def __init__(self, visible=True, may_start=True):
        self.visible = visible
        self.may_start = may_start
        self.app = None
        self.model = None
        self.opened_by_us = False
        self.read_only = True
        self.attached = False       # it was already open when we arrived
        self.started_new = None
        self._com = None
        self._variant = None
        self._saver = Session._saver_memo
        self.last_saver = None
        self.last_open_list = []
        self.open_codes = None

    # ---------------------------------------------------------------
    def connect(self):
        try:
            import pythoncom
            import win32com.client as win32
            from win32com.client import VARIANT
        except ImportError as exc:
            raise SolidWorksError(
                "pywin32 is missing. Run: pip install pywin32"
            ) from exc

        self._com = pythoncom
        self._variant = VARIANT

        # Every worker runs on its own thread, and COM has to be started on
        # each one before it can hand out objects. Without this, a thread
        # that has not been initialised reports no running SOLIDWORKS even
        # when one is sitting right there.
        try:
            pythoncom.CoInitialize()
        except Exception:
            pass

        try:
            self.app = win32.GetActiveObject("SldWorks.Application")
            self.started_new = False
        except Exception:
            if not self.may_start:
                raise SolidWorksError(
                    "No running SOLIDWORKS answered.\n\n"
                    "If it IS open, the usual cause is that SOLIDWORKS is "
                    "running as administrator and this program is not, or "
                    "the other way round. Windows will not let them talk "
                    "across that line. Start both the same way.\n\n"
                    "The other possibility is the tick box on the "
                    "Assembly page: \"Start SOLIDWORKS if it is not open\" "
                    "is currently off, so the program will not open one "
                    "itself.\n\n"
                    "Run Diagnose on the Assembly page for the full "
                    "picture.")
            try:
                self.app = win32.Dispatch("SldWorks.Application")
                self.started_new = True
            except Exception as exc:
                raise SolidWorksError(
                    "Could not start SOLIDWORKS. Check that it is installed, "
                    "and that this Python is 64 bit like SOLIDWORKS is."
                ) from exc
        try:
            self.app.Visible = bool(self.visible)
        except Exception:
            pass

    def _ref(self):
        return self._variant(self._com.VT_BYREF | self._com.VT_I4, 0)

    def _null(self):
        """A null interface pointer.

        Plain None goes across as VT_EMPTY. A parameter typed as an
        interface rejects that with "Type mismatch", which is exactly what
        the export was dying on.
        """
        return self._variant(self._com.VT_DISPATCH, None)

    # swFileSaveError_e, the bits SOLIDWORKS sets when a save is refused
    _SAVE_ERRORS = {
        1: "generic save error", 2: "document is read only",
        4: "file name empty", 8: "file name contains @",
        16: "file is locked", 32: "this format is not available "
        "(the STEP translator is missing or unlicensed)",
    }

    def _decode_save_error(self, code):
        try:
            code = int(code)
        except Exception:
            return ""
        if not code:
            return ""
        bits = [t for b, t in sorted(self._SAVE_ERRORS.items()) if code & b]
        return "SOLIDWORKS error %d%s" % (
            code, (": " + ", ".join(bits)) if bits else "")

    def _save_shapes(self, out_path, flags):
        """Every call shape, each with its own error and warning cells."""
        ext = self.model.Extension
        e, w = self._ref(), self._ref()
        shapes = [
            ("Extension.SaveAs3", lambda: ext.SaveAs3(
                out_path, 0, flags, self._null(), self._null(), e, w)),
            ("Extension.SaveAs2", lambda: ext.SaveAs2(
                out_path, 0, flags, self._null(), self._null(), "", e, w)),
            ("Extension.SaveAs", lambda: ext.SaveAs(
                out_path, 0, flags, self._null(), e, w)),
            ("Extension.SaveAs bare", lambda: ext.SaveAs(
                out_path, 0, flags, None, e, w)),
            ("SaveAs4", lambda: self.model.SaveAs4(
                out_path, 0, flags, e, w)),
            ("SaveAs3", lambda: self.model.SaveAs3(
                out_path, 0, flags, e, w)),
            ("SaveAs", lambda: self.model.SaveAs(out_path)),
        ]
        if self._saver:                      # the one that worked last time
            shapes.sort(key=lambda s: s[0] != self._saver)
        return shapes, e, w

    def _cell(self, ref):
        try:
            return int(ref.value)
        except Exception:
            return 0

    def _try_save(self, out_path, flags, tried, label):
        stamp = os.path.getmtime(out_path) if os.path.isfile(out_path) else 0.0
        shapes, e, w = self._save_shapes(out_path, flags)
        for name, call in shapes:
            try:
                ok = call()
            except Exception as exc:
                tried.append("%s %s -> %s" % (label, name, _short(exc)))
                continue
            fresh = (os.path.isfile(out_path)
                     and os.path.getmtime(out_path) > stamp
                     and os.path.getsize(out_path) > 0)
            if ok or fresh:
                self._saver = name
                Session._saver_memo = name
                self.last_saver = name
                return True
            why = self._decode_save_error(self._cell(e))
            warn = self._cell(w)
            tried.append("%s %s -> said no%s%s" % (
                label, name, (" (%s)" % why) if why else "",
                (" warning %d" % warn) if warn else ""))
        return False

    def _save_context(self):
        """What SOLIDWORKS says about the document, for the failure note."""
        bits = []
        try:
            bits.append("SOLIDWORKS revision %s" % sw_get(
                self.app, "RevisionNumber"))
        except Exception:
            pass
        try:
            bits.append("read only: %s" % bool(
                sw_get(self.model, "IsOpenedReadOnly")))
        except Exception:
            pass
        try:
            bits.append("lightweight components: %s" % sw_get(
                self.model, "GetLightWeightComponentCount"))
        except Exception:
            pass
        try:
            bits.append("window visible: %s" % bool(self.app.Visible))
        except Exception:
            pass
        if getattr(self, "open_codes", None):
            bits.append("open errors/warnings: %s" % (self.open_codes,))
        return "; ".join(bits)

    def _save_as(self, out_path):
        """Write the document out, whatever this build calls the method.

        SaveAs on the extension has been superseded twice and the argument
        list moved each time, so every shape is tried. When all of them say
        no the likely causes are tried one at a time: components still
        loaded lightweight, a hidden window the STEP translator dislikes,
        a silent save the build refuses on a read only file, and a
        destination SOLIDWORKS cannot reach.
        """
        tried = []
        if self._try_save(out_path, SW_SAVE_SILENT, tried, ""):
            return True

        # 1. Lightweight or unloaded parts cannot go into a STEP. Load them.
        try:
            self.model.ResolveAllLightweight()
        except Exception:
            pass
        try:
            self.model.ForceRebuild3(False)
        except Exception:
            pass
        if self._try_save(out_path, SW_SAVE_SILENT, tried, "after resolving:"):
            return True

        # 2. Some builds will not run the STEP translator with the window
        #    hidden. Show it for the save and put it back afterwards.
        was_hidden = False
        try:
            was_hidden = not bool(self.app.Visible)
        except Exception:
            pass
        if was_hidden:
            try:
                self.app.Visible = True
                if self._try_save(out_path, SW_SAVE_SILENT, tried,
                                  "window shown:"):
                    return True
            finally:
                try:
                    self.app.Visible = False
                except Exception:
                    pass

        # 3. Save as a copy, and with no flags at all.
        for flags, label in ((SW_SAVE_SILENT | 2, "as copy:"), (0, "no flags:")):
            if self._try_save(out_path, flags, tried, label):
                return True

        # 4. Let SOLIDWORKS write into the temp folder, then move the file.
        import shutil
        import tempfile
        tmp = os.path.join(tempfile.gettempdir(), "osprey_export.step")
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except OSError:
            pass
        if self._try_save(tmp, SW_SAVE_SILENT, tried, "via temp folder:"):
            try:
                shutil.copyfile(tmp, out_path)
                return True
            except OSError as exc:
                tried.append("copy from temp folder -> %s" % exc)

        raise SolidWorksError(
            "SOLIDWORKS would not write:\n%s\n\nEvery save route was "
            "tried, with the likely fixes in between:\n  %s\n\n"
            "%s\n\nSend this whole message. The error numbers say why "
            "SOLIDWORKS refused." % (
                out_path, "\n  ".join(tried), self._save_context()))

    # ---------------------------------------------------------------
    def open_assembly(self, path, read_only=True):
        path = os.path.abspath(path)
        if not os.path.isfile(path):
            raise SolidWorksError("No file at:\n%s" % path)

        self.read_only = bool(read_only)
        already = self.find_open(path)
        if already is not None:
            self.model = already
            self.attached = True
            try:
                self.app.ActivateDoc3(os.path.basename(path), False, 0,
                                      self._ref())
            except Exception:
                pass
            return

        # Read only means SOLIDWORKS takes no write lock on the file, so
        # anyone else on the shared drive can open and edit it while this
        # program is running. Equations still change and the model still
        # rebuilds in memory, which is all a pose needs. Nothing is saved.
        flags = SW_OPEN_SILENT | (SW_OPEN_READONLY if self.read_only else 0)
        oe, ow = self._ref(), self._ref()
        self.model = self.app.OpenDoc6(
            path, SW_DOC_ASSEMBLY, flags, "", oe, ow
        )
        self.open_codes = (self._cell(oe), self._cell(ow))
        if self.model is None:
            raise SolidWorksError(
                "SOLIDWORKS would not open:\n%s\n\nOpen it by hand once so "
                "any missing references get resolved, then try again." % path
            )
        self.opened_by_us = True

    def open_docs(self):
        """[(path, title, doc)] for every document SOLIDWORKS has open."""
        out = []
        try:
            doc = sw_get(self.app, "GetFirstDocument2")
        except Exception:
            return out
        guard = 0
        while doc is not None and guard < 200:
            guard += 1
            try:
                p = sw_get(doc, "GetPathName") or ""
                t = sw_get(doc, "GetTitle") or ""
                out.append((p, t, doc))
                doc = sw_get(doc, "GetNext")
            except Exception:
                break
        return out

    def find_open(self, path):
        """The already-open document for this file, matched by full path
        first and then by file name, because a shared drive can be spelled
        a few ways (mapped letter, UNC, different case)."""
        target = os.path.normcase(os.path.abspath(path))
        base = os.path.basename(target)
        stem = os.path.splitext(base)[0]
        docs = self.open_docs()
        self.last_open_list = [p or t for p, t, _ in docs]
        for p, t, d in docs:
            if p and os.path.normcase(os.path.abspath(p)) == target:
                return d
        for p, t, d in docs:
            if p and os.path.basename(os.path.normcase(p)) == base:
                return d
        for p, t, d in docs:
            if os.path.splitext(os.path.normcase(t))[0].split(" - ")[0] == stem:
                return d
        return None

    def close(self, keep_open=False):
        """Let go of the file. Only ever closes what this session opened,
        so a document you already had open is left exactly as it was."""
        if keep_open or not self.opened_by_us or self.model is None:
            return
        try:
            self.app.CloseDoc(self.model.GetTitle)
        except Exception:
            pass

    # ---------------------------------------------------------------
    # global variables
    # ---------------------------------------------------------------
    def _equations(self):
        try:
            mgr = sw_get(self.model, "GetEquationMgr")
        except Exception as exc:
            raise SolidWorksError(
                "Could not reach the equation manager on this document.\n\n"
                "%s: %s\n\n"
                "The document opened fine, so this is about the document "
                "itself. Check it is the assembly and not a drawing."
                % (type(exc).__name__, exc)) from exc
        if mgr is None:
            raise SolidWorksError("This document has no equation manager.")
        return mgr

    def read_globals(self):
        """{global variable name: float} for every one in the document."""
        mgr = self._equations()
        found = {}
        for i in range(int(mgr.GetCount)):
            text = mgr.Equation(i)
            if not text or not text.lstrip().startswith('"'):
                continue
            name, _, rhs = text.partition("=")
            name = name.strip().strip('"').strip()
            value = _first_number(rhs)
            if value is not None:
                found[name] = value
        return found

    def write_globals(self, pairs):
        """pairs is [(sw_name, value, unit)]. Returns the names not found."""
        mgr = self._equations()
        index = {}
        for i in range(int(mgr.GetCount)):
            text = mgr.Equation(i) or ""
            head = text.split("=")[0].strip()
            if head.startswith('"') and head.endswith('"'):
                index[head[1:-1]] = i

        # One rebuild at the end instead of one per equation. Changing the
        # ride heights, roll and steer one at a time rebuilds through
        # states the mates cannot solve, and each of those is an error
        # beep. Skip anything already at the value asked for.
        auto_was = None
        try:
            auto_was = bool(mgr.AutomaticRebuild)
            mgr.AutomaticRebuild = False
        except Exception:
            auto_was = None

        missing = []
        try:
            for name, value, unit in pairs:
                if name not in index:
                    missing.append(name)
                    continue
                i = index[name]
                new_text = '"%s" = %s%s' % (name, format_number(value), unit)
                try:
                    old_text = (mgr.Equation(i) or "").replace(" ", "")
                    if old_text == new_text.replace(" ", ""):
                        continue
                except Exception:
                    pass
                try:
                    mgr.SetEquationAndConfigurationOption(
                        i, new_text, SW_ALL_CONFIGURATION, None
                    )
                except Exception:
                    mgr.Equation(i, new_text)
        finally:
            if auto_was is not None:
                try:
                    mgr.AutomaticRebuild = auto_was
                except Exception:
                    pass
        return missing

    def rebuild(self):
        try:
            ok = self.model.ForceRebuild3(False)
        except Exception:
            ok = self.model.EditRebuild3()
        return bool(ok)

    def save(self):
        if self.read_only and not self.attached:
            raise SolidWorksError(
                "The assembly was opened read only so nobody gets locked "
                "out, which also means it cannot be saved from here.")
        self.model.Save3(SW_SAVE_SILENT, self._ref(), self._ref())

    def all_equations(self, budget=None):
        """Every equation string in this document and its sub assemblies.

        Returned as [(document title, equation text)]. Used to find the
        constants baked into the sketches.
        """
        out = []
        seen = set()
        deadline = (time.time() + budget) if budget else None

        def grab(doc):
            if doc is None:
                return
            try:
                title = doc.GetTitle
            except Exception:
                return
            if title in seen:
                return
            seen.add(title)
            try:
                mgr = sw_get(doc, "GetEquationMgr")
            except Exception:
                return
            if mgr is None:
                return
            try:
                count = int(mgr.GetCount)
            except Exception:
                return
            for i in range(count):
                try:
                    text = mgr.Equation(i)
                except Exception:
                    continue
                if text:
                    out.append((title, text))

        grab(self.model)
        for comp, _name, _hidden in self.all_components():
            if deadline is not None and time.time() > deadline:
                break           # big assemblies: stop digging, use what we have
            try:
                grab(sw_get(comp, "GetModelDoc2"))
            except Exception:
                continue
        return out

    def read_sketch_constants(self, budget=20):
        """Dig the yaw offset and the roll headroom out of the equations.

        Looks for the yaw sketch angle, which reads like

            "D1@Yaw sketch" = 100 + "Yaw Angle"

        and the roll guard, which reads like

            ... IIF ( ( "Roll_Height" + 60 ) <= 0in , 0.01in , ... )

        Returns {"yaw_offset": float or None, "roll_headroom": float or None}.
        """
        found = {"yaw_offset": None, "roll_headroom": None}
        for _title, text in self.all_equations(budget):
            low = text.lower()
            if found["yaw_offset"] is None and "yaw sketch" in low:
                rhs = text.partition("=")[2]
                number = _first_number(rhs)
                if number is not None:
                    found["yaw_offset"] = number
            if found["roll_headroom"] is None and "roll_height" in low:
                m = re.search(r'roll_height"\s*\+\s*([0-9]*\.?[0-9]+)', low)
                if m:
                    try:
                        found["roll_headroom"] = float(m.group(1))
                    except ValueError:
                        pass
        return found

    # ---------------------------------------------------------------
    # pictures
    # ---------------------------------------------------------------
    def capture(self, png_path, width=1600, height=900, reset_view=True,
                hide_names=PICTURE_HIDE):
        """A picture of the car with the tunnel and the ground taken out.

        Zoom to fit frames whatever is on screen. With the domain still
        there that is a box, and the car inside it is three pixels wide.
        Hide the big stuff first and the car fills the frame, so before and
        after actually differ.
        """
        put_back = self._hide_for_picture(hide_names)
        try:
            if reset_view:
                for call in ("ShowNamedView2", "ViewZoomtofit2"):
                    try:
                        if call == "ShowNamedView2":
                            self.model.ShowNamedView2("*Isometric",
                                                      SW_VIEW_ISOMETRIC)
                        else:
                            self.model.ViewZoomtofit2()
                    except Exception:
                        pass

            bmp_path = os.path.splitext(png_path)[0] + ".bmp"
            try:
                if self.model.SaveBMP(bmp_path, width, height):
                    if _bmp_to_png(bmp_path, png_path):
                        return png_path
                    return bmp_path
            except Exception:
                pass
            try:
                if self._save_as(png_path):
                    return png_path
            except Exception:
                pass
            return None
        finally:
            self._show_again(put_back)

    def _hide_for_picture(self, names):
        """Hide the tunnel, the track and the ground. Returns what to undo."""
        wanted = tuple(str(n).strip().lower() for n in (names or ())
                       if str(n).strip())
        if not wanted:
            return []
        try:
            comps = self.top_level_components()
        except Exception:
            return []

        put_back = []
        for comp, name, already_hidden in comps:
            if already_hidden:
                continue
            low = name.lower()
            if not any(w in low for w in wanted):
                continue
            if self._set_visible(comp, False):
                put_back.append(comp)
        if put_back:
            self._redraw_screen()
        return put_back

    def _show_again(self, comps):
        for comp in comps:
            self._set_visible(comp, True)
        if comps:
            self._redraw_screen()

    def _set_visible(self, comp, visible):
        """Visible is a property on most builds and a selection job on the
        rest, so try both before giving up."""
        try:
            comp.Visible = SW_VISIBLE if visible else SW_HIDDEN
            return True
        except Exception:
            pass
        try:
            self.model.ClearSelection2(True)
            picked = False
            for name, args in (("Select4", (False, None, False)),
                               ("Select2", (False, 0))):
                try:
                    if getattr(comp, name)(*args):
                        picked = True
                        break
                except Exception:
                    continue
            if not picked:
                return False
            if visible:
                self.model.ShowComponent2()
            else:
                self.model.HideComponent2()
            self.model.ClearSelection2(True)
            return True
        except Exception:
            return False

    def _redraw_screen(self):
        for call in ("GraphicsRedraw2", "GraphicsRedraw"):
            try:
                getattr(self.model, call)()
                return
            except Exception:
                continue

    # ---------------------------------------------------------------
    # components
    # ---------------------------------------------------------------
    def top_level_components(self):
        """[(component, display name, hidden?)] for the top level only."""
        out = []
        try:
            root = self.model.ConfigurationManager.ActiveConfiguration.GetRootComponent3(False)
        except Exception:
            return out
        if root is None:
            return out
        children = root.GetChildren
        if not children:
            return out
        for comp in children:
            try:
                name = _strip_instance(comp.Name2)
                hidden = int(comp.Visible) == SW_HIDDEN
                out.append((comp, name, hidden))
            except Exception:
                continue
        return out

    def all_components(self):
        """Every component at every level, as (component, name, hidden)."""
        out = []
        try:
            root = self.model.ConfigurationManager.ActiveConfiguration \
                .GetRootComponent3(False)
        except Exception:
            return out

        def walk(comp, depth):
            if comp is None or depth > 8:
                return
            children = comp.GetChildren
            if not children:
                return
            for child in children:
                try:
                    out.append((child, _strip_instance(child.Name2),
                                int(child.Visible) == SW_HIDDEN))
                except Exception:
                    continue
                walk(child, depth + 1)

        walk(root, 0)
        return out

    def export_parasolid(self, out_path, exclude_names=(),
                         suppress_hidden=True, keep_only=""):
        """Write a Parasolid of the assembly as it stands.

        Components named in exclude_names, and hidden ones when
        suppress_hidden is on, are suppressed first so they cannot reach the
        file, then put back afterwards. Returns (path, [names left out]).
        """
        excluded = []
        restore = []
        wanted = {n.strip().lower() for n in exclude_names if n.strip()}

        try:
            for comp, name, hidden in self.top_level_components():
                low = name.lower()
                drop = any(low.startswith(w) for w in wanted)
                if keep_only and low != keep_only.strip().lower():
                    drop = True
                if not drop and suppress_hidden and hidden:
                    drop = True
                if not drop:
                    continue
                try:
                    state = int(comp.GetSuppression2)
                except Exception:
                    state = SW_RESOLVED
                if state == SW_SUPPRESSED:
                    excluded.append(name)
                    continue
                if comp.SetSuppression2(SW_SUPPRESSED):
                    restore.append((comp, state))
                    excluded.append(name)

            if restore:
                self.rebuild()

            folder = os.path.dirname(os.path.abspath(out_path))
            if folder and not os.path.isdir(folder):
                raise SolidWorksError("No such folder:\n%s" % folder)
            self._save_as(out_path)
        finally:
            for comp, state in restore:
                try:
                    comp.SetSuppression2(state)
                except Exception:
                    pass
            if restore:
                try:
                    self.rebuild()
                except Exception:
                    pass

        return out_path, excluded


def diagnose(path="", want_hidden=False):
    """Check every link in the chain and report, step by step.

    Never raises. Returns [(ok, label, detail)] where ok is True, False or
    None for "could not tell".
    """
    import time

    out = []

    def step(label, fn):
        t0 = time.time()
        try:
            ok, detail = fn()
        except Exception as exc:
            ok, detail = False, "%s: %s" % (type(exc).__name__, exc)
        ms = (time.time() - t0) * 1000.0
        out.append((ok, label, "%s   [%.0f ms]" % (detail, ms)))
        return ok

    state = {}

    def check_pywin32():
        import sys
        import win32com.client
        import pythoncom
        try:
            pythoncom.CoInitialize()
        except Exception:
            pass
        bits = 64 if sys.maxsize > 2 ** 32 else 32
        state["win32"] = win32com.client
        return True, "imported, Python is %d bit" % bits

    def check_running():
        win32 = state.get("win32")
        if win32 is None:
            return None, "skipped, pywin32 did not import"
        try:
            app = win32.GetActiveObject("SldWorks.Application")
        except Exception as exc:
            return False, ("no running SOLIDWORKS answered: %s. Either it is "
                           "not open, or it is running as administrator "
                           "while this program is not, which blocks the "
                           "connection." % type(exc).__name__)
        state["app"] = app
        state["was_running"] = True
        return True, "found one already running, will use it"

    def check_start():
        if state.get("app") is not None:
            return True, "not needed, already connected"
        win32 = state.get("win32")
        if win32 is None:
            return None, "skipped"
        app = win32.Dispatch("SldWorks.Application")
        state["app"] = app
        state["was_running"] = False
        return True, ("started a NEW SOLIDWORKS. Anything you had open is "
                      "in the other one, so this copy sees no documents.")

    def check_version():
        app = state.get("app")
        if app is None:
            return None, "skipped"
        try:
            rev = app.RevisionNumber
        except Exception:
            rev = "unknown"
        return True, "revision %s" % rev

    def check_visible():
        app = state.get("app")
        if app is None:
            return None, "skipped"
        try:
            app.Visible = not want_hidden
        except Exception as exc:
            return False, "could not set visibility: %s" % exc
        return True, "visible set to %s" % (not want_hidden)

    def check_open_docs():
        app = state.get("app")
        if app is None:
            return None, "skipped"
        names = []
        try:
            doc = app.GetFirstDocument2
            while doc is not None and len(names) < 40:
                try:
                    names.append(doc.GetPathName or doc.GetTitle)
                    doc = doc.GetNext
                except Exception:
                    break
        except Exception as exc:
            return False, "could not list documents: %s" % exc
        state["open_docs"] = names
        if not names:
            return None, "this SOLIDWORKS has no documents open"
        return True, "%d open: %s" % (len(names),
                                      "; ".join(os.path.basename(n)
                                                for n in names))

    def check_path():
        if not path:
            return None, "no assembly picked yet"
        full = os.path.abspath(path)
        if not os.path.isfile(full):
            return False, ("Windows cannot see this file:\n      %s\n"
                           "      If it is on the shared drive, check the "
                           "drive is mounted and the file is downloaded, "
                           "not online only." % full)
        size = os.path.getsize(full) / 1048576.0
        return True, "found, %.1f MB\n      %s" % (size, full)

    def check_already():
        if not path:
            return None, "skipped"
        target = os.path.normcase(os.path.abspath(path))
        for name in state.get("open_docs", []):
            if os.path.normcase(name) == target:
                return True, "this exact assembly is already open, good"
        if state.get("open_docs"):
            return None, ("open, but not this file. It will have to be "
                          "opened, which is slow from a shared drive.")
        return None, "not open, it will have to be opened"

    step("pywin32 and COM", check_pywin32)
    step("SOLIDWORKS already running", check_running)
    step("starting SOLIDWORKS", check_start)
    step("SOLIDWORKS version", check_version)
    step("window visibility", check_visible)
    step("documents open in it", check_open_docs)
    step("the assembly file", check_path)
    step("already loaded", check_already)
    return out


def _bmp_to_png(src, dst):
    try:
        from PIL import Image
    except ImportError:
        return False
    try:
        Image.open(src).save(dst, "PNG")
        try:
            os.remove(src)
        except OSError:
            pass
        return True
    except Exception:
        return False
