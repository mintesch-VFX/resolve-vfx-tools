# -*- coding: utf-8 -*-
"""Offline-Tests fuer Review-MOV-Render und EXR-Delivery. Aufruf: python tests/test_export.py"""
import datetime
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import test_versions as tv  # noqa: E402
import vfx_versions_core as core  # noqa: E402
import vfx_export as ex  # noqa: E402

ex.show_popup = lambda g, title, text: print("POPUP [{}]\n{}\n".format(title, text))
check = tv.check


class RenderProject(tv.FakeProject):
    def __init__(self, tl, pool):
        tv.FakeProject.__init__(self, tl, pool)
        self.jobs, self.settings, self.codec = [], {}, None

    def GetRenderCodecs(self, fmt):
        return {"H.264": "H264", "DNxHD 422 10-bit 220x": "DNxHD220x", "Apple ProRes 422 HQ": "ProRes422HQ"}

    def SetCurrentRenderFormatAndCodec(self, fmt, codec):
        self.codec = (fmt, codec)
        return True

    def SetCurrentRenderMode(self, mode):
        self.mode = mode
        return True

    def SetRenderSettings(self, s):
        self.settings = dict(s)
        return True

    def AddRenderJob(self):
        self.jobs.append(dict(self.settings, codec=self.codec))
        return "job{}".format(len(self.jobs))

    def LoadRenderPreset(self, name):
        return False


class TimedItem(tv.FakeItem):
    def __init__(self, name, mpi, left, duration, start, track=1):
        tv.FakeItem.__init__(self, name, mpi, left, duration, track)
        self.start = start

    def GetStart(self, subframe=False):
        return float(self.start)


def main():
    tmp = tempfile.mkdtemp()
    try:
        out30, out40, mov = tv.build_tree(tmp)
        root = os.path.join(tmp, "JACKPOT")
        today = datetime.date.today().strftime(ex.DATE_FORMAT)

        check(ex.project_root_for(os.path.join(out30, "JPT_0001_030_v02")) == root, "Projektwurzel = alles vor SCENES")
        m = core.identify_media(os.path.join(out30, "JPT_0001_030_v02"), "JPT_0001_030_v02.[1005-1020].exr")
        check(ex.clip_name_for(m) == "JPT_0001_030_v02", "{clip} = Versionsordner")
        lines, n = ex.copy_commands(m, r"D:\x", "full")
        check(n == 16 and '"JPT_0001_030_v02.*.exr"' in lines[-1], "Full-Kopie: robocopy nur EXR, 16 Frames")
        lines, n = ex.copy_commands(m, r"D:\x", "cut", left=4, duration=10, handles=8)
        check(n == 16, "Cut-Kopie mit 8 Handles wird an Sequenzgrenzen begrenzt (1005-1020)")

        pool = tv.FakePool()
        m30 = tv.mpi_for_seq(os.path.join(out30, "JPT_0001_030_v02"), "JPT_0001_030_v02.", ".exr", 1005, 1020)
        m40 = tv.mpi_for_seq(os.path.join(out40, "JPT_0001_040_v10"), "JPT_0001_040_v10_", ".exr", 1001, 1050)
        plate = tv.FakeMPI(os.path.join(tmp, "PLATES"), "A001C003.mov", 0, 0)
        pool.root.clips += [m30, m40, plate]
        i30 = TimedItem("JPT_0001_030", m30, 4, 10, start=86400)
        i40 = TimedItem("JPT_0001_040", m40, 8, 30, start=86410)
        ipl = TimedItem("A001C003", plate, 0, 40, start=86400, track=1)
        tl = tv.FakeTimeline({1: [ipl], 2: [i40, i30]})
        proj = RenderProject(tl, pool)
        g = {"resolve": tv.FakeResolve(proj)}

        r = ex.run_export(g, "review")
        check(len(proj.jobs) == 2, "Review ohne Auswahl: nur die 2 VFX-Clips, Plate ignoriert")
        j = proj.jobs[0]
        check(j["CustomName"] == "JPT_0001_030_v02" and j["MarkIn"] == 86400 and j["MarkOut"] == 86409,
              "Job 1: Name mit Version, In/Out = Schnitt")
        check(j["TargetDir"] == os.path.join(root, "OUT", today + "_VFX-review"), "Zielordner OUT/<Datum>_VFX-review")
        check(os.path.isdir(j["TargetDir"]) and j["codec"] == ("mov", "H264") and j["FormatWidth"] == 1920,
              "mov H.264 1920x1080, Ordner angelegt")

        tl.selected = [ipl]
        proj.jobs = []
        r = ex.run_export(g, "review")
        check(len(proj.jobs) == 0 and r.skipped, "Plate ohne SCENES-Pfad: sauber uebersprungen")

        tl.selected = []
        session = core.ResolveSession(g["resolve"])
        rep = core.Report("t")
        bat = ex.copy_delivery(session, rep, launch=False)
        text = open(bat, encoding="utf-8").read()
        check(len(rep.done) == 2 and os.path.join(root, "OUT", today + "_delivery", "JPT_0001_040_v10") in text,
              "Delivery: 2 Shots, Ziel OUT/<Datum>_delivery/<clip>")
        os.remove(bat)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n{} Fehler".format(check.failed))
    return check.failed


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
