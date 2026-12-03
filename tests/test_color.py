# -*- coding: utf-8 -*-
"""Offline-Tests fuer das Farbsetup. Aufruf: python tests/test_color.py"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import test_versions as tv  # noqa: E402
import vfx_color as vc  # noqa: E402

vc.show_popup = lambda g, title, text: print("POPUP [{}]\n{}\n".format(title, text))
check = tv.check


class ColorProject(object):
    """Nimmt nur Werte an, die es 'kennt', wie Resolve."""
    VALID = {"colorScienceMode": {"davinciYRGB", "acescct"}, "acesVersion": {"aces_1.3", "aces_2.0"},
             "colorAcesIDT": {"No Input Transform"}, "colorAcesODT": {"Rec.709", "sRGB"}}

    def __init__(self):
        self.s = {"colorScienceMode": "davinciYRGB", "acesVersion": "aces_1.3", "colorAcesIDT": "",
                  "colorAcesODT": "", "timelineFrameRate": "25"}

    def GetSettings(self):
        return dict(self.s)

    def SetSettings(self, d):
        ok = True
        for k, v in d.items():
            if v in self.VALID.get(k, {v}):
                self.s[k] = v
            else:
                ok = False
        return ok


class PM(object):
    def __init__(self, p):
        self.p = p

    def GetCurrentProject(self):
        return self.p

    def SaveProject(self):
        return True


class R(object):
    def __init__(self, p):
        self.pm = PM(p)

    def GetProjectManager(self):
        return self.pm


def main():
    tmp = tempfile.mkdtemp()
    os.environ["APPDATA"] = tmp
    p = ColorProject()
    g = {"resolve": R(p)}
    r = vc.run_color(g, "apply")
    check(p.s["colorScienceMode"] == "davinciYRGB" and p.s["acesVersion"] == "aces_1.3" and r.errors,
          "YRGB-Projekt: Color Science wird nicht angefasst, nur Hinweis")
    p.s["colorScienceMode"] = "acescct"  # Min stellt von Hand um
    r = vc.run_color(g, "apply")
    check(p.s["acesVersion"] == "aces_2.0", "ACES 2.0 gesetzt")
    check(p.s["colorAcesIDT"] == "No Input Transform", "Input Transform: No Input Transform (ACES2065-1 EXRs)")
    check(p.s["colorAcesODT"] == "Rec.709" and not r.errors, "Output: Rec.709 ueber Ausweich-Schreibweise gefunden")
    r = vc.run_color(g, "save")
    check(os.path.isfile(vc.standard_file()), "Standard gespeichert")
    p2 = ColorProject()
    p2.s["colorScienceMode"] = "acescct"
    r = vc.run_color({"resolve": R(p2)}, "apply")
    check(p2.s == {**p.s}, "Neues Projekt bekommt exakt den gespeicherten Standard")
    print("\n{} Fehler".format(check.failed))
    return check.failed


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
