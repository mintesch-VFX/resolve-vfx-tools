# -*- coding: utf-8 -*-
"""Offline-Tests: echte Ordnerstruktur auf der Platte, Resolve-API als Attrappe.
Aufruf: python tests/test_versions.py
"""
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import vfx_versions_core as core  # noqa: E402

core.show_popup = lambda g, title, text: print("POPUP [{}]\n{}\n".format(title, text))


# ---------------------------------------------------------------- Attrappe der Resolve-API
_uid = [0]


def _next_uid():
    _uid[0] += 1
    return "uid{}".format(_uid[0])


class FakeMPI(object):
    def __init__(self, directory, filename, first, last):
        self.dir, self.fname, self.first, self.last = directory, filename, first, last
        self.uid = _next_uid()

    def GetName(self):
        return self.fname

    def GetUniqueId(self):
        return self.uid

    def GetClipProperty(self, key=None):
        props = {"Clip Directory": self.dir, "File Name": self.fname,
                 "File Path": os.path.join(self.dir, self.fname), "Usage": "1"}
        return props if key is None else props.get(key, "")


def mpi_for_seq(directory, prefix, ext, first, last):
    # Resolve zeigt Sequenzen als 'name.[1001-1020].exr'
    return FakeMPI(directory, "{}[{}-{}]{}".format(prefix, first, last, ext), first, last)


class FakeFolder(object):
    def __init__(self, name):
        self.name, self.subs, self.clips = name, [], []

    def GetName(self):
        return self.name

    def GetSubFolderList(self):
        return list(self.subs)

    def GetClipList(self):
        return list(self.clips)


class FakePool(object):
    def __init__(self):
        self.root = FakeFolder("Master")
        self.current = self.root
        self.imports = []

    def GetRootFolder(self):
        return self.root

    def GetCurrentFolder(self):
        return self.current

    def SetCurrentFolder(self, f):
        self.current = f
        return True

    def AddSubFolder(self, parent, name):
        f = FakeFolder(name)
        parent.subs.append(f)
        return f

    def ImportMedia(self, infos):
        out = []
        for info in infos:
            p = info["FilePath"]
            d, base = os.path.split(p)
            if "StartIndex" in info:
                m = re.match(r"^(.*)%0?\d*d(\.\w+)$", base)
                mpi = mpi_for_seq(d, m.group(1), m.group(2), info["StartIndex"], info["EndIndex"])
            else:
                mpi = FakeMPI(d, base, 0, 0)
            self.current.clips.append(mpi)
            self.imports.append(p)
            out.append(mpi)
        return out


class FakeItem(object):
    """Timeline-Clip. Wie Resolve 21.1 (live geprueft): AddTake will bei Sequenzen echte Frame-Nummern,
    0-basierte Werte unterhalb der ersten Frame-Nummer werden abgelehnt."""

    def __init__(self, name, mpi, left, duration, track=1):
        self.name, self.mpi, self.left, self.dur, self.track = name, mpi, left, duration, track
        self.takes = []
        self.sel = 0
        self.props = {"CropRight": 0.0}

    def GetName(self):
        return self.name

    def SetName(self, name):
        self.name = name
        return True

    def GetProperty(self, key=None):
        return dict(self.props) if key is None else self.props.get(key)

    def SetProperty(self, key, value):
        self.props[key] = value
        return True

    def GetTrackTypeAndIndex(self):
        return ["video", self.track]

    def GetMediaPoolItem(self):
        return self.takes[self.sel - 1][0] if self.takes else self.mpi

    def GetLeftOffset(self, subframe=False):
        if not self.takes:
            return float(self.left)
        m, s, e = self.takes[self.sel - 1]
        return float(s - m.first)

    def GetDuration(self, subframe=False):
        return float(self.dur)

    def GetTakesCount(self):
        return len(self.takes)

    def GetSelectedTakeIndex(self):
        return self.sel

    def GetTakeByIndex(self, i):
        m, s, e = self.takes[i - 1]
        return {"mediaPoolItem": m, "startFrame": s, "endFrame": e}

    def AddTake(self, mpi, start=None, end=None):
        if start is not None and mpi.first and start < mpi.first:
            return False  # Resolve lehnt 0-basierte Extents bei Sequenzen ab
        if not self.takes:
            f = self.mpi.first
            self.takes.append((self.mpi, f + self.left, f + self.left + self.dur - 1))
            self.sel = 1
        self.takes.append((mpi, start, end))
        return True

    def SelectTakeByIndex(self, i):
        if 1 <= i <= len(self.takes):
            self.sel = i
            return True
        return False

    def DeleteTakeByIndex(self, i):
        self.takes.pop(i - 1)
        self.sel = min(self.sel, len(self.takes))
        return True


class FakeTimeline(object):
    def __init__(self, tracks):
        self.tracks = tracks  # {index: [items]}
        self.selected = []
        self.current = None
        self.locked = set()

    def GetTrackCount(self, t):
        return len(self.tracks) if t == "video" else 0

    def GetItemListInTrack(self, t, i):
        return self.tracks.get(i, [])

    def GetSelectedClips(self):
        return list(self.selected)

    def GetCurrentVideoItem(self):
        return self.current

    def GetIsTrackLocked(self, t, i):
        return i in self.locked

    def GetSetting(self, key):
        return {"timelineResolutionWidth": "3840"}.get(key)


class FakeProject(object):
    def __init__(self, timeline, pool):
        self.tl, self.pool = timeline, pool

    def GetCurrentTimeline(self):
        return self.tl

    def GetMediaPool(self):
        return self.pool


class FakeResolve(object):
    def __init__(self, project):
        self.p = project

    def GetProjectManager(self):
        return self

    def GetCurrentProject(self):
        return self.p


# ---------------------------------------------------------------- Testdaten auf der Platte

def touch_seq(directory, prefix, ext, first, last, skip=()):
    os.makedirs(directory, exist_ok=True)
    for f in range(first, last + 1):
        if f in skip:
            continue
        open(os.path.join(directory, "{}{:04d}{}".format(prefix, f, ext)), "w").close()


def build_tree(root):
    out30 = os.path.join(root, "JACKPOT", "SCENES", "JPT_0001_030", "OUT")
    for v, (a, b) in {1: (1001, 1020), 2: (1005, 1020), 3: (1001, 1015)}.items():
        d = os.path.join(out30, "JPT_0001_030_v{:02d}".format(v))
        touch_seq(d, "JPT_0001_030_v{:02d}.".format(v), ".exr", a, b)
        touch_seq(d, "JPT_0001_030_v{:02d}.".format(v), ".jpg", a, b)  # JPG-Vorschau daneben
    out40 = os.path.join(root, "JACKPOT", "SCENES", "JPT_0001_040", "OUT")
    for v in (1, 2, 10):
        d = os.path.join(out40, "JPT_0001_040_v{:02d}".format(v))
        touch_seq(d, "JPT_0001_040_v{:02d}_".format(v), ".exr", 1001, 1050,
                  skip=(1030,) if v == 2 else ())
    os.makedirs(os.path.join(out40, "JPT_0001_040_v99_leer"), exist_ok=True)
    mov = os.path.join(root, "JACKPOT", "MOV")
    os.makedirs(mov, exist_ok=True)
    for v in (1, 2, 3):
        open(os.path.join(mov, "SH010_comp_v{:03d}.mov".format(v)), "w").close()
    return out30, out40, mov


# ---------------------------------------------------------------- Tests

def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg)
    if not cond:
        check.failed += 1


check.failed = 0


def main():
    tmp = tempfile.mkdtemp()
    try:
        out30, out40, mov = build_tree(tmp)

        # Dateisystem-Ebene
        cur = core.identify_media(os.path.join(out30, "JPT_0001_030_v01"), "JPT_0001_030_v01.[1001-1020].exr")
        check(cur is not None and cur.ext == ".exr" and cur.first == 1001, "EXR-Sequenz erkannt (nicht JPG)")
        vs = core.find_versions(cur)
        check([v.number for v in vs] == [1, 2, 3], "Versionen 030: v01 v02 v03")
        cur40 = core.identify_media(os.path.join(out40, "JPT_0001_040_v01"), "JPT_0001_040_v01_[1001-1050].exr")
        check([v.number for v in core.find_versions(cur40)] == [1, 2, 10], "040: v10 numerisch sortiert, leerer Ordner ignoriert")
        s, e, p = core.compute_extents(vs[0].media, vs[1].media, 8, 10)
        check((s, e, p) == (4, 13, None), "Frame-Abgleich: 1009 liegt in v02 (Start 1005) bei Offset 4")
        s, e, p = core.compute_extents(vs[0].media, vs[2].media, 8, 10)
        check(p is not None, "v03 endet bei 1015, Schnitt braucht bis 1018: Problem erkannt")
        movm = core.identify_media(mov, "SH010_comp_v001.mov")
        check([v.number for v in core.find_versions(movm)] == [1, 2, 3], "MOV-Versionen im Dateinamen")

        # Resolve-Ebene
        pool = FakePool()
        src = FakeFolder("Plates")
        pool.root.subs.append(src)
        m30 = mpi_for_seq(os.path.join(out30, "JPT_0001_030_v01"), "JPT_0001_030_v01.", ".exr", 1001, 1020)
        m40 = mpi_for_seq(os.path.join(out40, "JPT_0001_040_v01"), "JPT_0001_040_v01_", ".exr", 1001, 1050)
        mmov = FakeMPI(mov, "SH010_comp_v001.mov", 0, 0)
        src.clips += [m30, m40, mmov]
        i30 = FakeItem("JPT_0001_030", m30, left=8, duration=10)
        i40 = FakeItem("JPT_0001_040", m40, left=8, duration=30)
        imov = FakeItem("SH010", mmov, left=5, duration=30, track=2)
        tl = FakeTimeline({1: [i30, i40], 2: [imov]})
        g = {"resolve": FakeResolve(FakeProject(tl, pool))}

        tl.current = i30
        r = core.run(g, "up")
        check(i30.GetTakesCount() == 2 and i30.GetLeftOffset() == 4, "Up am Playhead: v02 als Take, Offset 4 (Frame 1009)")
        check("JPT_0001_030_v02" in pool.imports[0] and "%04d" in pool.imports[0], "v02 als Sequenz importiert")
        vb = [f for f in pool.root.subs if f.GetName() == "VFX Versions"]
        check(vb and [f.GetName() for f in vb[0].subs] == ["JPT_0001_030"], "Bin 'VFX Versions/JPT_0001_030' (Shotname, nicht OUT)")
        check(i30.GetTakeByIndex(2)["startFrame"] == 1009, "AddTake mit echter Frame-Nummer 1009 wie Resolve")
        check(i30.GetName() == "JPT_0001_030_v02", "Clipname nach Up: JPT_0001_030_v02 ohne Frames und .exr")

        r = core.run(g, "up")
        check(i30.GetTakesCount() == 2 and r.skipped and "deckt" in r.skipped[0], "Up auf v03 uebersprungen (zu kurz)")

        r = core.run(g, "down")
        check(i30.GetSelectedTakeIndex() == 1 and len(pool.imports) == 1, "Down: vorhandener Take v01 gewaehlt, kein Neuimport")

        tl.selected = [i30, i40, imov]
        tl.current = None
        r = core.run(g, "latest")
        check(i40.GetMediaPoolItem().fname.startswith("JPT_0001_040_v10_"), "Auswahl Latest: 040 auf v10")
        check(imov.GetMediaPoolItem().fname == "SH010_comp_v003.mov", "Auswahl Latest: MOV auf v003")
        check(i30.GetSelectedTakeIndex() == 1, "030 bleibt v01, weil v03 zu kurz ist")

        r = core.run(g, "down")
        check(i40.GetMediaPoolItem().fname.startswith("JPT_0001_040_v10_") and
              any("fehlende" in x for x in r.skipped), "040 down auf v02 mit fehlendem Frame 1030 im Schnitt: uebersprungen")

        tl.selected = []
        tl.locked = {1}
        tl.current = i40
        r = core.run(g, "up")
        check(r.skipped and "gesperrt" in r.skipped[0], "Gesperrte Spur wird nicht angefasst")
        tl.locked = set()

        r = core.run(g, "status", "all")
        check(len(r.done) == 2 and "JPT_0001_030" in r.done[0] and "SH010" in r.done[1], "Status: 030 und SH010 veraltet, 040 aktuell")

        r = core.run(g, "latest", "all")
        check(not r.errors, "Latest ganze Timeline ohne Fehler")

        i40.name = "JPT_0001_040_v10_[1001-1050].exr"
        r = core.run(g, "names", "all")
        check(i40.GetName() == "JPT_0001_040_v10" and imov.GetName() == "SH010_comp_v003",
              "Clipnamen ganze Timeline: ohne Frames, ohne Endung")

        r = core.run(g, "wipe")
        check(i30.props["CropRight"] == 1920.0 and i40.props["CropRight"] == 1920.0 and imov.props["CropRight"] == 1920.0,
              "Wipe an: alle VFX-Clips rechts halb weggeschnitten (3840/2)")
        r = core.run(g, "wipe")
        check(i30.props["CropRight"] == 0.0 and i40.props["CropRight"] == 0.0, "Wipe aus: Crop wieder 0")
        tl.selected = [i40]
        r = core.run(g, "wipe")
        check(i40.props["CropRight"] == 1920.0 and i30.props["CropRight"] == 0.0, "Wipe nur fuer markierten Clip")
        tl.selected = []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n{} Fehler".format(check.failed))
    return check.failed


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
