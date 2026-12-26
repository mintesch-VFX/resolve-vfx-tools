# -*- coding: utf-8 -*-
"""
VFX Import (wie "Build Track from Export Structure" in Nuke Studio): Nach einem Export die
Ergebnisse aus den Shot-Ordnern framegenau ueber die Originale in die Timeline legen.

* Im Dialog waehlst Du die Presets (EXR Copy, Denoise, EXR Delivery), auch mehrere in einem Schritt.
* EXR Copy ersetzt die Clips direkt auf ihrer Spur (gleiches Material), die anderen bekommen eine eigene Spur.
* Welche Clips: markierte, sonst alle Clips auf den Spuren des jeweiligen Presets (z.B. BG).
* Wohin (Denoise, Delivery): Spur "<Spur>_denoise" bzw. "<Spur>_delivery". Gibt es die noch nicht, wird sie
  direkt ueber der Originalspur angelegt (falls Resolve das kann, sonst ganz oben).
* Pfad: genau der Zielpfad aus dem Preset im Fenster VFX Export (gespeicherte Einstellungen).
* Original bleibt unveraendert, kein Relink. Das Nuke-Skript-Preset nimmt die Spuren als Reads.
"""
import os

from vfx_versions_core import ResolveSession, Report, Media, show_popup, get_resolve, scan_dir  # BUILD:STRIP
from vfx_exportwin import load_project_settings, preset, collect_clips, track_matches, _target, plan_nuke, plan_render, is_movie, movie_range, movie_piece_target  # BUILD:STRIP

# Preset -> Spur-Endung. Nur Presets, die Bildsequenzen in Shot-Ordner schreiben.
BUILD_PRESETS = [("copy", "", "00 EXR Copy"), ("denoise", "_denoise", "01 Denoise"),
                 ("nuke", "", "03 Nuke Script Render"), ("delivery", "_delivery", "05 EXR Delivery")]
RENDER_TRACK = "VFX"   # Spur fuer die Nuke-Renders (z.B. v00 zum Pruefen)
BUILD_SUFFIXES = tuple(s for _p, s, _l in BUILD_PRESETS if s) + ("_copy",)
BUILD_DEFAULT = ("copy", "denoise")
# Diese Presets ersetzen die Clips auf der Originalspur (gleiches Material, nur an anderem Ort),
# statt eine eigene Spur anzulegen. Zerschnittene Clips bleiben zerschnitten.
REPLACE_PRESETS = ("copy",)


def export_media(target, media):
    """Sequenz im Export-Ordner, die zur Original-Sequenz passt."""
    folder = os.path.dirname(target)
    if not os.path.isdir(folder):
        return None, "folder missing: " + folder
    seqs = [m for m in scan_dir(folder) if m.is_sequence]
    if not seqs:
        return None, "no image sequence in " + folder
    want = (media.prefix, media.ext.lower()) if media is not None and media.is_sequence else None
    for m in seqs:
        if want and (m.prefix, m.ext.lower()) == want:
            return m, None
    return seqs[0], None


def export_span(clip, dn):
    """(Offset in der exportierten Sequenz, Laenge) fuer den Schnitt des Original-Clips, oder Problem."""
    media = clip["media"]
    first_src = media.first + int(clip["left"])
    last_src = first_src + int(clip["duration"]) - 1
    if first_src < dn.first or last_src > dn.last:
        return None, "export has {}-{}, cut needs {}-{}".format(dn.first, dn.last, first_src, last_src)
    missing = [f for f in (dn.missing or []) if first_src <= f <= last_src]
    if missing:
        return None, "{} frames missing in the export (e.g. {})".format(len(missing), missing[0])
    return (first_src - dn.first, int(clip["duration"])), None


def _counts(tl):
    return [len(tl.GetItemListInTrack("video", i) or []) for i in range(1, (tl.GetTrackCount("video") or 0) + 1)]


def _overlaps_on(tl, track, start, end):
    for it in tl.GetItemListInTrack("video", track) or []:
        s = int(it.GetStart())
        e = s + int(round(it.GetDuration()))
        if s < end and start < e:
            return True
    return False


def ensure_track(tl, src_index, name, report):
    """Spur 'name' finden oder direkt ueber src_index anlegen. Liefert den Index."""
    count = tl.GetTrackCount("video") or 0
    for i in range(1, count + 1):
        try:
            if (tl.GetTrackName("video", i) or "") == name:
                return i
        except Exception:
            pass
    before = _counts(tl)
    target = None
    if src_index < count:
        try:
            # Resolve 19.1+: Spur an Position einfuegen. Ob es geklappt hat, zeigen die Clip-Zahlen.
            if tl.AddTrack("video", {"index": src_index + 1}):
                after = _counts(tl)
                if after == before[:src_index] + [0] + before[src_index:]:
                    target = src_index + 1
                elif after == before + [0]:
                    target = len(after)
        except Exception:
            target = None
    if target is None and (tl.GetTrackCount("video") or 0) == count:
        if not tl.AddTrack("video"):
            raise RuntimeError("Could not create the new track")
        target = tl.GetTrackCount("video")
    if target is None:
        target = tl.GetTrackCount("video")
    tl.SetTrackName("video", target, name)
    if target != src_index + 1:
        report.info.append("Track {} is at the top (V{}), Resolve could not insert it directly above V{}.".format(
            name, target, src_index))
    return target


def place(session, pool, mpi, track, rec, off, length, first, mode):
    """Clip anlegen und pruefen. Resolve 21.1.2 will bei Sequenzen startFrame als Frame-Nummer und
    endFrame exklusiv (live geprueft 15.12.2026). Andere Varianten nur als Rueckfall.
    mode = (Art der Basis, Zuschlag am Ende), wird nach dem ersten Treffer wiederverwendet."""
    tl = session.timeline
    variants = [("frame", 0), ("frame", -1), ("zero", 0), ("zero", -1)]
    tries = [mode] if mode is not None else variants
    for kind, extra in tries:
        # Basis pro Clip neu: jede Sequenz hat ihre eigene erste Frame-Nummer
        base = first if kind == "frame" else 0
        res = pool.AppendToTimeline([{"mediaPoolItem": mpi, "startFrame": base + off,
                                      "endFrame": base + off + length + extra, "mediaType": 1,
                                      "trackIndex": track, "recordFrame": rec}]) or []
        cand = res[0] if res else None
        if cand is None:
            continue
        if (int(cand.GetStart()) == rec and int(round(cand.GetLeftOffset() or 0)) == off
                and int(round(cand.GetDuration())) == length):
            return cand, (kind, extra)
        tl.DeleteClips([cand], False)
    return None, mode


def build_render(session, settings, report):
    """Renders der Nuke-Skripte (Write aus dem Preset 02) pro Shot auf die Spur VFX legen."""
    # Version (or Latest) and tracks as in 03 Nuke Script Render, Write template from 02
    rp = preset(settings, "render")
    clips, all_clips, scope = collect_clips(session, settings)
    tasks = plan_render(clips, dict(settings, _all_clips=all_clips), rp, os.path.exists)
    report.info.append("03 Nuke Script Render {}: {}, track {}".format(
        "latest" if rp.get("latest") else rp.get("nkversion") or "v01", scope, RENDER_TRACK))
    if not tasks:
        report.info.append("  no shots found")
        return
    start = int(settings.get("start_frame", 1001))
    tl = session.timeline
    track = None
    mode = None
    for t in sorted(tasks, key=lambda t: t.clip["start"]):
        m = t.clip
        label = "{}_{}".format(m["shot"], t.extra.get("version") or "")
        write = t.extra.get("write") or ""
        if not write or t.problem and "Nuke script missing" not in t.problem:
            report.errors.append("{}: {}".format(label, t.problem or "no Write path"))
            continue
        dn, problem = export_media(write.replace("####", "0000"), None)
        if problem:
            report.skipped.append("{}: not rendered yet ({})".format(label, problem))
            continue
        length = int(m["duration"])
        if dn.first > start or dn.last < start + length - 1:
            report.skipped.append("{}: render has {}-{}, shot needs {}-{}".format(
                label, dn.first, dn.last, start, start + length - 1))
            continue
        missing = [f for f in (dn.missing or []) if start <= f < start + length]
        if missing:
            report.skipped.append("{}: {} frames missing (render still running?)".format(label, len(missing)))
            continue
        if track is None:
            count = tl.GetTrackCount("video") or 0
            track = ensure_track(tl, count, RENDER_TRACK, report)
        if _overlaps_on(tl, track, m["start"], m["end"]):
            report.skipped.append("{}: there is already a clip on {}".format(label, RENDER_TRACK))
            continue
        mpi = session.find_or_import(dn)
        item, mode = place(session, session.pool, mpi, track, m["start"], start - dn.first, length, dn.first, mode)
        if item is None:
            report.errors.append("{}: could not be placed in the timeline".format(label))
            continue
        try:
            item.SetName(label)
        except Exception:
            pass
        report.done.append("{} -> {} ({} Frames)".format(label, RENDER_TRACK, length))


def build_track(session, settings, pid, report):
    """Ergebnisse eines Presets einsetzen."""
    if pid == "nuke":
        return build_render(session, settings, report)
    suffix, label_p = next((sfx, lab) for p_, sfx, lab in BUILD_PRESETS if p_ == pid)
    p = preset(settings, pid)
    clips, _all, scope = collect_clips(session, settings)
    report.info.append("{}: {}, tracks {}".format(label_p, scope, p.get("tracks") or "all"))
    todo = [c for c in clips if track_matches(c["track"], p.get("tracks"))
            and not (c["track"] or "").lower().endswith(BUILD_SUFFIXES)]
    if not todo:
        report.info.append("  no matching clips, check the tracks in the preset (VFX Export)")
        return
    tl = session.timeline
    mode = None
    movie_mode = None
    tracks = {}
    for c in sorted(todo, key=lambda c: (c["track_index"], c["start"])):
        label = "{} ({})".format(c["clip"], c["track"])
        if pid == "copy" and is_movie(c["media"]):
            movie_mode = replace_movie(session, p, c, movie_mode, label, report)
            continue
        if c["media"] is None or not c["media"].is_sequence:
            report.skipped.append("{}: not an image sequence".format(label))
            continue
        target, problem = _target(p["path"], c)
        if problem:
            report.errors.append("{}: {}".format(label, problem))
            continue
        dn, problem = export_media(target, c["media"])
        if problem:
            report.skipped.append("{} {}: {}".format(label_p, label, problem))
            continue
        span, problem = export_span(c, dn)
        if problem:
            report.skipped.append("{} {}: {}".format(label_p, label, problem))
            continue
        if pid in REPLACE_PRESETS:
            if os.path.normcase(os.path.normpath(c["media"].dir)) == os.path.normcase(os.path.normpath(dn.dir)):
                report.skipped.append("{}: already the copy".format(label))
                continue
            mode = replace_with(session, c, dn, mode, label, report)
            continue
        name = (c["track"] or "V{}".format(c["track_index"])) + suffix
        if name not in tracks:
            before = tl.GetTrackCount("video") or 0
            idx = ensure_track(tl, c["track_index"], name, report)
            if (tl.GetTrackCount("video") or 0) > before and idx < (tl.GetTrackCount("video") or 0):
                # Spur eingefuegt: alles darueber rutscht eine Spur hoch
                for o in todo:
                    if o["track_index"] >= idx:
                        o["track_index"] += 1
                for k in tracks:
                    if tracks[k] >= idx:
                        tracks[k] += 1
            tracks[name] = idx
        track = tracks[name]
        if _overlaps_on(tl, track, c["start"], c["end"]):
            report.skipped.append("{}: there is already a clip on {}".format(label, name))
            continue
        mpi = session.find_or_import(dn)
        item, mode = place(session, session.pool, mpi, track, c["start"], span[0], span[1], dn.first, mode)
        if item is None:
            report.errors.append("{}: could not be placed in the timeline".format(label))
            continue
        try:
            item.SetName(c["clip"] + suffix)
        except Exception:
            pass
        report.done.append("{} -> {} ({} Frames)".format(label, name, span[1]))


def _piece(item):
    start = int(item.GetStart())
    return start, int(round(item.GetDuration())), int(round(item.GetLeftOffset() or 0))


def replace_movie(session, p, c, mode, label, report):
    """Long ref movie: replace each piece with the ProRes piece rendered by EXR Copy."""
    target, problem = _target(p["path"], c)
    if problem:
        report.errors.append("{}: {}".format(label, problem))
        return mode
    piece = movie_piece_target(target, c)
    if os.path.normcase(os.path.normpath(piece)) == os.path.normcase(os.path.normpath(c["media"].pattern())):
        report.skipped.append("{}: already the copy".format(label))
        return mode
    if not os.path.isfile(piece):
        report.skipped.append("00 EXR Copy {}: piece missing: {}".format(label, piece))
        return mode
    folder = os.path.dirname(piece)
    pm = next((m for m in scan_dir(folder) if not m.is_sequence
               and os.path.normcase(os.path.normpath(m.pattern())) == os.path.normcase(os.path.normpath(piece))), None)
    if pm is None:
        report.skipped.append("00 EXR Copy {}: piece not readable: {}".format(label, piece))
        return mode
    a, b = movie_range(c, p.get("range", "cut"))
    # movie frames count from 0 in Resolve: piece frame 0 = source frame a-1
    return replace_with(session, c, pm, mode, label, report, src_first=0, dn_first=a - 1, dn_last=b - 1,
                        place_first=0)


def replace_with(session, c, dn, mode, label, report, src_first=None, dn_first=None, dn_last=None,
                 place_first=None):
    """Jedes Stueck des Clips auf seiner Spur durch dasselbe Stueck der Kopie ersetzen."""
    tl = session.timeline
    items = [i for i in (c.get("items") or [c["item"]]) if i is not None]
    try:
        track = int(items[0].GetTrackTypeAndIndex()[1])
    except Exception:
        track = c["track_index"]
    if session._is_locked(items[0]):
        report.skipped.append("{}: track locked".format(label))
        return mode
    mpi_new = session.find_or_import(dn)
    src_first = c["media"].first if src_first is None else src_first
    dn_first = dn.first if dn_first is None else dn_first
    dn_last = dn.last if dn_last is None else dn_last
    place_first = dn.first if place_first is None else place_first
    for it in items:
        rec, length, left = _piece(it)
        name = it.GetName()
        off = src_first + left - dn_first
        if off < 0 or off + length - 1 > dn_last - dn_first:
            report.skipped.append("{}: copy does not cover the piece at {}".format(label, rec))
            continue
        mpi_old = session.current_mpi(it)
        tl.DeleteClips([it], False)
        new, mode = place(session, session.pool, mpi_new, track, rec, off, length, place_first, mode)
        if new is None:
            # Zurueck zum Original, damit nichts verloren geht
            back, _m = place(session, session.pool, mpi_old, track, rec, left, length, src_first, None)
            if back is not None:
                try:
                    back.SetName(name)
                except Exception:
                    pass
            report.errors.append("{}: replace failed{}".format(
                label, ", original restored" if back is not None else ", WARNING original missing at " + str(rec)))
            continue
        try:
            new.SetName(name)
        except Exception:
            pass
        report.done.append("{} replaced with copy ({} frames)".format(label, length))
    return mode


def ask_presets(g, resolve):
    """Kleiner Dialog: welche Presets einsetzen. Liefert Liste der IDs oder None."""
    fu = g.get("fusion") or g.get("fu") or resolve.Fusion()
    ui = fu.UIManager
    disp = g["bmd"].UIDispatcher(ui)
    rows = [ui.Label({"Text": "Put the results of these exports into the timeline:", "Weight": 0})]
    for pid, sfx, lab in BUILD_PRESETS:
        hint = ("replaces the clips on their track" if pid in REPLACE_PRESETS else
                "renders per shot on track " + RENDER_TRACK if pid == "nuke" else "track <track>{}".format(sfx))
        rows.append(ui.CheckBox({"ID": "bt_" + pid, "Text": "{}   ({})".format(lab, hint),
                                 "Checked": pid in BUILD_DEFAULT, "Weight": 0}))
    rows.append(ui.HGroup({"Weight": 0}, [ui.HGap(0, 1), ui.Button({"ID": "Go", "Text": "Import"}),
                                          ui.Button({"ID": "Cancel", "Text": "Cancel"})]))
    win = disp.AddWindow({"ID": "VFXBuildTrackWin", "WindowTitle": "VFX Import",
                          "Geometry": [400, 300, 460, 220]}, [ui.VGroup(rows)])
    it = win.GetItems()
    choice = {}

    def go(ev):
        if choice.get("done"):
            return
        choice["ids"] = [pid for pid, _s, _l in BUILD_PRESETS if it["bt_" + pid].Checked]
        choice["done"] = True
        disp.ExitLoop()

    def cancel(ev):
        # Hide() can send a late Close event: end the loop only once, otherwise the extra
        # ExitLoop ends the next window's loop (report window stuck, 26.12.2026)
        if choice.get("done"):
            return
        choice["done"] = True
        disp.ExitLoop()

    win.On.Go.Clicked = go
    win.On.Cancel.Clicked = cancel
    win.On.VFXBuildTrackWin.Close = cancel
    win.Show()
    disp.RunLoop()
    choice["done"] = True
    win.Hide()
    return choice.get("ids")


def run_build_track(g, ids=None):
    title = "VFX Import"
    report = Report(title, ("Imported", "Skipped"))
    try:
        resolve = get_resolve(g)
        if ids is None:
            ids = ask_presets(g, resolve)
            if not ids:
                return report
        session = ResolveSession(resolve)
        settings = load_project_settings(session.project)[0]
        for pid in ids:
            build_track(session, settings, pid, report)
        report.info.append("")
    except Exception as exc:
        import traceback
        report.errors.append("{}\n{}".format(exc, traceback.format_exc()))
    show_popup(g, title, report.text())
    return report
