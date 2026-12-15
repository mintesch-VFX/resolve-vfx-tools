# -*- coding: utf-8 -*-
"""
VFX Copy Cuts wie in Nuke Studio: Die Schnitte einer Spur (z.B. VFX oder BG) auf ein langes
Referenz-File einer anderen Spur uebertragen. Jedes Stueck bekommt den Namen des Schnitts darueber.
Die Stuecke landen auf einer neuen Spur "<Referenzspur>_cuts", das Original bleibt unangetastet.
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
            problems.append((cp, "kein Referenz-Clip darunter"))
        elif covered < ce - cs:
            for p in pieces:
                if p[0] is cp:
                    p[5] = False
            problems.append((cp, "Referenz deckt nur {} von {} Frames ab".format(covered, ce - cs)))
    return pieces, problems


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


def copy_cuts(session, cut_track, ref_track, report):
    tl, pool = session.timeline, session.pool
    cuts = [_span(i) + (i,) for i in (tl.GetItemListInTrack("video", cut_track) or [])]
    refs = [_span(i) + (i,) for i in (tl.GetItemListInTrack("video", ref_track) or [])]
    if not cuts or not refs:
        report.errors.append("Spur ohne Clips ({} Schnitte, {} Referenz-Clips)".format(len(cuts), len(refs)))
        return
    pieces, problems = cut_pieces(cuts, refs)
    for cp, why in problems:
        report.skipped.append("{}: {}".format(cp.GetName(), why))
    if not pieces:
        return
    names = _track_names(tl)
    if not tl.AddTrack("video"):
        report.errors.append("Neue Spur konnte nicht angelegt werden")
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
            report.errors.append("{}: Stueck nicht angelegt".format(name))
            continue
        item.SetName(name)
        report.done.append("{} ({} Frames)".format(name, length))
    report.info.append("Neue Spur V{} \"{}_cuts\", Referenz V{} bleibt unveraendert\n".format(
        target, names[ref_track - 1], ref_track))


def run_copycuts(g):
    title = "VFX Copy Cuts"
    report = Report(title, ("Angelegt", "Uebersprungen"))
    try:
        resolve = get_resolve(g)
        session = ResolveSession(resolve)
        names = _track_names(session.timeline)
        if len(names) < 2:
            raise RuntimeError("Die Timeline braucht mindestens zwei Videospuren.")
        fu = g.get("fusion") or g.get("fu") or resolve.Fusion()
        ui = fu.UIManager
        disp = g["bmd"].UIDispatcher(ui)
        win = disp.AddWindow({"ID": "VFXCopyCutsWin", "WindowTitle": title, "Geometry": [400, 300, 460, 170]},
                             [ui.VGroup([
                                 ui.HGroup([ui.Label({"Text": "Schnitte von Spur", "Weight": 0, "MinimumSize": [150, 24]}),
                                            ui.ComboBox({"ID": "Cuts"})]),
                                 ui.HGroup([ui.Label({"Text": "auf Referenz-Spur", "Weight": 0, "MinimumSize": [150, 24]}),
                                            ui.ComboBox({"ID": "Ref"})]),
                                 ui.HGroup({"Weight": 0}, [ui.HGap(0, 1),
                                                           ui.Button({"ID": "Go", "Text": "Copy Cuts"}),
                                                           ui.Button({"ID": "Cancel", "Text": "Abbrechen"})])])])
        it = win.GetItems()
        for i, n in enumerate(names):
            it["Cuts"].AddItem("V{}  {}".format(i + 1, n))
            it["Ref"].AddItem("V{}  {}".format(i + 1, n))
        it["Cuts"].CurrentIndex = len(names) - 1
        it["Ref"].CurrentIndex = 0
        choice = {}

        def go(ev):
            choice["cut"] = int(it["Cuts"].CurrentIndex) + 1
            choice["ref"] = int(it["Ref"].CurrentIndex) + 1
            disp.ExitLoop()

        def cancel(ev):
            disp.ExitLoop()

        win.On.Go.Clicked = go
        win.On.Cancel.Clicked = cancel
        win.On.VFXCopyCutsWin.Close = cancel
        win.Show()
        disp.RunLoop()
        win.Hide()
        if not choice:
            return report
        if choice["cut"] == choice["ref"]:
            raise RuntimeError("Schnitt-Spur und Referenz-Spur muessen verschieden sein.")
        copy_cuts(session, choice["cut"], choice["ref"], report)
    except Exception as exc:
        report.errors.append(str(exc))
    show_popup(g, title, report.text())
    return report
