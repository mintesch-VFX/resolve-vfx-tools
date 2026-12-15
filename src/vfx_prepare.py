# -*- coding: utf-8 -*-
"""
VFX Prepare Shots: one window on top of the existing tools.

1. Scan: reads the timeline and lists every clip with its shot, track, role, format, cut, available
   handles and warnings (name does not fit a shot, file missing, frames missing, no handles ...).
   Wrong names are fixed right here (Rename), then Rescan.
2. Run: Copy, Denoise, Nuke Script, Nuke Render in one chain in the background, each step can be
   switched off. Paths, tracks and versions come from the VFX Export settings of the project.
3. Import: puts the results into the timeline (same as VFX Import).

Nothing here replaces the single tools: Export, Import, Version Up ... stay as they are.
Rule from 15.12.2026: no second window while this one is open, actions run after ExitLoop.
"""
import os

from vfx_versions_core import ResolveSession, Report, show_popup, get_resolve  # BUILD:STRIP
from vfx_exportwin import (load_project_settings, preset, collect_clips, track_matches, split_tracks,  # BUILD:STRIP
                           plan, plan_render, execute, is_movie, existing_nuke_tasks, allow_overwrite,  # BUILD:STRIP
                           save_settings, project_settings_path, AUTO_HANDLES_MAX)  # BUILD:STRIP
from vfx_buildtrack import run_build_track  # BUILD:STRIP

PREP_STEPS = [("copy", "00 Copy plates"), ("denoise", "01 Denoise"), ("nuke", "02 Nuke scripts"),
              ("render", "03 Render Nuke scripts")]
PREP_DEFAULT = ("copy", "nuke", "render")
COLUMNS = [("#", 34), ("Shot", 130), ("Track", 80), ("Role", 60), ("Clip", 190), ("Format", 55),
           ("Cut", 80), ("Handles", 70), ("Warnings", 520)]


# --------------------------------------------------------------------------------------
# Scan (no Resolve needed, testable)
# --------------------------------------------------------------------------------------

def clip_role(c, settings):
    track = (c.get("track") or "")
    if track.lower().endswith("_denoise"):
        return "denoise"
    if track_matches(track, preset(settings, "copy").get("tracks")):
        return "plate"
    if c.get("version"):
        return "vfx"
    return "layer"


def available_handles(c):
    """(head, tail) frames the source has before and after the cut, None if unknown."""
    m = c.get("media")
    if m is None:
        return None
    left = int(c["left"])
    dur = int(c["duration"])
    if m.is_sequence:
        return left, max(m.last - (m.first + left + dur - 1), 0)
    n = int(c.get("frames") or 0)
    return left, (max(n - (left + dur), 0) if n else None)


def clip_format(c):
    m = c.get("media")
    if m is None:
        return "?"
    return (m.ext or "").lstrip(".").upper() or "?"


def scan(clips, settings):
    """Rows for the table: one per clip, sorted by shot and track (top first), with warnings."""
    copy_tracks = split_tracks(preset(settings, "copy").get("tracks"))
    by_shot = {}
    for c in clips:
        by_shot.setdefault(c.get("shot") or "?", []).append(c)
    rows = []
    for shot in sorted(by_shot):
        group = by_shot[shot]
        roles = [clip_role(c, settings) for c in group]
        for c in sorted(group, key=lambda c: (-int(c.get("track_index") or 0), c["start"])):
            role = clip_role(c, settings)
            warn = []
            m = c.get("media")
            if m is None:
                warn.append("file not found")
            else:
                if m.is_sequence:
                    a = m.first + int(c["left"])
                    b = a + int(c["duration"]) - 1
                    gaps = [f for f in m.missing if a <= f <= b]
                    if a < m.first or b > m.last:
                        warn.append("cut is longer than the file")
                    if gaps:
                        warn.append("{} frames missing in the cut (e.g. {})".format(len(gaps), gaps[0]))
                elif is_movie(m) and role in ("plate", "layer"):
                    warn.append("movie: copy renders the piece as ProRes Proxy")
                h = available_handles(c)
                if h is not None and role == "plate" and (h[0] == 0 or (h[1] is not None and h[1] == 0)):
                    warn.append("no handles {}".format("at the head" if h[0] == 0 else "at the tail"))
            if len(group) == 1 and role != "plate":
                warn.append("own shot: name does not match another clip, rename it if it belongs to a shot")
            if role == "layer" and copy_tracks and not track_matches(c.get("track"), ",".join(copy_tracks)):
                warn.append("track not in Copy tracks: not copied")
            if role == "vfx" and "plate" not in roles:
                warn.append("no plate for this shot on the Copy tracks ({})".format(", ".join(copy_tracks) or "all"))
            if c.get("pieces", 1) > 1:
                warn.append("{} pieces, handled as one shot".format(c["pieces"]))
            rows.append({"clip": c, "shot": shot, "role": role, "format": clip_format(c),
                         "cut": "{}-{}".format(int(c["left"]), int(c["left"]) + int(c["duration"]) - 1),
                         "handles": _handles_text(available_handles(c)), "warnings": warn})
    return rows


def _handles_text(h):
    if h is None:
        return "?"
    head, tail = h
    cap = lambda v: "?" if v is None else (str(min(v, AUTO_HANDLES_MAX)) + ("+" if v > AUTO_HANDLES_MAX else ""))
    return "{} / {}".format(cap(head), cap(tail))


def summary(rows):
    shots = sorted(set(r["shot"] for r in rows))
    warn = sum(1 for r in rows if r["warnings"])
    return "{} shots, {} clips, {} with warnings".format(len(shots), len(rows), warn)


def suggested_name(row):
    c = row["clip"]
    return "{}_{}".format(row["shot"], c.get("track") or "track")


# --------------------------------------------------------------------------------------
# Run: one chain from the existing presets
# --------------------------------------------------------------------------------------

def chain_settings(settings, steps):
    """Settings with the chosen presets on. Render takes the version the Nuke scripts are written with."""
    s = dict(settings)
    s["presets"] = [dict(p) for p in settings["presets"]]
    for p in s["presets"]:
        p["on"] = p["id"] in steps
    if "render" in steps:
        rp = preset(s, "render")
        rp["nkversion"] = preset(s, "nuke").get("nkversion") or "v01"
        rp["path"] = preset(s, "nuke").get("path", rp.get("path"))
        rp["latest"] = False
        rp["tracks"] = preset(s, "nuke").get("tracks", "")
    return s


def plan_chain(clips, all_clips, settings, steps, overwrite=False, exists=os.path.exists):
    s = chain_settings(settings, steps)
    s2 = dict(s, _all_clips=all_clips)
    no_render = [p for p in steps if p != "render"]
    tasks = plan(clips, dict(chain_settings(settings, no_render), _all_clips=all_clips), exists)
    if overwrite:
        allow_overwrite(tasks)
    if "render" in steps:
        # Scripts written in this run count as existing for the render step
        written = set(t.target for t in tasks if t.extra.get("pid") == "nuke" and not t.problem)
        tasks += plan_render(clips, s2, preset(s, "render"), lambda p: exists(p) or p in written)
    return s2, tasks


# --------------------------------------------------------------------------------------
# Window
# --------------------------------------------------------------------------------------

def show_prepare(g):
    resolve = get_resolve(g)
    session = ResolveSession(resolve)
    settings, source = load_project_settings(session.project)
    fu = g.get("fusion") or g.get("fu") or resolve.Fusion()
    ui = fu.UIManager
    disp = g["bmd"].UIDispatcher(ui)

    steps_ui = [ui.CheckBox({"ID": "step_" + pid, "Text": label, "Checked": pid in PREP_DEFAULT, "Weight": 0})
                for pid, label in PREP_STEPS]
    win_ = disp.AddWindow({"ID": "VFXPrepareWin", "WindowTitle": "VFX Prepare Shots",
                           "Geometry": [140, 100, 1420, 760]}, [ui.VGroup([
        ui.HGroup({"Weight": 0}, [
            ui.Label({"ID": "Scope", "Text": "", "Weight": 1}),
            ui.Label({"Text": "Settings: " + ("this project" if source == "projekt" else "default")
                      + " (paths, tracks and versions from VFX Export)", "Weight": 0}),
            ui.Button({"ID": "BtnRescan", "Text": "Rescan", "Weight": 0})]),
        ui.Tree({"ID": "Table", "Weight": 1, "AlternatingRowColors": True, "RootIsDecorated": False}),
        ui.HGroup({"Weight": 0}, [
            ui.Label({"Text": "Selected clip", "Weight": 0}),
            ui.Label({"ID": "SelClip", "Text": "-", "Weight": 0, "MinimumSize": [220, 24]}),
            ui.Label({"Text": "new name", "Weight": 0}),
            ui.LineEdit({"ID": "NewName", "Text": "", "Weight": 1,
                         "PlaceholderText": "<shot>_<track>, e.g. JPT_0001_010_L1"}),
            ui.Button({"ID": "BtnRename", "Text": "Rename in timeline", "Weight": 0,
                       "ToolTip": "Renames the clip in the timeline (all its pieces). The file stays unchanged."})]),
        ui.HGroup({"Weight": 0}, steps_ui + [
            ui.CheckBox({"ID": "overwrite", "Text": "overwrite existing Nuke scripts (backup .bak)",
                         "Checked": False, "Weight": 0}),
            ui.HGap(0, 1)]),
        ui.HGroup({"Weight": 0}, [
            ui.Label({"ID": "Status", "Text": "", "Weight": 1}),
            ui.Button({"ID": "BtnRun", "Text": "Run", "Weight": 0,
                       "ToolTip": "Runs the checked steps for the shots in the table in the background"}),
            ui.Button({"ID": "BtnImport", "Text": "Import results", "Weight": 0,
                       "ToolTip": "VFX Import: copies, denoise and Nuke renders into the timeline"}),
            ui.Button({"ID": "BtnClose", "Text": "Close", "Weight": 0})]),
    ])])
    items = win_.GetItems()
    tree = items["Table"]
    tree.SetHeaderLabels([c for c, _w in COLUMNS])
    tree.ColumnCount = len(COLUMNS)
    for i, (_c, wdt) in enumerate(COLUMNS):
        tree.ColumnWidth[i] = wdt
    state = {"rows": [], "clips": [], "all": [], "scope": "", "sel": None, "action": None}

    def rescan():
        clips, all_clips, scope = collect_clips(session, settings)
        state.update(clips=clips, all=all_clips, scope=scope, rows=scan(clips, settings), sel=None)
        tree.Clear()
        for i, r in enumerate(state["rows"]):
            it = tree.NewItem()
            vals = [str(i + 1), r["shot"], r["clip"].get("track") or "", r["role"], r["clip"].get("clip") or "",
                    r["format"], r["cut"], r["handles"], "; ".join(r["warnings"])]
            for k, v in enumerate(vals):
                it.Text[k] = v
            tree.AddTopLevelItem(it)
        items["Scope"].Text = "Scope: {}.  {}".format(scope, summary(state["rows"]))
        items["SelClip"].Text = "-"
        items["NewName"].Text = ""

    def on_click(ev):
        try:
            idx = int(ev["item"].Text[0]) - 1
        except Exception:
            return
        if 0 <= idx < len(state["rows"]):
            r = state["rows"][idx]
            state["sel"] = idx
            items["SelClip"].Text = r["clip"].get("clip") or ""
            items["NewName"].Text = suggested_name(r)

    def act(name):
        def handler(ev=None):
            state["action"] = name
            disp.ExitLoop()
        return handler

    win_.On.Table.ItemClicked = on_click
    win_.On.BtnRescan.Clicked = act("rescan")
    win_.On.BtnRename.Clicked = act("rename")
    win_.On.BtnRun.Clicked = act("run")
    win_.On.BtnImport.Clicked = act("import")
    win_.On.BtnClose.Clicked = act("close")
    win_.On.VFXPrepareWin.Close = act("close")

    rescan()
    win_.Show()
    while True:
        state["action"] = None
        disp.RunLoop()
        action = state["action"] or "close"
        if action == "rescan":
            rescan()
            continue
        if action == "rename":
            idx = state["sel"]
            new = items["NewName"].Text.strip()
            if idx is None or not new:
                items["Status"].Text = "Select a clip in the table and enter a new name first."
                continue
            c = state["rows"][idx]["clip"]
            done = 0
            for it in [i for i in (c.get("items") or [c.get("item")]) if i is not None]:
                try:
                    done += 1 if it.SetName(new) else 0
                except Exception:
                    pass
            rescan()
            items["Status"].Text = "Renamed {} -> {} ({} piece(s))".format(c.get("clip"), new, done) if done else \
                "Rename failed for {}".format(c.get("clip"))
            continue
        if action == "run":
            steps = [pid for pid, _l in PREP_STEPS if items["step_" + pid].Checked]
            if not steps:
                items["Status"].Text = "Check at least one step."
                continue
            overwrite = bool(items["overwrite"].Checked)
            win_.Hide()
            s2, tasks = plan_chain(state["clips"], state["all"], settings, steps, overwrite)
            report = execute(session, tasks, s2)
            report.info.append("Prepare Shots: {}\nSteps: {}\n".format(
                state["scope"], ", ".join(l for p, l in PREP_STEPS if p in steps)))
            show_popup(g, "VFX Prepare Shots", report.text())
            return report
        if action == "import":
            win_.Hide()
            return run_build_track(g)
        win_.Hide()
        return None


def run_prepare(g):
    try:
        return show_prepare(g)
    except Exception as exc:
        import traceback
        show_popup(g, "VFX Prepare Shots", "Error: {}\n\n{}".format(exc, traceback.format_exc()))
