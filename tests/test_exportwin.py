# -*- coding: utf-8 -*-
"""Offline-Tests fuer das Fenster VFX Export (Planung, Tokens, Nuke-Skript, Batch).
Nachgebaut: JPT_0016_010 wie in Mins v00 aus Nuke Studio. Aufruf: python tests/test_exportwin.py"""
import copy
import os
import shutil
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import test_versions as tv  # noqa: E402
import vfx_exportwin as xw  # noqa: E402

check = tv.check


class Item(tv.FakeItem):
    def __init__(self, name, mpi, left, duration, start, track, props=None):
        tv.FakeItem.__init__(self, name, mpi, left, duration, track)
        self.start = start
        self.uid = tv._next_uid()
        self.exported = []

    def GetStart(self, subframe=False):
        return float(self.start)

    def GetUniqueId(self):
        return self.uid

    def ExportFrame(self, offset, opts):
        self.exported.append((offset, opts))
        open(opts["filePath"], "w").close()
        return {"success": True}


class MPI(tv.FakeMPI):
    def GetClipProperty(self, key=None):
        props = tv.FakeMPI.GetClipProperty(self)
        props.update({"Resolution": "6560x3100", "Start TC": "00:00:41:02"})
        return props if key is None else props.get(key, "")


class Timeline(tv.FakeTimeline):
    names = {1: "BG_denoise", 2: "BG", 3: "FG", 4: "VFX"}

    def GetTrackName(self, t, i):
        return self.names.get(i, "")

    def GetSetting(self, key):
        return {"timelineResolutionWidth": "3840", "timelineFrameRate": "24"}.get(key)


def seq_mpi(d, prefix, ext, a, b):
    return MPI(d, "{}[{}-{}]{}".format(prefix, a, b, ext), a, b)


def main():
    tmp = tempfile.mkdtemp()
    try:
        root = os.path.join(tmp, "JACKPOT")
        shot = os.path.join(root, "SCENES", "JPT_0016_010")
        cam = os.path.join(root, "IN", "VFX_Plates", "JPT_0016_010")
        tv.touch_seq(cam, "A001C003_250820_R1AB.", ".exr", 986, 1143)
        vfx = os.path.join(shot, "OUT", "JPT_0016_010_v03")
        tv.touch_seq(vfx, "JPT_0016_010_v03_", ".exr", 1001, 1128)
        os.makedirs(os.path.join(root, "NK"))
        open(os.path.join(root, "NK", "denoise_vorlage.nk"), "w").close()

        # Namen
        check(xw.clean_clip_name("JPT_0016_010_BG.[0986-1143].exr") == "JPT_0016_010_BG", "Clipname ohne Frames/Endung")
        check(xw.shot_for("JPT_0016_010_v03", vfx, ["BG", "BG_denoise", "VFX"]) == "JPT_0016_010", "Shot aus VFX-Clip")
        check(xw.shot_for("JPT_0016_010_BG_denoise", "", ["BG", "BG_denoise"]) == "JPT_0016_010", "Shot ohne _BG_denoise")
        check(xw.shot_for("JPT_0016_010_BG", "", ["BG", "BG_denoise"]) == "JPT_0016_010", "Shot ohne _BG")
        check(xw.shot_for("JPT_0016_010_BG_copy", "", ["BG", "BG_denoise"]) == "JPT_0016_010",
              "Build-Track-Clip _BG_copy auf Spur BG: gleicher Shot")
        check(xw.shot_for("A001C003_250820_R1AB", cam, ["BG"]) == "JPT_0016_010", "Kameraname: Shot aus Ordner")
        check(xw.shot_for("A001C003", "X:/JACKPOT/SCENES/JPT_0001_010/FOOTAGE/A001C003", []) == "JPT_0001_010",
              "Kameraname: Shot aus SCENES-Ordner")
        p, miss = xw.fill_tokens("{projectroot}/OUT/{DD}-{MM}-{YYYY}_x/{clip}.mov",
                                 xw.context_for({"root": "X:/J", "clip": "c", "shot": "s", "track": "t", "media": None}))
        check(p.startswith("X:/J/OUT/") and p.endswith("_x/c.mov") and not miss, "Tokens mit Datum")
        p, miss = xw.fill_tokens("{projectroot}/{bogus}", {"projectroot": "X:"})
        check(miss == ["bogus"], "unbekanntes Token gemeldet")
        check(xw.frame_file("a/b_####.exr", 7) == "a/b_0007.exr" and xw.frame_file("a/b.%04d.exr", 1001) == "a/b.1001.exr",
              "Framepfade aus #### und %04d")

        # Timeline wie JACKPOT: V4 VFX, V2 BG, V1 BG_denoise, Schnitt 128 Frames, Plate mit 15 Handles
        m_cam = seq_mpi(cam, "A001C003_250820_R1AB.", ".exr", 986, 1143)
        m_vfx = seq_mpi(vfx, "JPT_0016_010_v03_", ".exr", 1001, 1128)
        i_vfx = Item("JPT_0016_010_v03", m_vfx, 0, 128, 86400, 4)
        i_bg = Item("JPT_0016_010_BG", m_cam, 15, 128, 86400, 2)
        i_dn = Item("JPT_0016_010_BG_denoise", m_cam, 15, 128, 86400, 1)
        tl = Timeline({1: [i_dn], 2: [i_bg], 3: [], 4: [i_vfx]})
        pool = tv.FakePool()
        project = tv.FakeProject(tl, pool)
        session = xw.ResolveSession(tv.FakeResolve(project))
        settings = xw.merge_settings({"projectroot": root.replace("\\", "/")})
        for pid in ("copy", "denoise", "nuke", "thumbs"):
            xw.preset(settings, pid)["on"] = True
        clips, all_clips, scope = xw.collect_clips(session, settings)
        check(len(clips) == 3 and "whole timeline" in scope, "ohne Auswahl: ganze Timeline")
        check({c["shot"] for c in clips} == {"JPT_0016_010"}, "alle Clips Shot JPT_0016_010")
        tasks = xw.plan(clips, dict(settings, _all_clips=all_clips))
        kinds = sorted(t.extra["pid"] for t in tasks)
        check(kinds == ["copy", "denoise", "nuke", "thumbs"], "BG: Copy, Denoise, Thumb; ein Nuke-Skript pro Shot: " + str(kinds))
        cp = next(t for t in tasks if t.extra["pid"] == "copy")
        check(cp.target.endswith("SCENES/JPT_0016_010/FOOTAGE/JPT_0016_010_BG/A001C003_250820_R1AB.%04d.exr"),
              "Copy-Ziel wie 00_EXR_copy: " + cp.target)
        check(cp.extra["range"] == (986, 1143), "Copy: Schnitt plus alle 15 Handles der Quelle")
        dn = next(t for t in tasks if t.extra["pid"] == "denoise")
        check(dn.extra["range"] == (986, 1143) and "_BG_denoise/" in dn.target, "Denoise: Handles der Quelle, Ordner _BG_denoise")
        check(dn.problem is None, "Denoise-Vorlage gefunden")
        nk = next(t for t in tasks if t.extra["pid"] == "nuke")
        check(nk.target.endswith("SCENES/JPT_0016_010/NK/JPT_0016_010_comp_v01.nk"), "nk-Name wie Preset 02")
        check([r["clip"]["track"] for r in nk.extra["reads"]] == ["VFX", "BG", "BG_denoise"], "Reads oben nach unten")
        reads = {r["clip"]["track"]: r for r in nk.extra["reads"]}
        check(reads["BG"]["path"].endswith("FOOTAGE/JPT_0016_010_BG/A001C003_250820_R1AB.%04d.exr")
              and reads["BG"]["range"] == (986, 1143), "BG-Read zeigt auf die Kopie mit Handles")
        check("FOOTAGE/JPT_0016_010_BG_denoise/" in reads["BG_denoise"]["path"]
              and reads["BG_denoise"]["range"] == (986, 1143), "BG_denoise-Read zeigt auf den Denoise")
        check(reads["VFX"]["path"].endswith("OUT/JPT_0016_010_v03/JPT_0016_010_v03_%04d.exr"), "VFX-Read Original")

        # Nur Nuke-Skript, Kopie liegt halb auf der Platte (laeuft noch): voller Bereich
        half = os.path.dirname(cp.target)
        tv.touch_seq(half, "A001C003_250820_R1AB.", ".exr", 1001, 1050)
        solo = xw.merge_settings({"projectroot": root.replace("\\", "/")})
        xw.preset(solo, "nuke")["on"] = True
        nk2 = next(t for t in xw.plan(clips, dict(solo, _all_clips=all_clips)) if t.extra["pid"] == "nuke")
        bg2 = next(r for r in nk2.extra["reads"] if r["clip"]["track"] == "BG")
        check(bg2["path"].endswith("FOOTAGE/JPT_0016_010_BG/A001C003_250820_R1AB.%04d.exr") and bg2["range"] == (986, 1143),
              "Nuke allein: Read auf halb fertige Kopie mit vollem Bereich ({})".format(bg2["range"]))
        shutil.rmtree(half)

        text = xw.nuke_script(nk, settings, 24)
        check("name BG_HiddenOUT" in text and "name BG_denoise_HiddenOUT" in text and "name VFX_HiddenOUT" in text,
              "HiddenOUT for every track")
        xw.preset(settings, "nuke")["hidden_except"] = "VFX"
        check("VFX_HiddenOUT" not in xw.nuke_script(nk, settings, 24), "HiddenOUT except VFX")
        xw.preset(settings, "nuke")["hidden_except"] = ""
        check("label \"<center>JPT_0016_010_Render\"" in text, "Render-Backdrop fuer ShotSetup")
        check(text.count("TimeClip {") == 3 and "name AddTimeCode1" in text and "name Write_exr" in text
              and "name Viewer1" in text, "TimeClips, AddTimeCode1, Write_exr, Viewer1 wie v00")
        check("OUT/JPT_0016_010_v01/JPT_0016_010_v01_####.exr" in text and "dw_compression_level 150" in text,
              "Write wie Preset 02 (DWAA 150)")
        # Frame-Zuordnung: Quelle 1001 liegt auf 1001
        bg_block = text.split("FOOTAGE/JPT_0016_010_BG/")[1].split("}")[0]
        check("frame 986" in bg_block and "first 986" in bg_block, "BG-Kopie 986-1143: Quelle 1001 liegt auf 1001")
        dn_block = text.split("FOOTAGE/JPT_0016_010_BG_denoise/")[1].split("}")[0]
        check("frame 986" in dn_block, "Denoise ab 986: Quelle 1001 liegt auf 1001")
        check("startcode 00:00:41:02" in text and 'format "6560 3100 0 0 6560 3100 1 "' in text, "Timecode und Format")

        # Ausfuehren: .nk schreiben, Thumbnail, Batch
        report = xw.execute(session, tasks, dict(settings, _all_clips=all_clips), launch=False)
        check(os.path.isfile(nk.target), ".nk geschrieben")
        check(i_bg.exported and i_bg.exported[0][1]["maxDimension"] == 480, "Thumbnail 480 vom BG-Clip")
        bat = [d for d in report.done if d.startswith("Background")]
        check(bat and "1 copies, 2 Nuke jobs" in bat[0], "Batch: 1 Kopie, Denoise + ShotSetup, kein Render: " + str(bat))
        batfile = bat[0].split("(")[-1].rstrip(")")
        body = open(batfile, encoding="utf-8").read()
        check(body.index("robocopy") < body.index("-t "), "erst kopieren, dann Nuke")
        check(body.count("A001C003_250820_R1AB.") >= 128, "128 Frames in der Kopierliste")
        jobs = open(os.path.join(os.path.dirname(batfile), "nuke_jobs.json"), encoding="utf-8").read()
        import json as _json
        order = [j["type"] for j in _json.loads(jobs)["jobs"]]
        check(order == ["denoise", "shotsetup"], "Reihenfolge Denoise, ShotSetup, Rendern nicht mehr dabei: {}".format(order))
        check(jobs.index('"denoise"') < jobs.index('"shotsetup"'), "Denoise vor ShotSetup (Analyze braucht Frames)")

        # nicht ueberschreiben
        tasks2 = xw.plan(clips, dict(settings, _all_clips=all_clips))
        nk2 = next(t for t in tasks2 if t.extra["pid"] == "nuke")
        check(nk2.problem and "not overwritten" in nk2.problem, "vorhandene .nk wird nicht ueberschrieben")
        check([t.target for t in xw.existing_nuke_tasks(tasks2)] == [nk2.target], "vorhandene .nk fuer die Rueckfrage gelistet")
        with open(nk2.target, "w") as fh:
            fh.write("ALT")
        baks = xw.allow_overwrite(tasks2, stamp="20261215_120000")
        check(baks == [nk2.target + ".bak_20261215_120000"] and open(baks[0]).read() == "ALT", "Sicherung .bak_<Datum> angelegt")
        check(nk2.problem is None and nk2.extra.get("overwrite"), "nach Bestaetigung freigegeben")
        rep2 = xw.execute(session, tasks2, dict(settings, _all_clips=all_clips), launch=False)
        check(open(nk2.target).read() != "ALT" and any("(overwritten)" in d for d in rep2.done), ".nk neu geschrieben")
        os.remove(baks[0])

        # 05 Nuke rendern: eigener Schritt, rendert nur vorhandene Skripte
        rs = xw.merge_settings({"projectroot": root.replace("\\", "/"), "version": 3})
        xw.preset(rs, "render")["on"] = True
        rt = xw.plan(clips, dict(rs, _all_clips=all_clips))
        check([t.extra["pid"] for t in rt] == ["render"] and rt[0].problem is None and rt[0].target == nk2.target,
              "Render-Task fuer vorhandenes Skript")
        rep3 = xw.execute(session, rt, dict(rs, _all_clips=all_clips), launch=False)
        b3 = [d for d in rep3.done if d.startswith("Background")]
        jobs3 = _json.loads(open(os.path.join(os.path.dirname(b3[0].split("(")[-1].rstrip(")")), "nuke_jobs.json"),
                                 encoding="utf-8").read())["jobs"]
        check([j["type"] for j in jobs3] == ["render"] and jobs3[0]["nk"] == nk2.target, "nur Render-Job: " + str(jobs3))
        xw.preset(rs, "render")["nkversion"] = "v09"
        rt9 = xw.plan(clips, dict(rs, _all_clips=all_clips))
        check(rt9[0].problem and "missing" in rt9[0].problem, "Skript v09 fehlt: gemeldet, nichts gerendert")
        # Latest: highest existing script version per shot
        nkdir = os.path.dirname(nk2.target)
        for v in ("v00", "v03", "v02"):
            open(os.path.join(nkdir, "JPT_0016_010_comp_{}.nk".format(v)), "w").close()
        xw.preset(rs, "render")["latest"] = True
        rl = xw.plan(clips, dict(rs, _all_clips=all_clips))
        check(rl[0].problem is None and rl[0].target.endswith("JPT_0016_010_comp_v03.nk")
              and rl[0].extra["write"].endswith("JPT_0016_010_v03/JPT_0016_010_v03_####.exr"),
              "latest: v03 script and v03 write: " + str((rl[0].target, rl[0].problem)))
        check([t["name"] for t in xw.DEFAULT_SETTINGS["presets"]][2:5] == ["02 Nuke Script", "03 Nuke Script Render",
                                                                            "04 Review MOV"], "order 02, 03, 04")
        old = xw.merge_settings({"presets": [{"id": "nuke", "nkversion": "v00", "render": True}]})
        check(xw.preset(old, "render")["nkversion"] == "v00" and "render" not in xw.preset(old, "nuke"),
              "alte Einstellungen: Version fuer 05 aus 02 uebernommen")

        # Auswahl + Spurfilter
        tl.selected = [i_vfx]
        xw.preset(settings, "review")["on"] = True
        clips, all_clips, scope = xw.collect_clips(session, settings)
        tasks = xw.plan(clips, dict(settings, _all_clips=all_clips))
        check([t.extra["pid"] for t in tasks] == ["nuke", "review"], "markierter VFX-Clip: Review + Nuke-Skript")
        rv = tasks[-1]
        check(rv.target.endswith("_VFX-review/JPT_0016_010_v03.mov"), "Review-Ziel {clip}.mov")

        # Review-Jobs: Deliver-Page und Format nur einmal, ein Job pro Clip
        calls, codecs, sent = [], [], []
        refuse_extra = []

        class RP(object):
            def GetRenderCodecs(self, fmt):
                return {"H.264": "H264", "DNxHD 422 10-bit 220x": "DNxHD220x", "DNxHR HQX 10-bit": "DNxHRHQX"}

            def SetCurrentRenderMode(self, m):
                calls.append("mode")
                return True

            def SetCurrentRenderFormatAndCodec(self, f, c):
                calls.append("format")
                codecs.append(c)
                return True

            def SetRenderSettings(self, s):
                calls.append("settings")
                if refuse_extra and "EncodingProfile" in s:
                    return False
                sent.append(s)
                return True

            def AddRenderJob(self):
                calls.append("job")
                return "j{}".format(calls.count("job"))

            def StartRendering(self, jobs):
                calls.append("render")
                return False

        class RR(object):
            def OpenPage(self, name):
                calls.append("page:" + name)
                return True

        class RS(object):
            project, resolve = RP(), RR()

        rt = [rv, xw.Task("Review", rv.clip, rv.target.replace("v03.mov", "v03b.mov"), pid="review")]
        rep = xw.Report("x")
        xw.run_review(RS(), rt, settings, rep)
        check(calls.count("page:deliver") == 1 and calls.count("format") == 1 and calls.count("mode") == 1,
              "Deliver-Page, Modus und Format nur einmal: " + str(calls))
        check(calls.count("job") == 2 and calls.index("page:deliver") < calls.index("settings"),
              "zwei Jobs, Page vor den Settings")
        check(calls.count("render") == 1 and len(rep.errors) == 2 and "did not start" in rep.errors[0],
              "Review-Jobs werden gleich gerendert; startet Resolve nicht, steht es im Bericht")
        check(codecs == ["H264"] and all((x["FormatWidth"], x["FormatHeight"]) == (3840, 2160) for x in sent)
              and all(x["EncodingProfile"] == "High" and x["VideoQuality"] == 80000 for x in sent),
              "Review: H.264 High, 4K UHD, 80 Mbit/s wie das Nuke-Preset fuer OpenReview: " + str(sent[:1]))
        hd = copy.deepcopy(settings)
        xw.preset(hd, "review")["resolution"] = "HD"
        del codecs[:], sent[:]
        xw.run_movs(RS(), rt, hd, xw.Report("x"))
        check([(x["FormatWidth"], x["VideoQuality"]) for x in sent] == [(1920, 30000)] * 2, "Review in HD: 30 Mbit/s")
        del sent[:]
        refuse_extra.append(1)
        rep = xw.Report("x")
        xw.run_movs(RS(), rt, settings, rep)
        check(len(sent) == 2 and "EncodingProfile" not in sent[0]
              and any("Resolve's H.264 defaults" in e for e in rep.errors),
              "kennt Resolve Profil/Bitrate nicht: trotzdem rendern, Hinweis im Bericht")
        del refuse_extra[:]

        # 04b Edit MOV: eigenes Ziel, DNxHD in HD, DNxHR HQX in 4K, kein H.264-Zusatz
        ed = copy.deepcopy(settings)
        xw.preset(ed, "review")["on"] = False
        xw.preset(ed, "edit")["on"] = True
        et = [t for t in xw.plan(clips, dict(ed, _all_clips=all_clips)) if t.extra["pid"] == "edit"]
        check(len(et) == 1 and et[0].target.endswith("_VFX-edit/JPT_0016_010_v03.mov"), "Edit-Ziel {clip}.mov")
        del codecs[:], sent[:]
        xw.run_movs(RS(), et, ed, xw.Report("x"))
        check(codecs == ["DNxHRHQX"] and sent[0]["FormatWidth"] == 3840 and "EncodingProfile" not in sent[0],
              "Edit in 4K: DNxHR HQX")
        xw.preset(ed, "edit")["resolution"] = "HD"
        del codecs[:], sent[:]
        xw.run_movs(RS(), et, ed, xw.Report("x"))
        check(codecs == ["DNxHD220x"] and sent[0]["FormatWidth"] == 1920, "Edit in HD: DNxHD 220x")
        old_saved = xw.merge_settings({"presets": [{"id": "review", "codec": "DNxHD", "on": True}]})
        check(xw.mov_size(old_saved, "review") == (3840, 2160) and "codec" not in xw.preset(old_saved, "review")
              and xw.preset(old_saved, "edit")["on"] is False,
              "alte Einstellungen: Review wird H.264 4K, Edit bleibt aus")

        # Zerschnittene Stuecke desselben Clips werden ein Shot (Review-MOV ueber alle Stuecke)
        m = object()
        pieces = [{"track_index": 3, "clip": "JPT_0049A_010_v03", "media": None, "start": 100, "end": 131,
                   "duration": 31, "left": 0},
                  {"track_index": 3, "clip": "JPT_0049A_010_v03", "media": None, "start": 131, "end": 161,
                   "duration": 30, "left": 31},
                  {"track_index": 3, "clip": "JPT_0049A_010_v03", "media": None, "start": 161, "end": 206,
                   "duration": 45, "left": 61},
                  {"track_index": 3, "clip": "JPT_0049A_020_v05", "media": None, "start": 206, "end": 275,
                   "duration": 69, "left": 0},
                  {"track_index": 3, "clip": "JPT_0049A_020_v05", "media": None, "start": 300, "end": 320,
                   "duration": 20, "left": 200}]
        merged = xw.merge_pieces(pieces)
        check(len(merged) == 3 and merged[0]["start"] == 100 and merged[0]["end"] == 206
              and merged[0]["duration"] == 106 and merged[0]["pieces"] == 3, "3 Stuecke -> ein Shot 100-206")
        check(merged[1]["end"] == 275 and merged[2]["start"] == 300, "Luecke/Sprung bleibt getrennt")
        st = xw.merge_settings({"start_frame": 99, "presets": [{"id": "thumbs", "size": 99}]})
        check(st["start_frame"] == 1001 and xw.preset(st, "thumbs")["size"] == 480,
              "gekappte 99 werden zu 1001 und 480")

        # Einstellungen
        sp = os.path.join(tmp, "s", "p.json")
        xw.preset(settings, "copy")["path"] = "{projectroot}/X/{shot}/{filename}"
        xw.save_settings(settings, sp)
        back = xw.load_settings(sp)
        check(xw.preset(back, "copy")["path"] == "{projectroot}/X/{shot}/{filename}", "Pfade gespeichert und geladen")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    class FakeFu(object):
        def __init__(self, answer):
            self.answer, self.asked = answer, None

        def RequestDir(self, start):
            self.asked = start
            return self.answer
    fu = FakeFu("X:\\Constantin\\JACKPOT\\")
    check(xw.pick_dir(fu, "X:\\Constantin") == "X:\\Constantin\\JACKPOT" and fu.asked == "X:\\Constantin",
          "Ordnerdialog: Pfad ohne Trenner am Ende")
    check(xw.pick_dir(FakeFu(None)) == "", "Ordnerdialog abgebrochen: Feld bleibt")
    check(xw.pick_dir(FakeFu("X:\\")) == "X:\\", "Laufwerk bleibt X:\\")
    import datetime as _dt
    day = _dt.datetime(2026, 12, 15)
    clip = {"root": "X:/Constantin/JACKPOT", "shot": "JPT_0016_010", "track": "BG"}
    check(xw.tokenize_dir("X:\\Constantin\\JACKPOT\\SCENES\\JPT_0016_010\\FOOTAGE\\JPT_0016_010_BG", clip, today=day)
          == "{projectroot}/SCENES/{shot}/FOOTAGE/{shot}_{track}", "Ordner zurueck in Tokens")
    check(xw.tokenize_dir("X:/Constantin/JACKPOT/OUT/15-12-2026_VFX-review", clip, today=day)
          == "{projectroot}/OUT/{DD}-{MM}-{YYYY}_VFX-review", "Datum wird Token")
    check(xw.tokenize_dir("D:/woanders/BGX", clip, today=day) == "D:/woanders/BGX", "fremder Ordner bleibt absolut")
    check(xw.template_with_dir("{projectroot}/SCENES/{shot}/FOOTAGE/{shot}_{track}/{filename}", "D:/neu")
          == "D:/neu/{filename}", "Dateiteil der Vorlage bleibt")

    class PickFu(FakeFu):
        def RequestFile(self, start):
            self.asked = start
            return self.answer
    fu = PickFu("X:\\Constantin\\JACKPOT\\SCENES\\JPT_0016_010\\PLATES")
    new = xw.pick_for_field(fu, "path_copy", "{projectroot}/SCENES/{shot}/FOOTAGE/{shot}_{track}/{filename}",
                            "X:/Constantin/JACKPOT", [xw.Task("copy", clip, "")])
    check(new == "{projectroot}/SCENES/{shot}/PLATES/{filename}", "Pfadfeld: Ordner gewaehlt, Tokens bleiben ({})".format(new))
    fu = PickFu("X:\\Constantin\\JACKPOT\\NK\\neat_v6.nk")
    new = xw.pick_for_field(fu, "template_denoise", "{projectroot}/NK/denoise_vorlage.nk", "X:/Constantin/JACKPOT", [])
    check(new == "{projectroot}/NK/neat_v6.nk", "Neat-Vorlage: Datei mit {projectroot}")
    fu = PickFu("C:\\Program Files\\Nuke17.0v1\\Nuke17.0.exe")
    check(xw.pick_for_field(fu, "nuke_exe", "", "", []) == "C:\\Program Files\\Nuke17.0v1\\Nuke17.0.exe", "Nuke.exe absolut")
    check(set(xw.PICKERS) >= {"projectroot", "nuke_exe", "nuke_dir", "template_denoise", "write_nuke", "path_review"},
          "alle Pfadfelder haben einen Knopf")
    st = xw.load_settings.__globals__["_copy"].deepcopy(xw.DEFAULT_SETTINGS)
    for pid in ("copy", "nuke", "review"):
        xw.preset(st, pid)["on"] = True
    check(xw.only_one_on(st) == "copy" and [p["id"] for p in st["presets"] if p["on"]] == ["copy"],
          "nur ein Export aktiv (alte Einstellung mit mehreren: der erste bleibt)")
    check(xw.only_one_on(st, "review") == "review" and sum(p["on"] for p in st["presets"]) == 1, "Wechsel auf Review")
    m = xw.merge_settings({"version": 1, "presets": [{"id": "copy", "range": "cut", "handles": 0},
                                                      {"id": "denoise", "range": "cut", "handles": 8}]})
    check(xw.preset(m, "copy")["range"] == "auto" and xw.preset(m, "denoise")["range"] == "auto",
          "alte Einstellungen: Copy und Denoise auf Handles der Quelle umgestellt")
    long = {"media": xw.Media("d", "a.", ".exr", frames=list(range(1, 5001)), pad=4), "left": 2000, "duration": 100}
    check(xw.source_range(long, "auto", 0) == (2001 - 48, 2100 + 48), "langes Kamera-Original: hoechstens 48 Handles")
    class Proj(object):
        def GetName(self):
            return "JACKPOT VFX/05"

        def GetUniqueId(self):
            return "a1b2-c3d4-e5f6-7788-99aa"
    tmp2 = tempfile.mkdtemp()
    old = os.environ.get("APPDATA")
    os.environ["APPDATA"] = tmp2
    try:
        st, src = xw.load_project_settings(Proj())
        check(src == "standard", "ohne Projektdatei: Standard")
        xw.preset(st, "nuke")["nkversion"] = "v07"
        xw.save_settings(st, xw.project_settings_path(Proj()))
        st2, src2 = xw.load_project_settings(Proj())
        check(src2 == "projekt" and xw.preset(st2, "nuke")["nkversion"] == "v07", "Projekt-Einstellungen geladen")
        check(xw.preset(xw.load_settings(), "nuke")["nkversion"] != "v07", "Standard bleibt unberuehrt")
        check(os.path.basename(xw.project_settings_path(Proj())) == "JACKPOT_VFX_05_a1b2c3d4e5f6.json", "Dateiname aus Name und ID")
    finally:
        if old is None:
            del os.environ["APPDATA"]
        else:
            os.environ["APPDATA"] = old
        shutil.rmtree(tmp2, ignore_errors=True)
    # Long ref movie cut with Copy Cuts: EXR Copy renders the piece as ProRes Proxy, not the whole file
    tmpm = tempfile.mkdtemp()
    try:
        long_mov = xw.Media(os.path.join(tmpm, "IN"), "ref_long", ".mov", filename="ref_long.mov")
        rc = {"clip": "JPT_0001_010", "track": "REF", "track_index": 3, "shot": "JPT_0001_010", "media": long_mov,
              "root": tmpm.replace("\\", "/"), "start": 86400, "end": 86450, "duration": 50, "left": 1000,
              "frames": 5000, "fps": 25.0, "version": None, "resolution": (1920, 1080), "start_tc": None}
        ms = xw.merge_settings({"version": 3})
        xw.preset(ms, "copy")["on"] = True
        xw.preset(ms, "copy")["tracks"] = "REF"
        mt = xw.plan([rc], dict(ms, _all_clips=[rc]))
        check(len(mt) == 1 and mt[0].extra.get("piece") and mt[0].target.endswith("FOOTAGE/JPT_0001_010_REF/JPT_0001_010_REF.mov")
              and mt[0].extra["range"] == (953, 1098) and mt[0].problem is None,
              "movie: piece target and range cut + 48 handles: " + str((mt[0].target, mt[0].extra["range"])))
        bat, jobs = xw.write_batch(mt, ms, tmpm)
        check([j["type"] for j in jobs] == ["movpiece"] and jobs[0]["first"] == 953 and jobs[0]["frames"] == 5000
              and "robocopy" not in open(bat).read() and "ref_long.mov\" " not in open(bat).read(),
              "movie: Nuke ProRes job instead of a copy")
        path, rng, shift = xw.read_source(rc, ms, {"copy": xw.preset(ms, "copy")}, lambda p: False)
        check(path == mt[0].target and rng == (1, 146) and shift == 952, "Nuke Read on the piece: " + str((rng, shift)))
        nt = xw.Task("Nuke Script", rc, "x.nk", reads=[{"clip": rc, "path": path, "range": rng, "shift": shift}],
                     write="o_####.exr", pid="nuke")
        txt = xw.nuke_script(nt, ms, 25)
        check(" frame 953" in txt.split("Read {")[1], "piece frame 49 (cut in) lands on 1001: start at 953")
        rc2 = dict(rc, media=xw.Media(os.path.dirname(mt[0].target), "JPT_0001_010_REF", ".mov",
                                     filename="JPT_0001_010_REF.mov"))
        again = xw.plan([rc2], dict(ms, _all_clips=[rc2]))
        check(again[0].problem and "already" in again[0].problem, "piece is not exported again onto itself")
    finally:
        shutil.rmtree(tmpm, ignore_errors=True)

    # Layers: <shot>_<anything> joins the shot if that shot exists
    cl = xw.unify_shots([{"shot": n} for n in ("JPT_0001_010", "JPT_0001_010_L1", "JPT_0001_010_smoke",
                                                  "JPT_0001_0100", "smoke_fire")])
    check([c["shot"] for c in cl] == ["JPT_0001_010", "JPT_0001_010", "JPT_0001_010", "JPT_0001_0100", "smoke_fire"],
          "layer clips joined to the shot: " + str([c["shot"] for c in cl]))
    check(xw.shot_for("JPT_0001_010_Layer 1", "", ["BG", "Layer 1"]) == "JPT_0001_010", "track name with a space")
    hid = xw.HIDDEN_OUT.format(track=xw.node_name("Layer 1"), x=0, y=0)
    check("name Layer_1_HiddenOUT" in hid, "HiddenOUT name without spaces")
    review_frames()
    print("\n{} Fehler".format(check.failed))
    return check.failed


def _atom(kind, payload):
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def fake_mov(path, frame, flags=0, fps=25, colr=(2, 8, 2)):
    """Kleinstes MOV mit Video- und Timecode-Spur wie aus Resolve: Index (moov) am Ende."""
    ftyp = _atom(b"ftyp", b"qt  \0\0\0\0qt  ")
    mdat = _atom(b"mdat", b"VIDEODATA" + struct.pack(">I", frame))
    sample_at = len(ftyp) + 8 + 9

    def trak(handler, stsd_entry, offset):
        hdlr = _atom(b"hdlr", b"\0" * 4 + b"mhlr" + handler + b"\0" * 12 + b"\0")
        stsd = _atom(b"stsd", b"\0" * 4 + struct.pack(">I", 1) + stsd_entry)
        stco = _atom(b"stco", b"\0" * 4 + struct.pack(">II", 1, offset))
        stbl = _atom(b"stbl", stsd + stco)
        return _atom(b"trak", _atom(b"mdia", hdlr + _atom(b"minf", stbl)))

    # Bildbeschreibung: 78 feste Bytes, dann colr wie aus Resolve (ACES: nur "linear").
    colr_atom = _atom(b"colr", b"nclc" + struct.pack(">HHH", *colr)) if colr else b""
    vide = trak(b"vide", _atom(b"avc1", b"\0" * 78 + colr_atom), len(ftyp) + 8)
    tmcd_entry = _atom(b"tmcd", b"\0" * 6 + struct.pack(">H", 1) + b"\0" * 4
                       + struct.pack(">IIIBB", flags, fps * 100, 100, fps, 0))
    moov = _atom(b"moov", _atom(b"mvhd", b"\0" * 100) + vide + trak(b"tmcd", tmcd_entry, sample_at))
    with open(path, "wb") as fh:
        fh.write(ftyp + mdat + moov)


def review_frames():
    """Review-MOV: nach dem Rendern traegt das MOV die Framenummer am Schnitt als Timecode."""
    tmp = tempfile.mkdtemp()
    try:
        mov = os.path.join(tmp, "JPT_0016_010_v03.mov")
        fake_mov(mov, 90000)  # 01:00:00:00 bei 25 fps, wie Resolve ihn schreibt
        size = os.path.getsize(mov)
        check(xw.read_start_frame(mov) == 90000, "Resolves Timeline-Timecode gelesen")
        check(xw.set_start_frame(mov, 1009) == 1 and xw.read_start_frame(mov) == 1009
              and os.path.getsize(mov) == size, "Startframe 1009 geschrieben, Datei sonst gleich gross")
        with open(mov, "rb") as fh:
            check(b"VIDEODATA" in fh.read(), "Videodaten unberuehrt")
        drop = os.path.join(tmp, "drop.mov")
        fake_mov(drop, 90000, flags=1)
        try:
            xw.set_start_frame(drop, 1001)
            check(False, "Drop-Frame-Timecode darf nicht ueberschrieben werden")
        except RuntimeError:
            check(xw.read_start_frame(drop) == 90000, "Drop-Frame-Timecode bleibt, wie er ist")

        check(xw.colour_tags(mov) == (2, 8, 2), "Resolve-ACES-Etikett gelesen: nur Transfer linear")
        check(xw.tag_rec709(mov) == (2, 8, 2) and xw.colour_tags(mov) == (1, 1, 1)
              and os.path.getsize(mov) == size, "auf Rec.709 1-1-1 gesetzt wie die Nuke-MOVs")
        check(xw.tag_rec709(mov) is None, "schon Rec.709: nichts geaendert")
        hdr = os.path.join(tmp, "hdr.mov")
        fake_mov(hdr, 0, colr=(9, 16, 9))
        check(xw.tag_rec709(hdr) is None and xw.colour_tags(hdr) == (9, 16, 9), "vollstaendiges Etikett (HDR) bleibt")
        bare = os.path.join(tmp, "bare.mov")
        fake_mov(bare, 0, colr=None)
        try:
            xw.tag_rec709(bare)
            check(False, "ohne colr-Atom muss es gemeldet werden")
        except RuntimeError:
            check(True, "ohne colr-Atom: Meldung statt stiller Aenderung")

        seq = xw.Media(tmp, "JPT_0016_010_v03.", ".exr", frames=range(1001, 1101), pad=4)
        check(xw.review_start_frame({"media": seq, "left": 8}) == 1009, "Framenummer am Schnitt: 1001 + 8 Handle")
        movie = xw.Media(tmp, "ref", ".mov", filename="ref.mov")
        check(xw.review_start_frame({"media": movie, "left": 8}) is None, "Filmquelle: Resolves Timecode bleibt")

        fake_mov(mov, 90000)
        other = os.path.join(tmp, "JPT_0016_020_v01.mov")
        fake_mov(other, 90000)
        status = {"a": ["Rendering", "Complete"], "b": ["Rendering", "Failed"]}
        busy = [True, False]

        class P(object):
            def GetRenderCodecs(self, fmt):
                return {"H.264": "H264", "DNxHD 422 10-bit 220x": "DNxHD220x", "DNxHR HQX 10-bit": "DNxHRHQX"}

            def SetCurrentRenderMode(self, m):
                return True

            def SetCurrentRenderFormatAndCodec(self, f, c):
                return True

            def SetRenderSettings(self, s):
                return True

            def AddRenderJob(self):
                return added.pop(0)

            def StartRendering(self, jobs):
                started.append(list(jobs))
                return True

            def IsRenderingInProgress(self):
                return busy.pop(0) if busy else False

            def GetRenderJobStatus(self, job):
                st = status[job]
                return {"JobStatus": st.pop(0) if len(st) > 1 else st[0]}

            def GetRenderJobList(self):
                return [{"JobId": "a", "TargetDir": tmp, "OutputFilename": "JPT_0016_010_v03.mov"},
                        {"JobId": "b", "TargetDir": tmp, "OutputFilename": "JPT_0016_020_v01.mov"}]

        class S(object):
            project, resolve = P(), None

        started, added = [], ["a", "b"]
        clip_a = {"start": 100, "end": 130, "media": seq, "left": 8, "clip": "JPT_0016_010_v03"}
        clip_b = {"start": 130, "end": 160, "media": seq, "left": 0, "clip": "JPT_0016_020_v01"}
        rt = [xw.Task("Review", clip_a, mov, pid="review"), xw.Task("Review", clip_b, other, pid="review")]
        rep = xw.Report("x")
        xw.run_review(S(), rt, xw.merge_settings({}), rep, sleep=lambda s: None)
        check(started == [["a", "b"]], "beide Review-Jobs gleich gerendert: " + str(started))
        check(xw.read_start_frame(mov) == 1009 and xw.colour_tags(mov) == (1, 1, 1)
              and any("starts at frame 1009, tagged Rec.709" in d for d in rep.done),
              "fertiges MOV beginnt bei 1009 und ist Rec.709: " + str(rep.done))
        check(xw.colour_tags(other) == (2, 8, 2), "fehlgeschlagener Render: Etikett unberuehrt")
        check(xw.read_start_frame(other) == 90000 and any("render failed" in e for e in rep.errors),
              "fehlgeschlagener Render bleibt unberuehrt und steht im Bericht: " + str(rep.errors))

        # Edit-MOV: Timecode von Resolve bleibt (Conform), Etikett wird Rec.709
        fake_mov(mov, 90000)
        status.update({"a": ["Complete"]})
        added[:] = ["a"]
        rep = xw.Report("x")
        xw.run_movs(S(), [xw.Task("Edit", clip_a, mov, pid="edit")], xw.merge_settings({}), rep, sleep=lambda s: None)
        check(xw.read_start_frame(mov) == 90000 and xw.colour_tags(mov) == (1, 1, 1)
              and any(d.startswith("Edit MOV") and "tagged Rec.709" in d for d in rep.done),
              "Edit-MOV: Resolve-Timecode bleibt, Rec.709: " + str(rep.done))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
