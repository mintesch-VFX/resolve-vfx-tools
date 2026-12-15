# -*- coding: utf-8 -*-
"""Offline-Test fuer VFX Build Track. Aufruf: python tests/test_buildtrack.py"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import test_versions as tv  # noqa: E402
import test_exportwin as tw  # noqa: E402
import vfx_buildtrack as dp  # noqa: E402

check = tv.check


class Timeline(tw.Timeline):
    """Spuren einfuegen wie Resolve 19.1+ (Option index), Namen setzen, AppendToTimeline."""

    def __init__(self, tracks, names, insert_ok=True):
        tw.Timeline.__init__(self, tracks)
        self.names = dict(names)
        self.insert_ok = insert_ok

    def GetTrackName(self, t, i):
        return self.names.get(i, "")

    def SetTrackName(self, t, i, name):
        self.names[i] = name
        return True

    def AddTrack(self, t, opts=None):
        n = len(self.tracks)
        idx = n + 1
        if isinstance(opts, dict) and self.insert_ok:
            idx = int(opts.get("index", n + 1))
        tracks, names = {}, {}
        for i in range(1, n + 1):
            j = i if i < idx else i + 1
            tracks[j] = self.tracks[i]
            names[j] = self.names.get(i, "")
            for it in self.tracks[i]:
                it.track = j
        tracks[idx], names[idx] = [], ""
        self.tracks, self.names = tracks, names
        return True

    def DeleteClips(self, items, ripple=False):
        for t in self.tracks.values():
            for it in items:
                if it in t:
                    t.remove(it)
        return True


class Pool(tv.FakePool):
    def __init__(self, tl):
        tv.FakePool.__init__(self)
        self.tl = tl
        self.appended = []

    def AppendToTimeline(self, infos):
        out = []
        for info in infos:
            mpi = info["mediaPoolItem"]
            # wie Resolve 21.1.2 bei Sequenzen (live geprueft): startFrame Frame-Nummer, endFrame exklusiv
            left = info["startFrame"] - mpi.first
            dur = info["endFrame"] - info["startFrame"]
            it = tw.Item(mpi.GetName(), mpi, left, dur, info["recordFrame"], info["trackIndex"])
            self.tl.tracks[info["trackIndex"]].append(it)
            out.append(it)
            self.appended.append(info)
        return out


def scenario(tmp, insert_ok, with_denoise=True):
    root = os.path.join(tmp, "JACKPOT")
    cam = os.path.join(root, "IN", "VFX_Plates", "JPT_0016_010")
    tv.touch_seq(cam, "A001C003_250820_R1AB.", ".exr", 986, 1143)
    dn_dir = os.path.join(root, "SCENES", "JPT_0016_010", "FOOTAGE", "JPT_0016_010_BG_denoise")
    if with_denoise:
        tv.touch_seq(dn_dir, "A001C003_250820_R1AB.", ".exr", 993, 1136)  # Schnitt 1001-1128 plus 8 Handles
    m_cam = tw.seq_mpi(cam, "A001C003_250820_R1AB.", ".exr", 986, 1143)
    i_bg = tw.Item("JPT_0016_010_BG", m_cam, 15, 128, 86400, 1)
    i_vfx = tw.Item("JPT_0016_010_v03", m_cam, 15, 128, 86400, 2)
    tl = Timeline({1: [i_bg], 2: [i_vfx]}, {1: "BG", 2: "VFX"}, insert_ok)
    pool = Pool(tl)
    session = dp.ResolveSession(tv.FakeResolve(tv.FakeProject(tl, pool)))
    settings = tw.xw.merge_settings({"projectroot": root.replace("\\", "/")})
    return session, settings, tl, pool, i_bg, i_vfx


def main():
    tmp = tempfile.mkdtemp()
    try:
        session, settings, tl, pool, i_bg, i_vfx = scenario(tmp, True)
        rep = dp.Report("t", ("a", "b"))
        dp.build_track(session, settings, "denoise", rep)
        print(rep.text())
        check(tl.names == {1: "BG", 2: "BG_denoise", 3: "VFX"}, "neue Spur BG_denoise direkt ueber BG: {}".format(tl.names))
        dn = tl.tracks[2]
        check(len(dn) == 1 and dn[0].start == 86400 and dn[0].dur == 128, "Denoise an gleicher Stelle, gleiche Laenge")
        check(dn[0].GetMediaPoolItem().first + dn[0].left == 1001, "framegenau: erstes Bild 1001 wie Original")
        check(dn[0].name == "JPT_0016_010_BG_denoise", "Clipname _BG_denoise")
        check(i_bg in tl.tracks[1] and i_bg.track == 1 and i_vfx.track == 3, "Original bleibt, VFX rutscht hoch")
        check(not rep.errors, "keine Fehler")

        rep = dp.Report("t", ("a", "b"))
        dp.build_track(session, settings, "denoise", rep)
        check(len(tl.tracks[2]) == 1 and any("schon ein Clip" in s for s in rep.skipped), "zweimal: nichts doppelt")

        # Resolve kann nicht einfuegen: Spur oben
        shutil.rmtree(tmp)
        os.makedirs(tmp)
        session, settings, tl, pool, i_bg, i_vfx = scenario(tmp, False)
        rep = dp.Report("t", ("a", "b"))
        dp.build_track(session, settings, "denoise", rep)
        check(tl.names.get(3) == "BG_denoise" and len(tl.tracks[3]) == 1 and any("ganz oben" in s for s in rep.info),
              "ohne Einfuegen: Spur oben, Hinweis im Bericht")

        # Denoise fehlt
        shutil.rmtree(tmp)
        os.makedirs(tmp)
        session, settings, tl, pool, i_bg, i_vfx = scenario(tmp, True, with_denoise=False)
        rep = dp.Report("t", ("a", "b"))
        dp.build_track(session, settings, "denoise", rep)
        check(len(tl.tracks) == 2 and any("Ordner fehlt" in s for s in rep.skipped), "ohne Denoise: keine Spur, Hinweis")

        # Copy und Denoise in einem Schritt: Copy ersetzt auf der Originalspur, zerschnittene Clips bleiben zerschnitten
        shutil.rmtree(tmp)
        os.makedirs(tmp)
        session, settings, tl, pool, i_bg, i_vfx = scenario(tmp, True)
        root = os.path.join(tmp, "JACKPOT")
        cp_dir = os.path.join(root, "SCENES", "JPT_0016_010", "FOOTAGE", "JPT_0016_010_BG")
        tv.touch_seq(cp_dir, "A001C003_250820_R1AB.", ".exr", 986, 1143)
        fg_dir = os.path.join(root, "SCENES", "JPT_0016_010", "FOOTAGE", "JPT_0016_010_FG")
        tv.touch_seq(fg_dir, "A001C003_250820_R1AB.", ".exr", 1001, 1128)
        m_cam = i_bg.mpi
        i_fg = tw.Item("JPT_0016_010_FG", m_cam, 15, 128, 86400, 2)
        cp2 = os.path.join(root, "SCENES", "JPT_0016_020", "FOOTAGE", "JPT_0016_020_BG")
        tv.touch_seq(cp2, "A001C003_250820_R1AB.", ".exr", 1026, 1045)
        i_bg2 = tw.Item("JPT_0016_020_BG", m_cam, 40, 20, 86528, 1)
        # BG von JPT_0016_010 mit Blade in zwei Stuecke geschnitten, Quelle laeuft durch
        i_bg_a = tw.Item("JPT_0016_010_BG", m_cam, 15, 60, 86400, 1)
        i_bg_b = tw.Item("JPT_0016_010_BG", m_cam, 75, 68, 86460, 1)
        tl.tracks = {1: [i_bg_a, i_bg_b, i_bg2], 2: [i_fg], 3: [i_vfx]}
        i_vfx.track = 3
        tl.names = {1: "BG", 2: "FG", 3: "VFX"}
        dp.preset(settings, "copy")["tracks"] = "BG, FG"
        rep = dp.Report("t", ("a", "b"))
        for pid in ("copy", "denoise"):
            dp.build_track(session, settings, pid, rep)
        print(rep.text())
        order = [tl.names[i] for i in sorted(tl.names)]
        check(order == ["BG", "BG_denoise", "FG", "VFX"], "Copy ohne eigene Spur, Denoise ueber BG: {}".format(order))
        bg = sorted(tl.tracks[1], key=lambda i: i.start)
        check([(i.start, i.dur) for i in bg] == [(86400, 60), (86460, 68), (86528, 20)], "Stuecke bleiben an Ort und Stelle")
        check(all(cp_dir in i.GetMediaPoolItem().dir or cp2 in i.GetMediaPoolItem().dir for i in bg),
              "alle BG-Stuecke zeigen auf die Kopie")
        check([i.GetMediaPoolItem().first + i.left for i in bg] == [1001, 1061, 1026], "framegenau wie vorher")
        check(bg[0].name == "JPT_0016_010_BG", "Clipname bleibt")
        fg = tl.tracks[3][0]
        check(fg_dir in fg.GetMediaPoolItem().dir and fg.GetMediaPoolItem().first + fg.left == 1001, "FG ersetzt")
        check(not rep.errors, "keine Fehler: " + str(rep.errors))
        rep = dp.Report("t", ("a", "b"))
        dp.build_track(session, settings, "copy", rep)
        check(not rep.done and any("schon die Kopie" in x for x in rep.skipped), "zweimal: nichts doppelt ersetzt")

        # Nuke-Render v01 pro Shot auf neue Spur VFX
        shutil.rmtree(tmp)
        os.makedirs(tmp)
        session, settings, tl, pool, i_bg, i_vfx = scenario(tmp, True)
        tl.names = {1: "BG", 2: "COMP"}
        root = os.path.join(tmp, "JACKPOT")
        rdir = os.path.join(root, "SCENES", "JPT_0016_010", "OUT", "JPT_0016_010_v01")
        rep = dp.Report("t", ("a", "b"))
        dp.build_track(session, settings, "nuke", rep)
        check(len(tl.tracks) == 2 and any("noch nicht gerendert" in x for x in rep.skipped), "ohne Render: Hinweis, keine Spur")
        tv.touch_seq(rdir, "JPT_0016_010_v01_", ".exr", 1001, 1128)
        rep = dp.Report("t", ("a", "b"))
        dp.build_track(session, settings, "nuke", rep)
        print(rep.text())
        check(tl.names.get(3) == "VFX" and len(tl.tracks[3]) == 1, "Spur VFX oben mit einem Clip pro Shot")
        r = tl.tracks[3][0]
        check(r.start == 86400 and r.dur == 128 and r.GetMediaPoolItem().first + r.left == 1001 and r.name == "JPT_0016_010_v01",
              "Render framegenau ab 1001 am Schnitt")

        # Denoise zu kurz
        m = dp.Media(os.path.join(tmp, "x"), "a.", ".exr", frames=list(range(1005, 1100)), pad=4)
        c = {"media": dp.Media(tmp, "a.", ".exr", frames=list(range(986, 1144)), pad=4), "left": 15, "duration": 128}
        span, problem = dp.export_span(c, m)
        check(span is None and "1001-1128" in problem, "Denoise deckt Schnitt nicht ab: gemeldet")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n{} Fehler".format(check.failed))
    sys.exit(1 if check.failed else 0)


if __name__ == "__main__":
    main()
