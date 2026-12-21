# -*- coding: utf-8 -*-
"""Offline tests for VFX Prepare Shots (scan table and chained run). Run: python tests/test_prepare.py"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import test_versions as tv  # noqa: E402
import vfx_exportwin as xw  # noqa: E402
import vfx_prepare as pr  # noqa: E402

check = tv.check


def seq(directory, prefix, first, last, skip=()):
    tv.touch_seq(directory, prefix, ".exr", first, last, skip)
    return next(m for m in xw.scan_dir(directory) if m.is_sequence)


def clip(name, media, track, idx, left, dur, start, root, frames=0):
    c = {"clip": name, "track": track, "track_index": idx, "media": media, "left": left, "duration": dur,
         "start": start, "end": start + dur, "root": root, "frames": frames, "fps": 24.0,
         "resolution": (1920, 1080), "start_tc": None, "item": None}
    tok = xw.last_version_token(name)
    c["version"] = tok.group(0) if tok else None
    c["shot"] = xw.shot_for(name, media.dir if media else "", ["BG", "FG", "VFX", "Layer 1", "REF"])
    return c


def main():
    tmp = tempfile.mkdtemp()
    try:
        root = os.path.join(tmp, "JACKPOT").replace("\\", "/")
        bg = seq(os.path.join(root, "IN", "plates", "A001"), "A001C003.", 986, 1143)
        bg2 = seq(os.path.join(root, "IN", "plates", "A002"), "A002C001.", 1001, 1050, skip=(1020,))
        vfx = seq(os.path.join(root, "SCENES", "JPT_0016_010", "OUT", "JPT_0016_010_v03"), "JPT_0016_010_v03_", 1001, 1128)
        l1 = seq(os.path.join(root, "IN", "elements", "smoke"), "smoke.", 1, 300)
        clips = [
            clip("JPT_0016_010_BG", bg, "BG", 1, 15, 128, 86400, root),
            clip("JPT_0016_010_v03", vfx, "VFX", 4, 0, 128, 86400, root),
            clip("JPT_0016_010_L1", l1, "Layer 1", 3, 100, 128, 86400, root),
            clip("smoke_fire_01", l1, "Layer 1", 3, 0, 40, 86600, root),
            clip("JPT_0020_010_BG", bg2, "BG", 1, 0, 50, 87000, root),
        ]
        xw.unify_shots(clips)
        settings = xw.merge_settings({"projectroot": root, "version": 4})
        rows = pr.scan(clips, settings)
        by = {r["clip"]["clip"]: r for r in rows}
        check([r["shot"] for r in rows][:3] == ["JPT_0016_010"] * 3, "shot JPT_0016_010 with 3 clips")
        check([r["clip"]["track"] for r in rows][:3] == ["VFX", "Layer 1", "BG"], "sorted top track first")
        check(by["JPT_0016_010_BG"]["role"] == "plate" and by["JPT_0016_010_v03"]["role"] == "vfx"
              and by["JPT_0016_010_L1"]["role"] == "layer", "roles plate, vfx, layer")
        check(by["JPT_0016_010_BG"]["handles"] == "15 / 15" and not by["JPT_0016_010_BG"]["warnings"],
              "plate: 15 handles each side, no warning: " + str(by["JPT_0016_010_BG"]))
        check(any("not copied" in w["text"] and w["level"] == "info" for w in by["JPT_0016_010_L1"]["warnings"]), "layer not on Copy tracks: warned")
        check(any("own shot" in w["text"] and "Rename" in w["fix"] for w in by["smoke_fire_01"]["warnings"]), "stray element: own shot warned")
        check(any("frames missing" in w["text"] for w in by["JPT_0020_010_BG"]["warnings"])
              and any("no handles" in w["text"] for w in by["JPT_0020_010_BG"]["warnings"]), "missing frame and no handles")
        check(pr.suggested_name(by["smoke_fire_01"]) == "smoke_fire_01_Layer 1", "suggested name <shot>_<track>")
        check(pr.summary(rows).startswith("3 shots, 5 clips, 2 need a look"), "summary: " + pr.summary(rows))
        noroot = [dict(c, root=None) for c in clips[:1]]
        check(any(w["key"] == "root" for w in pr.scan(noroot, xw.merge_settings({}))[0]["warnings"]),
              "project root unknown: warned with fix")
        check(all(len(v) == 3 and v[2] for v in pr.WARNINGS.values()), "every warning has a fix text")

        # Run chain: copy + nuke + render in one go, render takes the version just written
        xw.preset(settings, "nuke")["nkversion"] = "v00"
        xw.preset(settings, "render")["nkversion"] = "v07"
        sel = [c for c in clips if c["shot"] == "JPT_0016_010"]
        s2, tasks = pr.plan_chain(sel, clips, settings, ["copy", "nuke", "render"])
        kinds = [t.extra["pid"] for t in tasks]
        check(kinds == ["copy", "nuke", "render"], "chain tasks copy, nuke, render: " + str(kinds))
        rt = tasks[-1]
        check(rt.problem is None and rt.target.endswith("JPT_0016_010_comp_v00.nk"),
              "render uses the script written in this run (v00): " + str((rt.target, rt.problem)))
        report = xw.execute(None if False else _Session(), tasks, s2, launch=False)
        bat = [d for d in report.done if d.startswith("Background")]
        jobs = json.load(open(os.path.join(os.path.dirname(bat[0].split("(")[-1].rstrip(")")), "nuke_jobs.json")))["jobs"]
        check([j["type"] for j in jobs] == ["shotsetup", "render"], "Nuke jobs: ShotSetup then render: " + str(jobs))
        check(os.path.isfile(tasks[1].target), ".nk written")
        # second run: existing script is skipped but still rendered; with overwrite it is rewritten with backup
        s3, t2 = pr.plan_chain(sel, clips, settings, ["nuke", "render"])
        check(t2[0].problem and "already exists" in t2[0].problem and t2[1].problem is None,
              "existing script kept and rendered")
        s4, t3 = pr.plan_chain(sel, clips, settings, ["nuke"], overwrite=True)
        check(t3[0].problem is None and os.path.isfile(t3[0].target + ".bak_" + "") is False
              and any(f.startswith("JPT_0016_010_comp_v00.nk.bak_") for f in os.listdir(os.path.dirname(t3[0].target))),
              "overwrite: backup made")
        # Denoise in the same run: the Nuke script reads BG_denoise although the timeline has no denoise track yet
        s5, t5 = pr.plan_chain(sel, clips, settings, ["copy", "denoise", "nuke"], overwrite=True)
        nk = next(t for t in t5 if t.extra["pid"] == "nuke")
        tracks = [r["clip"]["track"] for r in nk.extra["reads"]]
        check("BG_denoise" in tracks and tracks.index("BG_denoise") == tracks.index("BG") + 1,
              "denoise read added below BG: " + str(tracks))
        dn = next(r for r in nk.extra["reads"] if r["clip"]["track"] == "BG_denoise")
        check("JPT_0016_010_BG_denoise/" in dn["path"], "denoise read points to the denoise folder: " + str(dn["path"]))
        # without denoise and without a denoise folder: no extra read
        s6, t6 = pr.plan_chain(sel, clips, settings, ["nuke"], overwrite=True)
        check("BG_denoise" not in [r["clip"]["track"] for r in t6[0].extra["reads"]], "no denoise read when nothing denoised")
        # denoise folder exists from an earlier run: read it
        dfolder = os.path.join(root, "SCENES", "JPT_0016_010", "FOOTAGE", "JPT_0016_010_BG_denoise")
        tv.touch_seq(dfolder, "A001C003.", ".exr", 986, 1143, ())
        s7, t7 = pr.plan_chain(sel, clips, settings, ["nuke"], overwrite=True)
        check("BG_denoise" in [r["clip"]["track"] for r in t7[0].extra["reads"]], "denoise read from existing folder")
        # existing denoise: skipped with a warning, overwrite renames the old folder to .bak
        tpl = os.path.join(root, "NK", "denoise_vorlage.nk")
        os.makedirs(os.path.dirname(tpl), exist_ok=True)
        open(tpl, "w").write("#")
        s8, t8 = pr.plan_chain(sel, clips, settings, ["denoise"])
        dt = [t for t in t8 if t.extra["pid"] == "denoise"]
        check(len(dt) == 1 and dt[0].problem and "denoise already exists" in dt[0].problem
              and xw.existing_tasks(t8) == dt, "existing denoise flagged: " + str([t.problem for t in dt]))
        check("1 denoise(s) exist (JPT_0016_010)" in xw.existing_text(t8), xw.existing_text(t8))
        s9, t9 = pr.plan_chain(sel, clips, settings, ["denoise"], overwrite=True)
        baks = [f for f in os.listdir(os.path.dirname(dfolder)) if f.startswith("JPT_0016_010_BG_denoise.bak_")]
        check(t9[0].problem is None and len(baks) == 1 and not os.path.isdir(dfolder),
              "overwrite: old denoise folder kept as .bak: " + str(baks))
        # steps: denoise on by default, import follows the checked steps
        check("denoise" in pr.PREP_DEFAULT and xw.DEFAULT_SETTINGS["prepare_steps"][1] == "denoise", "denoise on by default")
        check(pr.import_ids(["copy", "denoise", "nuke", "render"]) == ["copy", "denoise", "nuke"]
              and pr.import_ids(["nuke"]) == [], "import ids from steps")
        check(xw.merge_settings({"prepare_steps": ["copy"]})["prepare_steps"] == ["copy"], "steps remembered")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n{} Fehler".format(check.failed))
    return check.failed


class _Session(object):
    """Enough of ResolveSession for execute() without review jobs."""
    timeline = type("TL", (), {"GetSetting": lambda self, k: 24})()


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
