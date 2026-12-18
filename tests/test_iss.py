"""A typo in an Inno Setup constant only shows up when GitHub builds the
installer, after the release is already published. This catches it first."""
import glob, os, re, sys

here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VALID = {"app", "localappdata", "autoprograms", "autodesktop", "tmp", "sys", "userdocs",
         "userappdata", "commonappdata", "group", "src", "pf", "cf", "win", "uninstallexe"}
bad = []
for path in glob.glob(os.path.join(here, "installer", "*.iss")):
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        if line.lstrip().startswith(";"):
            continue
        line = line.replace("{{", "")
        for m in re.finditer(r"\{([^{}]*)\}", line):
            body = m.group(1)
            if body.startswith(("#", "%", "param:", "cm:")) or not body:
                continue
            name = re.split(r"[:|\\]", body)[0].lower()
            if name not in VALID:
                bad.append("%s line %d: {%s}" % (os.path.basename(path), n, body))
assert not bad, "unknown Inno Setup constants: " + "; ".join(bad)
print("iss constants ok")
