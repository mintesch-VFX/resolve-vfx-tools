# -*- coding: utf-8 -*-
"""
VFX Denoise einsetzen: Nach dem Export "01 Denoise" die entrauschten Sequenzen aus den Shot-Ordnern
framegenau ueber die Originale in die Timeline legen.

* Welche Clips: markierte, sonst alle Clips auf den Spuren des Denoise-Presets (z.B. BG).
* Wohin: Spur "<Spur>_denoise" (z.B. BG_denoise). Gibt es die noch nicht, wird sie direkt ueber
  der Originalspur angelegt (falls Resolve das kann, sonst ganz oben).
* Pfad: genau der Zielpfad aus dem Denoise-Preset im Fenster VFX Export (gespeicherte Einstellungen).
* Original bleibt unveraendert, kein Relink. Das Nuke-Skript-Preset nimmt beide Spuren als Reads
  (BG und BG_denoise), der BG_denoise-Read zeigt auf den Denoise-Ordner.
"""
import os

from vfx_versions_core import ResolveSession, Report, Media, show_popup, get_resolve, scan_dir  # BUILD:STRIP
from vfx_exportwin import load_settings, preset, collect_clips, track_matches, _target  # BUILD:STRIP

DENOISE_SUFFIX = "_denoise"


def denoise_media(target, media):
    """Sequenz im Denoise-Ordner, die zur Original-Sequenz passt."""
    folder = os.path.dirname(target)
    if not os.path.isdir(folder):
        return None, "Ordner fehlt: " + folder
    seqs = [m for m in scan_dir(folder) if m.is_sequence]
    if not seqs:
        return None, "keine Sequenz in " + folder
    want = (media.prefix, media.ext.lower()) if media is not None and media.is_sequence else None
    for m in seqs:
        if want and (m.prefix, m.ext.lower()) == want:
            return m, None
    return seqs[0], None


def denoise_span(clip, dn):
    """(Offset in der Denoise-Sequenz, Laenge) fuer den Schnitt des Original-Clips, oder Problem."""
    media = clip["media"]
    first_src = media.first + int(clip["left"])
    last_src = first_src + int(clip["duration"]) - 1
    if first_src < dn.first or last_src > dn.last:
        return None, "Denoise hat {}-{}, Schnitt braucht {}-{}".format(dn.first, dn.last, first_src, last_src)
    missing = [f for f in (dn.missing or []) if first_src <= f <= last_src]
    if missing:
        return None, "{} Frames fehlen im Denoise (z.B. {})".format(len(missing), missing[0])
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
            raise RuntimeError("Neue Spur konnte nicht angelegt werden")
        target = tl.GetTrackCount("video")
    if target is None:
        target = tl.GetTrackCount("video")
    tl.SetTrackName("video", target, name)
    if target != src_index + 1:
        report.info.append("Spur {} liegt ganz oben (V{}), Resolve konnte sie nicht direkt ueber V{} einfuegen.".format(
            name, target, src_index))
    return target


def place(session, pool, mpi, track, rec, off, length, first, mode):
    """Clip anlegen und pruefen. Resolve 21.1.2 will bei Sequenzen startFrame als Frame-Nummer und
    endFrame exklusiv (live geprueft 15.12.2026). Andere Varianten nur als Rueckfall.
    mode = (Basis, Zuschlag am Ende), wird nach dem ersten Treffer wiederverwendet."""
    tl = session.timeline
    tries = [mode] if mode is not None else [(first, 0), (first, -1), (0, 0), (0, -1)]
    for base, extra in tries:
        res = pool.AppendToTimeline([{"mediaPoolItem": mpi, "startFrame": base + off,
                                      "endFrame": base + off + length + extra, "mediaType": 1,
                                      "trackIndex": track, "recordFrame": rec}]) or []
        cand = res[0] if res else None
        if cand is None:
            continue
        if (int(cand.GetStart()) == rec and int(round(cand.GetLeftOffset() or 0)) == off
                and int(round(cand.GetDuration())) == length):
            return cand, (base, extra)
        tl.DeleteClips([cand], False)
    return None, mode


def place_denoise(session, settings, report):
    p = preset(settings, "denoise")
    clips, _all, scope = collect_clips(session, settings)
    report.info.append("Auswahl: {}, Spuren laut Denoise-Preset: {}\n".format(scope, p.get("tracks") or "alle"))
    todo = [c for c in clips if track_matches(c["track"], p.get("tracks"))
            and not (c["track"] or "").lower().endswith(DENOISE_SUFFIX)]
    if not todo:
        report.info.append("Keine passenden Clips. Spuren im Denoise-Preset pruefen (VFX Export).")
        return
    tl = session.timeline
    mode = None
    tracks = {}
    for c in sorted(todo, key=lambda c: (c["track_index"], c["start"])):
        label = "{} ({})".format(c["clip"], c["track"])
        if c["media"] is None or not c["media"].is_sequence:
            report.skipped.append("{}: keine Bildsequenz".format(label))
            continue
        target, problem = _target(p["path"], c)
        if problem:
            report.errors.append("{}: {}".format(label, problem))
            continue
        dn, problem = denoise_media(target, c["media"])
        if problem:
            report.skipped.append("{}: {}".format(label, problem))
            continue
        span, problem = denoise_span(c, dn)
        if problem:
            report.skipped.append("{}: {}".format(label, problem))
            continue
        name = (c["track"] or "V{}".format(c["track_index"])) + DENOISE_SUFFIX
        if name not in tracks:
            tracks[name] = ensure_track(tl, c["track_index"], name, report)
        track = tracks[name]
        if _overlaps_on(tl, track, c["start"], c["end"]):
            report.skipped.append("{}: auf {} liegt dort schon ein Clip".format(label, name))
            continue
        mpi = session.find_or_import(dn)
        item, mode = place(session, session.pool, mpi, track, c["start"], span[0], span[1], dn.first, mode)
        if item is None:
            report.errors.append("{}: konnte nicht in die Timeline gelegt werden".format(label))
            continue
        try:
            item.SetName(c["clip"] + DENOISE_SUFFIX)
        except Exception:
            pass
        report.done.append("{} -> {} ({} Frames)".format(label, name, span[1]))


def run_place_denoise(g):
    title = "VFX Denoise einsetzen"
    report = Report(title, ("Eingesetzt", "Uebersprungen"))
    try:
        session = ResolveSession(get_resolve(g))
        place_denoise(session, load_settings(), report)
    except Exception as exc:
        import traceback
        report.errors.append("{}\n{}".format(exc, traceback.format_exc()))
    show_popup(g, title, report.text())
    return report
