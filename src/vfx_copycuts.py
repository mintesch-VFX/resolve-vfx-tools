# -*- coding: utf-8 -*-
"""
VFX Copy Cuts wie in Nuke Studio: Die Schnitte einer Spur (z.B. VFX oder BG) auf ein langes
Referenz-File einer anderen Spur uebertragen. Jedes Stueck bekommt den Namen des Schnitts darueber.
Die Stuecke landen auf einer neuen Spur "<Referenzspur>_cuts" oder auf einer gewaehlten vorhandenen
Spur (z.B. alle Laeufe in dieselbe _cuts-Spur). Das Original bleibt unangetastet. Auf einer vorhandenen
Spur wird nichts geloescht: Stuecke, deren Bereich dort schon belegt ist, werden uebersprungen.
"""
from vfx_versions_core import *  # noqa: F401,F403  BUILD:STRIP
from vfx_exportwin import clean_clip_name  # BUILD:STRIP
from vfx_versions_core import ResolveSession, Report, show_popup, get_resolve  # BUILD:STRIP


def cut_pieces(cuts, refs):
    """cuts/refs: Listen (start, end, left, payload). Ergebnis: Stuecke und Probleme.
    Stueck: (cut_payload, ref_payload, record_start, src_offset, length, voll_abgedeckt)."""
    pieces, problems = [], []
    for cs, ce, _cl, cp in cuts:
        covered = 0
        for rs, re_, rl, rp in refs:
            a, b = max(cs, rs), min(ce, re_)
            if b <= a:
                continue
            pieces.append([cp, rp, a, rl + (a - rs), b - a, True])
            covered += b - a
        if covered == 0:
            problems.append((cp, "no reference clip below"))
        elif covered < ce - cs:
            for p in pieces:
                if p[0] is cp:
                    p[5] = False
            problems.append((cp, "reference covers only {} of {} frames".format(covered, ce - cs)))
    return pieces, problems


def free_pieces(pieces, occupied):
    """Stuecke, deren Bereich auf der Zielspur frei ist, und die belegten.
    occupied: Liste (start, end) der Clips auf der Zielspur."""
    free, blocked = [], []
    for p in pieces:
        a, b = p[2], p[2] + p[4]
        (blocked if any(min(b, oe) > max(a, os_) for os_, oe in occupied) else free).append(p)
    return free, blocked


def default_target(names, ref_track):
    """Vorauswahl Zielspur: vorhandene Spur "<Referenz>_cuts", sonst 0 (= neue Spur)."""
    want = "{}_cuts".format(names[ref_track - 1]).lower()
    for i, n in enumerate(names):
        if (n or "").lower() == want:
            return i + 1
    return 0


def _track_names(tl):
    out = []
    for i in range(1, (tl.GetTrackCount("video") or 0) + 1):
        try:
            out.append(tl.GetTrackName("video", i) or "V{}".format(i))
        except Exception:
            out.append("V{}".format(i))
    return out


def _span(item):
    s = int(item.GetStart())
    return s, s + int(round(item.GetDuration())), int(round(item.GetLeftOffset() or 0))


def copy_cuts(session, cut_track, ref_track, report, target_track=0):
    """target_track 0: neue Spur anlegen, sonst Stuecke auf diese vorhandene Spur legen."""
    tl, pool = session.timeline, session.pool
    cuts = [_span(i) + (i,) for i in (tl.GetItemListInTrack("video", cut_track) or [])]
    refs = [_span(i) + (i,) for i in (tl.GetItemListInTrack("video", ref_track) or [])]
    if not cuts or not refs:
        report.errors.append("track without clips ({} cuts, {} reference clips)".format(len(cuts), len(refs)))
        return
    pieces, problems = cut_pieces(cuts, refs)
    for cp, why in problems:
        report.skipped.append("{}: {}".format(cp.GetName(), why))
    if not pieces:
        return
    names = _track_names(tl)
    if target_track:
        if target_track in (cut_track, ref_track):
            report.errors.append("Target track must differ from the cut track and the reference track")
            return
        target = target_track
        occupied = [_span(i)[:2] for i in (tl.GetItemListInTrack("video", target) or []) if i]
        pieces, blocked = free_pieces(pieces, occupied)
        for p in blocked:
            report.skipped.append("{}: V{} already has a clip there".format(clean_clip_name(p[0].GetName()), target))
        if not pieces:
            return
    else:
        if not tl.AddTrack("video"):
            report.errors.append("Could not create the new track")
            return
        target = tl.GetTrackCount("video")
        tl.SetTrackName("video", target, "{}_cuts".format(names[ref_track - 1]))
    mode = None  # (Basis, Zuschlag am Ende), wird beim ersten Stueck erkannt
    for cp, rp, rec, off, length, _full in pieces:
        mpi = rp.GetMediaPoolItem()
        first = 0
        try:
            first = int(mpi.GetClipProperty("Start") or 0)
        except Exception:
            first = 0
        # Resolve 21.1.2: startFrame als Frame-Nummer, endFrame exklusiv (live geprueft 15.12.2026)
        tries = [mode] if mode is not None else [("frame", 0), ("frame", -1), ("zero", 0), ("zero", -1)]
        item = None
        for kind, extra in tries:
            base = first if kind == "frame" else 0  # pro Clip, jede Referenz hat ihre eigene erste Frame-Nummer
            res = pool.AppendToTimeline([{"mediaPoolItem": mpi, "startFrame": base + off,
                                          "endFrame": base + off + length + extra, "mediaType": 1,
                                          "trackIndex": target, "recordFrame": rec}]) or []
            cand = res[0] if res else None
            if cand is None:
                continue
            ok = int(cand.GetStart()) == rec and int(round(cand.GetLeftOffset() or 0)) == off \
                and int(round(cand.GetDuration())) == length
            if ok:
                item, mode = cand, (kind, extra)
                break
            tl.DeleteClips([cand], False)
        name = clean_clip_name(cp.GetName())
        if item is None:
            report.errors.append("{}: piece not created".format(name))
            continue
        item.SetName(name)
        report.done.append("{} ({} frames)".format(name, length))
    if target_track:
        report.info.append("Pieces on V{} \"{}\", reference V{} stays unchanged\n".format(
            target, names[target - 1], ref_track))
    else:
        report.info.append("New track V{} \"{}_cuts\", reference V{} stays unchanged\n".format(
            target, names[ref_track - 1], ref_track))


def run_copycuts(g):
    title = "VFX Copy Cuts"
    report = Report(title, ("Created", "Skipped"))
    try:
        resolve = get_resolve(g)
        session = ResolveSession(resolve)
        names = _track_names(session.timeline)
        if len(names) < 2:
            raise RuntimeError("The timeline needs at least two video tracks.")
        fu = g.get("fusion") or g.get("fu") or resolve.Fusion()
        ui = fu.UIManager
        disp = g["bmd"].UIDispatcher(ui)
        win = disp.AddWindow({"ID": "VFXCopyCutsWin", "WindowTitle": title, "Geometry": [400, 300, 460, 200]},
                             [ui.VGroup([
                                 ui.HGroup([ui.Label({"Text": "Cuts from track", "Weight": 0, "MinimumSize": [150, 24]}),
                                            ui.ComboBox({"ID": "Cuts"})]),
                                 ui.HGroup([ui.Label({"Text": "onto reference track", "Weight": 0, "MinimumSize": [150, 24]}),
                                            ui.ComboBox({"ID": "Ref"})]),
                                 ui.HGroup([ui.Label({"Text": "put pieces on", "Weight": 0, "MinimumSize": [150, 24]}),
                                            ui.ComboBox({"ID": "Target"})]),
                                 ui.HGroup({"Weight": 0}, [ui.HGap(0, 1),
                                                           ui.Button({"ID": "Go", "Text": "Copy Cuts"}),
                                                           ui.Button({"ID": "Cancel", "Text": "Cancel"})])])])
        it = win.GetItems()
        for i, n in enumerate(names):
            it["Cuts"].AddItem("V{}  {}".format(i + 1, n))
            it["Ref"].AddItem("V{}  {}".format(i + 1, n))
        it["Target"].AddItem("New track")
        for i, n in enumerate(names):
            it["Target"].AddItem("V{}  {}".format(i + 1, n))
        it["Cuts"].CurrentIndex = len(names) - 1
        it["Ref"].CurrentIndex = 0
        it["Target"].CurrentIndex = default_target(names, 1)
        if it["Target"].CurrentIndex == len(names):  # oberste Spur ist schon die _cuts-Spur
            it["Cuts"].CurrentIndex = max(0, len(names) - 2)

        def ref_changed(ev):
            it["Target"].CurrentIndex = default_target(names, int(it["Ref"].CurrentIndex) + 1)
        choice = {}

        def go(ev):
            choice["cut"] = int(it["Cuts"].CurrentIndex) + 1
            choice["ref"] = int(it["Ref"].CurrentIndex) + 1
            choice["target"] = int(it["Target"].CurrentIndex)
            disp.ExitLoop()

        def cancel(ev):
            disp.ExitLoop()

        win.On.Go.Clicked = go
        win.On.Cancel.Clicked = cancel
        win.On.Ref.CurrentIndexChanged = ref_changed
        win.On.VFXCopyCutsWin.Close = cancel
        win.Show()
        disp.RunLoop()
        win.Hide()
        if not choice:
            return report
        if choice["cut"] == choice["ref"]:
            raise RuntimeError("Cut track and reference track must be different.")
        copy_cuts(session, choice["cut"], choice["ref"], report, choice["target"])
    except Exception as exc:
        report.errors.append(str(exc))
    show_popup(g, title, report.text())
    return report
