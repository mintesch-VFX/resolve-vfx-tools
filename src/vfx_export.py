# -*- coding: utf-8 -*-
"""
Export-Teil: Review-MOVs pro Clip rendern und EXR-Shots als Kopie in einen Output-Ordner legen.
Nachgebaut nach Mins Nuke-Studio-Presets:
  03_MOV_previews_H264 / 08_MOV_previews_for_EDIT -> {projectroot}/OUT/{DD}-{MM}-{YYYY}_VFX-review/{clip}.mov
  04_EXR_delivery                                -> {projectroot}/OUT/{DD}-{MM}-{YYYY}_delivery/{clip}/{filename}
"""
import datetime
import os
import subprocess
import tempfile

from vfx_versions_core import *  # noqa: F401,F403  BUILD:STRIP
from vfx_versions_core import ResolveSession, Report, find_versions, last_version_token, show_popup, get_resolve  # BUILD:STRIP

# --------------------------------------------------------------------------------------
# Einstellungen Export
# --------------------------------------------------------------------------------------

# Projektwurzel. Leer = automatisch: alles vor \SCENES\ im Pfad des Clips
# (X:\Constantin\JACKPOT\SCENES\... -> X:\Constantin\JACKPOT)
PROJECT_ROOT = ""
SCENES_FOLDER = "SCENES"

DATE_FORMAT = "%d-%m-%Y"
REVIEW_DIR = os.path.join("{root}", "OUT", "{date}_VFX-review")
DELIVERY_DIR = os.path.join("{root}", "OUT", "{date}_delivery", "{clip}")

# Review-MOV: Name eines Render-Presets aus dem Deliver-Page (leer = Einstellungen darunter)
REVIEW_PRESET = ""
REVIEW_FORMAT = "mov"
# Codec wird ueber diese Suchbegriffe in Resolves Codecliste gefunden.
# H.264 wie 03_MOV_previews_H264. Fuer DNxHD wie 08_MOV_previews_for_EDIT: ("DNxHD 220x", "DNxHD 220")
REVIEW_CODEC_MATCH = ("H.264", "H264")
REVIEW_WIDTH = 1920
REVIEW_HEIGHT = 1080
REVIEW_QUALITY = "High"
# Jobs nur in die Render Queue stellen (False) oder gleich rendern (True)
AUTO_START_RENDER = False

# EXR-Kopie: "full" = ganze Sequenz wie 04_EXR_delivery, "cut" = nur Schnittbereich plus Handles
DELIVERY_MODE = "full"
DELIVERY_HANDLES = 8


# --------------------------------------------------------------------------------------
# Hilfsfunktionen (ohne Resolve, testbar)
# --------------------------------------------------------------------------------------

def project_root_for(media_dir):
    if PROJECT_ROOT:
        return PROJECT_ROOT
    parts = os.path.normpath(media_dir).split(os.sep)
    low = [p.lower() for p in parts]
    if SCENES_FOLDER.lower() in low:
        idx = len(low) - 1 - low[::-1].index(SCENES_FOLDER.lower())
        root = os.sep.join(parts[:idx])
        if len(parts[0]) == 2 and parts[0].endswith(":") and idx == 1:
            root += os.sep
        return root
    return None


def clip_name_for(media):
    """{clip} wie in Nuke Studio: Versionsordner (JPT_0001_030_v02), sonst Dateiname ohne Frame."""
    folder = os.path.basename(os.path.normpath(media.dir))
    if last_version_token(folder):
        return folder
    if media.is_sequence:
        return media.prefix.rstrip("._- ") or folder
    return os.path.splitext(media.filename)[0]


def fill(template, root, clip, today=None):
    today = today or datetime.date.today()
    return template.format(root=root, clip=clip, date=today.strftime(DATE_FORMAT))


def copy_commands(media, dest, mode="full", left=0, duration=0, handles=0):
    """Zeilen einer Windows-Batchdatei, die die Media nach dest kopieren."""
    lines = ['if not exist "{0}" mkdir "{0}"'.format(dest)]
    if not media.is_sequence:
        lines.append('robocopy "{}" "{}" "{}" /NJH /NDL /NP /R:1 /W:1'.format(media.dir, dest, media.filename))
        return lines, 1
    if mode == "full":
        mask = media.prefix + "*" + media.ext
        lines.append('robocopy "{}" "{}" "{}" /NJH /NDL /NP /MT:8 /R:1 /W:1'.format(media.dir, dest, mask))
        return lines, len(media.frames)
    first = max(media.first, media.first + int(left) - handles)
    last = min(media.last, media.first + int(left) + int(duration) - 1 + handles)
    have = set(media.frames)
    n = 0
    for f in range(first, last + 1):
        if f in have:
            lines.append('copy /Y "{}" "{}" >nul'.format(media.frame_path(f), dest))
            n += 1
    return lines, n


# --------------------------------------------------------------------------------------
# Resolve-Teil
# --------------------------------------------------------------------------------------

def _export_items(session):
    """Markierte Videoclips, sonst alle versionierten VFX-Clips der Timeline."""
    tl = session.timeline
    try:
        selected = [i for i in (tl.GetSelectedClips() or []) if session._is_video(i)]
    except Exception:
        selected = []
    if selected:
        return selected, "markierte Clips"
    out = []
    for item in session.items_for_scope("all"):
        mpi = session.current_mpi(item)
        media = session._media_of_item(mpi) if mpi else None
        if media is not None and find_versions(media):
            out.append(item)
    return out, "alle VFX-Clips der Timeline"


def _sorted(items):
    def key(i):
        try:
            return float(i.GetStart())
        except Exception:
            return 0.0
    return sorted(items, key=key)


def _pick_codec(project):
    codecs = project.GetRenderCodecs(REVIEW_FORMAT) or {}
    for desc, name in codecs.items():
        hay = (desc + " " + name).lower()
        if any(m.lower() in hay for m in REVIEW_CODEC_MATCH):
            return name
    raise RuntimeError("Codec {} nicht gefunden. Verfuegbar: {}".format(
        "/".join(REVIEW_CODEC_MATCH), ", ".join(sorted(codecs))))


def render_reviews(session, report):
    project = session.project
    items, scope = _export_items(session)
    report.headings = ("In die Render Queue gestellt" if not AUTO_START_RENDER else "Gerendert", "Uebersprungen")
    if not items:
        return
    codec = None
    if not REVIEW_PRESET:
        codec = _pick_codec(project)
    used = {}
    job_ids = []
    for item in _sorted(items):
        mpi = session.current_mpi(item)
        media = session._media_of_item(mpi) if mpi else None
        clip = clip_name_for(media) if media else item.GetName()
        root = project_root_for(media.dir) if media else (PROJECT_ROOT or None)
        if not root:
            report.skipped.append("{}: Projektwurzel nicht gefunden (kein \\{}\\ im Pfad, PROJECT_ROOT setzen)".format(
                clip, SCENES_FOLDER))
            continue
        used[clip] = used.get(clip, 0) + 1
        name = clip if used[clip] == 1 else "{}_{}".format(clip, used[clip])
        target = fill(REVIEW_DIR, root, clip)
        if not os.path.isdir(target):
            os.makedirs(target)
        if REVIEW_PRESET:
            if not project.LoadRenderPreset(REVIEW_PRESET):
                raise RuntimeError("Render-Preset '{}' nicht gefunden".format(REVIEW_PRESET))
        project.SetCurrentRenderMode(1)
        settings = {"SelectAllFrames": False,
                    "MarkIn": int(item.GetStart()),
                    "MarkOut": int(item.GetStart()) + int(round(item.GetDuration())) - 1,
                    "TargetDir": target, "CustomName": name,
                    "ExportVideo": True, "ExportAudio": False}
        if not REVIEW_PRESET:
            project.SetCurrentRenderFormatAndCodec(REVIEW_FORMAT, codec)
            settings.update({"FormatWidth": REVIEW_WIDTH, "FormatHeight": REVIEW_HEIGHT,
                             "VideoQuality": REVIEW_QUALITY})
        if not project.SetRenderSettings(settings):
            report.errors.append("{}: Render-Einstellungen abgelehnt".format(name))
            continue
        job = project.AddRenderJob()
        if not job:
            report.errors.append("{}: Render-Job nicht angelegt".format(name))
            continue
        job_ids.append(job)
        report.done.append("{}.{} -> {}".format(name, REVIEW_FORMAT, target))
    report.info.append("Auswahl: {}\n".format(scope))
    if job_ids and AUTO_START_RENDER:
        project.StartRendering(job_ids)


def copy_delivery(session, report, launch=True):
    items, scope = _export_items(session)
    report.headings = ("Kopie gestartet", "Uebersprungen")
    lines = ["@echo off", "chcp 65001 >nul", "echo VFX Delivery Kopie", "echo."]
    seen = set()
    for item in _sorted(items):
        mpi = session.current_mpi(item)
        media = session._media_of_item(mpi) if mpi else None
        if media is None:
            report.skipped.append("{}: keine Datei auf der Platte gefunden".format(item.GetName()))
            continue
        root = project_root_for(media.dir)
        clip = clip_name_for(media)
        if not root:
            report.skipped.append("{}: Projektwurzel nicht gefunden (PROJECT_ROOT setzen)".format(clip))
            continue
        dest = fill(DELIVERY_DIR, root, clip)
        key = (media.key(), dest, DELIVERY_MODE)
        if key in seen:
            continue
        seen.add(key)
        cmds, n = copy_commands(media, dest, DELIVERY_MODE, item.GetLeftOffset(), item.GetDuration(),
                                DELIVERY_HANDLES)
        lines.append("echo {} ({} Dateien)".format(clip, n))
        lines += cmds
        report.done.append("{} ({} Dateien) -> {}".format(clip, n, dest))
    if not report.done:
        return None
    lines += ["echo.", "echo Fertig.", "pause"]
    bat = os.path.join(tempfile.gettempdir(),
                       "vfx_delivery_{}.bat".format(datetime.datetime.now().strftime("%Y%m%d_%H%M%S")))
    with open(bat, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write("\n".join(lines) + "\n")
    report.info.append("Auswahl: {}\n".format(scope))
    if launch:
        if os.name == "nt":
            os.startfile(bat)  # eigenes Konsolenfenster, Resolve bleibt bedienbar
        else:
            subprocess.Popen(["sh", "-c", "echo 'nur unter Windows: {}'".format(bat)])
    return bat


EXPORT_TITLES = {"review": "VFX Review-MOVs", "delivery": "VFX EXR Delivery"}


def run_export(g, kind):
    title = EXPORT_TITLES[kind]
    report = Report(title)
    try:
        session = ResolveSession(get_resolve(g))
        if kind == "review":
            render_reviews(session, report)
        else:
            copy_delivery(session, report)
    except Exception as exc:
        report.errors.append(str(exc))
    if not (report.done or report.errors or report.skipped):
        report.info = ["Keine Clips gefunden. Clips markieren oder VFX-Versionen in die Timeline legen."]
    show_popup(g, title, report.text())
    return report
