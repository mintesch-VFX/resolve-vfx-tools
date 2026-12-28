# -*- coding: utf-8 -*-
# VFX Panel
# Acts on: floating panel with buttons for all VFX tools, live info for the clip under the playhead
# Generated from src/, edit there and run build.py.
"""
VFX Versions fuer DaVinci Resolve Studio (getestet gegen API-Doku 21.1.2)

Versioniert VFX-Clips in der Timeline wie Alt+Pfeil hoch/runter in Nuke Studio.
Erwartete Struktur (Beispiel):
    X:\\Constantin\\JACKPOT\\SCENES\\JPT_0001_030\\OUT\\JPT_0001_030_v01\\JPT_0001_030_v01.1001.exr
    X:\\Constantin\\JACKPOT\\SCENES\\JPT_0001_030\\OUT\\JPT_0001_030_v02\\JPT_0001_030_v02.1001.exr
Die Version steckt im Ordnernamen (_v01) und/oder im Dateinamen. Beides wird erkannt.

Diese Datei ist der Kern. Die Menue-Skripte unter Workspace > Scripts werden daraus
per build.py erzeugt (jede Datei ist eigenstaendig, damit Resolve nichts importieren muss).
"""

import os
import re

# --------------------------------------------------------------------------------------
# Einstellungen
# --------------------------------------------------------------------------------------

# "take":    neue Version wird als Take an den Timeline-Clip gehaengt (Take Selector).
#            Alte Versionen bleiben im Clip und sind per Take Selector umschaltbar.
#            Wirkt nur auf diesen einen Timeline-Clip. Empfohlen.
# "replace": der Media-Pool-Clip bekommt die neue Datei (Replace Clip).
#            Wirkt auf ALLE Timelines, die diesen Media-Pool-Clip benutzen.
METHOD = "take"

# Media-Pool-Bin, in den neue Versionen importiert werden (pro Shot ein Unterordner)
VERSION_BIN = "VFX Versions"

# Erlaubte Medien
SEQ_EXTS = (".exr", ".dpx", ".tif", ".tiff", ".png", ".jpg", ".jpeg", ".tga", ".cin")
MOVIE_EXTS = (".mov", ".mxf", ".mp4", ".avi")

# Popup auch bei Erfolg zeigen (Fehler und Hinweise werden immer gezeigt)
SHOW_SUCCESS_POPUP = False

# Clips ueberspringen, wenn die neue Version den geschnittenen Bereich nicht abdeckt
SKIP_IF_NOT_COVERED = True

# Timeline-Clip beim Versionieren umbenennen: JPT_0001_030_v02 statt JPT_0001_030_v02.[1001-1100].exr
RENAME_CLIPS = True

# Wipe: so viel vom VFX-Clip wird rechts weggeschnitten (0.5 = halbes Bild), darunter liegt die Plate
WIPE_FRACTION = 0.5

VERSION_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])(?P<v>[vV])(?P<num>\d+)(?![0-9])")
FRAME_RE = re.compile(r"^(?P<prefix>.*?)(?P<frame>\d+)(?P<ext>\.[A-Za-z0-9]+)$")
RANGE_RE = re.compile(r"[\[\(]\d+\s*-\s*\d+[\]\)]")


# --------------------------------------------------------------------------------------
# Dateisystem: Sequenzen und Versionen finden (ohne Resolve, testbar)
# --------------------------------------------------------------------------------------

class Media(object):
    """Eine Bildsequenz oder eine einzelne Filmdatei auf der Platte."""

    def __init__(self, directory, prefix, ext, frames=None, pad=0, filename=None):
        self.dir = directory
        self.prefix = prefix
        self.ext = ext
        self.frames = sorted(frames) if frames else []
        self.pad = pad
        self.filename = filename  # nur bei Filmdateien

    @property
    def is_sequence(self):
        return self.filename is None

    @property
    def first(self):
        return self.frames[0] if self.frames else 0

    @property
    def last(self):
        return self.frames[-1] if self.frames else 0

    @property
    def length(self):
        if not self.is_sequence:
            return None
        return self.last - self.first + 1

    @property
    def missing(self):
        if not self.is_sequence or not self.frames:
            return []
        have = set(self.frames)
        return [f for f in range(self.first, self.last + 1) if f not in have]

    def pattern(self):
        if not self.is_sequence:
            return os.path.join(self.dir, self.filename)
        token = "%0{}d".format(self.pad) if self.pad > 1 else "%d"
        return os.path.join(self.dir, self.prefix + token + self.ext)

    def frame_path(self, frame):
        if not self.is_sequence:
            return os.path.join(self.dir, self.filename)
        return os.path.join(self.dir, self.prefix + str(frame).zfill(self.pad) + self.ext)

    def label(self):
        if not self.is_sequence:
            return self.filename
        return "{}[{}-{}]{}".format(self.prefix, self.first, self.last, self.ext)

    def key(self):
        name = self.filename if not self.is_sequence else self.prefix
        return (os.path.normcase(os.path.normpath(self.dir)), name.lower(), self.ext.lower())

    def __repr__(self):
        return "Media({})".format(os.path.join(self.dir, self.label()))


def scan_dir(directory):
    """Alle Sequenzen und Filmdateien eines Ordners."""
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    groups = {}
    movies = []
    for n in names:
        low = n.lower()
        ext = os.path.splitext(low)[1]
        if ext in MOVIE_EXTS:
            movies.append(Media(directory, os.path.splitext(n)[0], os.path.splitext(n)[1], filename=n))
            continue
        if ext not in SEQ_EXTS:
            continue
        m = FRAME_RE.match(n)
        if not m:
            continue
        key = (m.group("prefix"), m.group("ext"))
        g = groups.setdefault(key, {"frames": [], "pads": set()})
        g["frames"].append(int(m.group("frame")))
        digits = m.group("frame")
        g["pads"].add(len(digits) if digits.startswith("0") or len(digits) > 1 else 1)
    result = []
    for (prefix, ext), g in groups.items():
        pad = min(g["pads"]) if g["pads"] else 0
        result.append(Media(directory, prefix, ext, g["frames"], pad))
    return result + movies


def last_version_token(text):
    """Letztes v### im Text als Match oder None."""
    found = list(VERSION_TOKEN_RE.finditer(text))
    return found[-1] if found else None


def version_of(text):
    m = last_version_token(text)
    return int(m.group("num")) if m else None


def _token_regex(text):
    """Regex, der text mit beliebiger Versionsnummer an der Stelle des letzten v### matcht."""
    m = last_version_token(text)
    if not m:
        return None
    pre = re.escape(text[:m.start()])
    post = re.escape(text[m.end():])
    return re.compile("^" + pre + "[vV](\\d+)" + post + "$", re.IGNORECASE)


def _replace_all_tokens(text, old_token, new_token):
    """Ersetzt jedes Vorkommen der alten Versionsmarke (z.B. v01) durch die neue (z.B. v02)."""
    if not old_token:
        return text
    return re.sub(r"(?<![A-Za-z0-9])" + re.escape(old_token) + r"(?![0-9])", new_token, text)


def strip_range(name):
    """'JPT_v01.[1001-1100].exr' -> 'JPT_v01..exr'; einzelne Frame-Nummer bleibt erhalten."""
    return RANGE_RE.sub("", name)


def identify_media(directory, filename):
    """Findet die Media (Sequenz/Film) auf der Platte, die zu Resolves 'File Name' passt."""
    candidates = scan_dir(directory)
    if not candidates:
        return None
    low = filename.lower()
    ext = os.path.splitext(strip_range(low))[1]
    # Filmdatei exakt
    for c in candidates:
        if not c.is_sequence and c.filename.lower() == low:
            return c
    seqs = [c for c in candidates if c.is_sequence and c.ext.lower() == ext]
    # Resolve zeigt Sequenzen z.B. als 'name.[1001-1100].exr', 'name_[1001-1100].exr' oder 'name.1001.exr'
    stripped = strip_range(low)
    best = None
    for c in seqs:
        p = c.prefix.lower()
        if low.startswith(p) or stripped.startswith(p) or stripped.startswith(p.rstrip("._-")):
            if best is None or len(c.prefix) > len(best.prefix):
                best = c
    if best:
        return best
    return seqs[0] if len(seqs) == 1 else None


def display_name(media):
    """Clipname wie in Nuke Studio: Versionsordner (JPT_0001_030_v02), sonst Dateiname ohne Frames/Endung."""
    folder = os.path.basename(os.path.normpath(media.dir))
    if last_version_token(folder):
        return folder
    if media.is_sequence:
        return media.prefix.rstrip("._- ") or folder
    return os.path.splitext(media.filename)[0]


def wipe_width(timeline_width, fraction=None):
    fraction = WIPE_FRACTION if fraction is None else fraction
    return float(int(round(float(timeline_width) * fraction)))


def shot_name(media):
    """Shotname ohne Version: JPT_0035A_020_v11 -> JPT_0035A_020."""
    folder = os.path.basename(os.path.normpath(media.dir))
    name = folder if last_version_token(folder) else (
        media.prefix if media.is_sequence else os.path.splitext(media.filename)[0])
    m = last_version_token(name)
    if m:
        name = name[:m.start()]
    return name.rstrip("._- ") or folder


class Version(object):
    def __init__(self, number, token, media):
        self.number = number
        self.token = token
        self.media = media

    def __repr__(self):
        return "v{} {}".format(self.number, self.media)


def find_versions(current):
    """Alle Versionen zur aktuellen Media, aufsteigend sortiert.

    Fall A: Ordnername traegt die Version (.../JPT_0001_030_v01/...): Geschwisterordner.
    Fall B: nur der Dateiname traegt die Version: Geschwisterdateien im selben Ordner.
    """
    folder = os.path.basename(os.path.normpath(current.dir))
    name = current.filename if not current.is_sequence else current.prefix
    versions = {}

    folder_tok = last_version_token(folder)
    if folder_tok:
        parent = os.path.dirname(os.path.normpath(current.dir))
        rx = _token_regex(folder)
        old_token = folder_tok.group(0)
        try:
            siblings = sorted(os.listdir(parent))
        except OSError:
            siblings = []
        for s in siblings:
            full = os.path.join(parent, s)
            m = rx.match(s)
            if not m or not os.path.isdir(full):
                continue
            new_token = last_version_token(s).group(0)
            expected = _replace_all_tokens(name, old_token, new_token)
            media = _pick_media(scan_dir(full), current, expected)
            if media is not None:
                num = int(m.group(1))
                versions[num] = Version(num, new_token, media)
    else:
        file_tok = last_version_token(name)
        if not file_tok:
            return []
        rx = _token_regex(name)
        for c in scan_dir(current.dir):
            if c.is_sequence != current.is_sequence or c.ext.lower() != current.ext.lower():
                continue
            cname = c.filename if not c.is_sequence else c.prefix
            m = rx.match(cname)
            if m:
                num = int(m.group(1))
                versions[num] = Version(num, last_version_token(cname).group(0), c)
    return [versions[k] for k in sorted(versions)]


def _pick_media(candidates, current, expected_name):
    same_kind = [c for c in candidates
                 if c.is_sequence == current.is_sequence and c.ext.lower() == current.ext.lower()]
    for c in same_kind:
        cname = c.filename if not c.is_sequence else c.prefix
        if cname.lower() == expected_name.lower():
            return c
    # Fallback: genau eine passende Sequenz im Versionsordner
    if len(same_kind) == 1:
        return same_kind[0]
    return None


def pick_target(versions, current_number, action):
    """action: 'up', 'down', 'latest' oder int (bestimmte Version)."""
    nums = [v.number for v in versions]
    if not nums:
        return None
    if action == "latest":
        return versions[-1]
    if isinstance(action, int):
        return next((v for v in versions if v.number == action), None)
    if action == "up":
        higher = [v for v in versions if v.number > current_number]
        return higher[0] if higher else None
    if action == "down":
        lower = [v for v in versions if v.number < current_number]
        return lower[-1] if lower else None
    return None


def compute_extents(old_media, new_media, left_offset, duration):
    """Quell-In/Out (0-basiert, inklusive) fuer die neue Version.

    Abgleich ueber die Frame-Nummer: Der Frame, der in der alten Version am Schnitt-In liegt
    (z.B. 1009), liegt in der neuen Version an derselben Frame-Nummer.
    Bei Filmdateien (keine Frame-Nummern) bleibt der relative Offset gleich.
    Rueckgabe: (start, end, problem_text_or_None)
    """
    left = int(round(left_offset))
    dur = int(round(duration))
    if old_media.is_sequence and new_media.is_sequence:
        abs_in = old_media.first + left
        start = abs_in - new_media.first
    else:
        start = left
    end = start + dur - 1
    problem = None
    if new_media.is_sequence:
        if start < 0 or end > new_media.length - 1:
            problem = "new version does not cover the cut (needs {}-{}, has {}-{})".format(
                new_media.first + start, new_media.first + end, new_media.first, new_media.last)
        else:
            gaps = [f for f in new_media.missing
                    if new_media.first + start <= f <= new_media.first + end]
            if gaps:
                problem = "{} missing frames in the cut range (e.g. {})".format(len(gaps), gaps[0])
    return start, end, problem


# --------------------------------------------------------------------------------------
# Resolve-Teil
# --------------------------------------------------------------------------------------

class Report(object):
    def __init__(self, title, headings=("Changed", "Skipped")):
        self.title = title
        self.headings = headings
        self.info = []
        self.done = []
        self.skipped = []
        self.errors = []

    def text(self):
        lines = list(self.info)
        if self.done:
            lines.append("{} ({}):".format(self.headings[0], len(self.done)))
            lines += ["  " + s for s in self.done]
        if self.skipped:
            lines.append("{} ({}):".format(self.headings[1], len(self.skipped)))
            lines += ["  " + s for s in self.skipped]
        if self.errors:
            lines.append("Errors ({}):".format(len(self.errors)))
            lines += ["  " + s for s in self.errors]
        if not (self.done or self.skipped or self.errors):
            lines.append("No VFX clips found. Put the playhead on a clip or select clips.")
        return "\n".join(lines)


class ResolveSession(object):
    def __init__(self, resolve):
        self.resolve = resolve
        self.project = resolve.GetProjectManager().GetCurrentProject()
        if not self.project:
            raise RuntimeError("No project open.")
        self.timeline = self.project.GetCurrentTimeline()
        if not self.timeline:
            raise RuntimeError("No timeline open.")
        self.pool = self.project.GetMediaPool()
        self._index = None

    # ---- Media Pool ---------------------------------------------------------------

    def _walk(self, folder):
        yield folder
        for sub in folder.GetSubFolderList() or []:
            for f in self._walk(sub):
                yield f

    def _media_of_item(self, mpi):
        try:
            props = mpi.GetClipProperty() or {}
        except Exception:
            return None
        directory = props.get("Clip Directory") or ""
        fname = props.get("File Name") or ""
        if not directory:
            fp = props.get("File Path") or ""
            directory, fname = os.path.dirname(fp), fname or os.path.basename(fp)
        if not directory or not fname:
            return None
        return identify_media(directory, fname)

    def _build_index(self):
        self._index = {}
        for folder in self._walk(self.pool.GetRootFolder()):
            for clip in folder.GetClipList() or []:
                try:
                    name = clip.GetName() or ""
                except Exception:
                    continue
                if not last_version_token(name) and not last_version_token(
                        clip.GetClipProperty("Clip Directory") or ""):
                    continue
                media = self._media_of_item(clip)
                if media is not None:
                    self._index.setdefault(media.key(), clip)

    def find_or_import(self, media):
        if self._index is None:
            self._build_index()
        hit = self._index.get(media.key())
        if hit is not None:
            return hit
        target = self._version_bin(media)
        previous = self.pool.GetCurrentFolder()
        self.pool.SetCurrentFolder(target)
        try:
            if media.is_sequence:
                info = {"FilePath": media.pattern(), "StartIndex": media.first, "EndIndex": media.last}
            else:
                info = {"FilePath": media.pattern()}
            items = self.pool.ImportMedia([info]) or []
        finally:
            if previous:
                self.pool.SetCurrentFolder(previous)
        if not items:
            raise RuntimeError("Import failed: " + media.pattern())
        self._index[media.key()] = items[0]
        return items[0]

    def _version_bin(self, media):
        root = self.pool.GetRootFolder()
        vbin = self._sub(root, VERSION_BIN)
        return self._sub(vbin, shot_name(media) or "Shots")

    def _sub(self, parent, name):
        for f in parent.GetSubFolderList() or []:
            if f.GetName() == name:
                return f
        return self.pool.AddSubFolder(parent, name)

    # ---- Timeline -----------------------------------------------------------------

    def items_for_scope(self, scope):
        tl = self.timeline
        if scope == "all":
            out = []
            for t in range(1, (tl.GetTrackCount("video") or 0) + 1):
                out += [i for i in (tl.GetItemListInTrack("video", t) or []) if i]
            return out
        selected = []
        try:
            selected = tl.GetSelectedClips() or []
        except Exception:
            selected = []
        selected = [i for i in selected if self._is_video(i)]
        if selected:
            return selected
        cur = tl.GetCurrentVideoItem()
        vers = self.versioned_under_playhead()
        if vers is not None:
            return [vers]
        return [cur] if cur else []

    def _path_has_version(self, item):
        """Cheap check without disk access: file name or its folder carries a version (v01 ...)."""
        try:
            mpi = self.current_mpi(item)
            fp = (mpi.GetClipProperty("File Path") or "") if mpi else ""
        except Exception:
            return False
        if not fp:
            return False
        return bool(last_version_token(os.path.basename(fp)) or
                    last_version_token(os.path.basename(os.path.dirname(fp))))

    def playhead_frame(self):
        tl = self.timeline
        try:
            fps = float(tl.GetSetting("timelineFrameRate") or 24)
            parts = [int(x) for x in str(tl.GetCurrentTimecode()).replace(";", ":").split(":")]
            h, m, s, f = parts[-4:]
            return int(((h * 60 + m) * 60 + s) * int(round(fps)) + f)
        except Exception:
            return None

    def versioned_under_playhead(self):
        """Topmost clip with a version under the playhead, also on tracks that are switched off.
        GetCurrentVideoItem skips disabled tracks: with the VFX track off it returned the plate
        and Version Up said 'no newer version' (21.12.2026)."""
        tl = self.timeline
        frame = self.playhead_frame()
        if frame is None:
            return None
        for t in range((tl.GetTrackCount("video") or 0), 0, -1):
            for it in tl.GetItemListInTrack("video", t) or []:
                try:
                    if not (it.GetStart() <= frame < it.GetEnd()):
                        continue
                except Exception:
                    continue
                if self._path_has_version(it):
                    return it
        return None

    @staticmethod
    def _is_video(item):
        try:
            return (item.GetTrackTypeAndIndex() or ["video"])[0] == "video"
        except Exception:
            return True

    def _is_locked(self, item):
        try:
            ttype, idx = item.GetTrackTypeAndIndex()[:2]
            return bool(self.timeline.GetIsTrackLocked(ttype, idx))
        except Exception:
            return False

    def current_mpi(self, item):
        """Media-Pool-Clip der aktiven Version (bei Take Selector der gewaehlte Take)."""
        try:
            if (item.GetTakesCount() or 0) > 0:
                info = item.GetTakeByIndex(item.GetSelectedTakeIndex()) or {}
                if info.get("mediaPoolItem"):
                    return info["mediaPoolItem"]
        except Exception:
            pass
        return item.GetMediaPoolItem()

    # ---- Versionieren ---------------------------------------------------------------

    def version_item(self, item, action, report):
        name = item.GetName()
        if self._is_locked(item):
            report.skipped.append("{}: track locked".format(name))
            return
        mpi = self.current_mpi(item)
        if mpi is None:
            return  # Generator, Titel, Compound usw.
        current = self._media_of_item(mpi)
        if current is None:
            return
        versions = find_versions(current)
        if not versions:
            return  # kein versionierter VFX-Clip
        cur_num = None
        for v in versions:
            if v.media.key() == current.key():
                cur_num = v.number
        if cur_num is None:
            cur_num = version_of(os.path.basename(os.path.normpath(current.dir))) or version_of(
                current.prefix if current.is_sequence else current.filename)
        target = pick_target(versions, cur_num, action)
        label = "{} v{:02d}".format(name, cur_num or 0)
        if target is None or target.number == cur_num:
            what = {"up": "no higher version", "down": "no lower version"}.get(
                action, "already latest")
            report.skipped.append("{}: {}".format(label, what))
            return

        start, end, problem = compute_extents(current, target.media, item.GetLeftOffset(), item.GetDuration())
        if problem and SKIP_IF_NOT_COVERED:
            report.skipped.append("{} -> v{:02d}: {}".format(label, target.number, problem))
            return

        new_mpi = self.find_or_import(target.media)
        if METHOD == "replace":
            ok, note = self._apply_replace(mpi, target.media)
        else:
            ok, note = self._apply_take(item, new_mpi, start, end,
                                        target.media.first if target.media.is_sequence else 0)
        if ok and RENAME_CLIPS:
            self._rename(item, display_name(target.media))
        msg = "{} -> v{:02d}".format(label, target.number)
        if note:
            msg += " ({})".format(note)
        if problem:
            msg += " [Warning: {}]".format(problem)
        (report.done if ok else report.errors).append(msg)

    def _find_take(self, item, mpi):
        uid = mpi.GetUniqueId()
        for i in range(1, (item.GetTakesCount() or 0) + 1):
            info = item.GetTakeByIndex(i) or {}
            other = info.get("mediaPoolItem")
            if other is not None and other.GetUniqueId() == uid:
                return i
        return 0

    def _apply_take(self, item, new_mpi, start, end, first_frame=0):
        """Neue Version als Take anhaengen und waehlen.

        Resolve 21.1 erwartet bei Bildsequenzen die echten Frame-Nummern (z.B. 1001-1256),
        live geprueft am 03.12.2026. Deshalb zuerst absolut, danach 0-basiert als Ausweichweg.
        """
        expected_left = start
        idx = self._find_take(item, new_mpi)
        if idx:
            ok = item.SelectTakeByIndex(idx)
            return bool(ok), "take {} selected".format(idx) if ok else "switching take failed"
        attempts = []
        if first_frame:
            attempts.append((first_frame + start, first_frame + end))
        attempts.append((start, end))
        fallback = None
        last_error = "AddTake failed"
        for a_start, a_end in attempts:
            ok, idx, got = self._add_and_select(item, new_mpi, a_start, a_end)
            if not ok:
                last_error = "{} (Frames {}-{})".format(idx, a_start, a_end)
                continue
            if got is None or got == expected_left:
                return True, "Take {}".format(idx)
            if fallback is None:
                fallback = (idx, got)
                continue
            item.DeleteTakeByIndex(idx)
        if fallback is not None:
            return True, "Warning timing: offset {} instead of {}".format(fallback[1], expected_left)
        return False, last_error

    @staticmethod
    def _add_and_select(item, new_mpi, start, end):
        if not item.AddTake(new_mpi, start, end):
            return False, "AddTake failed", None
        idx = item.GetTakesCount()
        if not item.SelectTakeByIndex(idx):
            return False, "new take {} cannot be selected".format(idx), None
        try:
            got = int(round(item.GetLeftOffset()))
        except Exception:
            got = None
        return True, idx, got

    def _apply_replace(self, mpi, media):
        path = media.frame_path(media.first)
        try:
            usage = int(mpi.GetClipProperty("Usage") or 0)
        except Exception:
            usage = 0
        ok = mpi.ReplaceClipPreserveSubClip(path) if hasattr(mpi, "ReplaceClipPreserveSubClip") else False
        if not ok:
            ok = mpi.ReplaceClip(path)
        self._index = None
        note = "Replace Clip"
        if usage > 1:
            note += ", affects {} uses".format(usage)
        return bool(ok), note

    @staticmethod
    def _rename(item, name):
        try:
            if item.GetName() != name:
                return bool(item.SetName(name))
        except Exception:
            return False
        return True

    def media_of(self, item):
        mpi = self.current_mpi(item)
        return self._media_of_item(mpi) if mpi else None

    def vfx_items(self):
        """Markierte Videoclips, sonst alle versionierten VFX-Clips der Timeline."""
        try:
            selected = [i for i in (self.timeline.GetSelectedClips() or []) if self._is_video(i)]
        except Exception:
            selected = []
        if selected:
            return selected, "selected clips"
        out = []
        for item in self.items_for_scope("all"):
            media = self.media_of(item)
            if media is not None and find_versions(media):
                out.append(item)
        return out, "all VFX clips in the timeline"

    def name_item(self, item, report):
        media = self.media_of(item)
        if media is None:
            return
        new = display_name(media)
        old = item.GetName()
        if old == new:
            report.skipped.append("{}: already correct".format(new))
        elif self._rename(item, new):
            report.done.append("{} -> {}".format(old, new))
        else:
            report.errors.append("{}: rename failed".format(old))

    def wipe(self, report):
        items, scope = self.vfx_items()
        if not items:
            report.info.append("No VFX clips found. Select clips or put VFX versions in the timeline.")
            return
        width = int(self.timeline.GetSetting("timelineResolutionWidth") or 1920)
        crop = wipe_width(width)

        def cropped(i):
            try:
                return float(i.GetProperty("CropRight") or 0) > 0
            except Exception:
                return False

        turn_on = not any(cropped(i) for i in items)
        value = crop if turn_on else 0.0
        report.headings = ("Wipe on" if turn_on else "Wipe off", "Skipped")
        for item in items:
            if self._is_locked(item):
                report.skipped.append("{}: track locked".format(item.GetName()))
                continue
            ok = False
            try:
                ok = item.SetProperty("CropRight", value)
            except Exception:
                ok = False
            if not ok and hasattr(item, "SetProperties"):
                ok = item.SetProperties({"CropRight": value})
            (report.done if ok else report.errors).append(item.GetName())
        report.info.append("Scope: {}\n".format(scope))

    def status_item(self, item, report):
        mpi = self.current_mpi(item)
        if mpi is None:
            return
        current = self._media_of_item(mpi)
        if current is None:
            return
        versions = find_versions(current)
        if not versions:
            return
        cur = next((v.number for v in versions if v.media.key() == current.key()), None)
        latest = versions[-1].number
        if cur is not None and cur < latest:
            report.done.append("{}: v{:02d} active, latest v{:02d}".format(item.GetName(), cur, latest))
        else:
            report.skipped.append("{}: up to date (v{:02d})".format(item.GetName(), cur or latest))


# --------------------------------------------------------------------------------------
# Einstieg
# --------------------------------------------------------------------------------------

def get_resolve(g):
    r = g.get("resolve")
    if r is not None and hasattr(r, "GetProjectManager"):
        return r
    bmd_mod = g.get("bmd")
    if bmd_mod is not None:
        try:
            r = bmd_mod.scriptapp("Resolve")
            if r:
                return r
        except Exception:
            pass
    import DaVinciResolveScript as dvr  # externer Aufruf (ResolvePython.exe)
    return dvr.scriptapp("Resolve")


def show_popup(g, title, text):
    print("[{}]\n{}".format(title, text))
    try:
        fu = g.get("fusion") or g.get("fu")
        if fu is None:
            fu = g["resolve"].Fusion()
        bmd_mod = g["bmd"]
        ui = fu.UIManager
        disp = bmd_mod.UIDispatcher(ui)
        win = disp.AddWindow(
            {"ID": "VFXVersionsWin", "WindowTitle": title, "Geometry": [300, 200, 640, 360]},
            [ui.VGroup([
                ui.TextEdit({"ID": "Body", "Text": text, "ReadOnly": True}),
                ui.HGroup({"Weight": 0}, [ui.HGap(0, 1), ui.Button({"ID": "OK", "Text": "OK"})]),
            ])])

        def _close(ev):
            disp.ExitLoop()

        win.On.OK.Clicked = _close
        win.On.VFXVersionsWin.Close = _close
        win.Show()
        disp.RunLoop()
        win.Hide()
    except Exception:
        pass


TITLES = {"up": "VFX Version Up", "down": "VFX Version Down", "latest": "VFX Version Latest",
          "status": "VFX Version Status", "names": "VFX Clip Names", "wipe": "VFX Wipe"}


def run(g, action, scope="auto"):
    title = TITLES.get(action, "VFX Versions")
    report = Report(title, ("Outdated", "Up to date") if action == "status" else ("Changed", "Skipped"))
    try:
        session = ResolveSession(get_resolve(g))
        items = [] if action == "wipe" else session.items_for_scope(scope)
        if action == "wipe":
            session.wipe(report)
        for item in items:
            try:
                if action == "names":
                    session.name_item(item, report)
                elif action == "status":
                    session.status_item(item, report)
                else:
                    session.version_item(item, action, report)
            except Exception as exc:
                report.errors.append("{}: {}".format(_safe_name(item), exc))
    except Exception as exc:
        report.errors.append(str(exc))
    quiet = (action not in ("status", "names") and not report.errors and report.done and not SHOW_SUCCESS_POPUP
             and not any("Warning" in d for d in report.done))
    if quiet:
        print("[{}]\n{}".format(title, report.text()))
    else:
        if action == "status" and not report.errors:
            head = "" if report.done else "All VFX clips are up to date.\n\n"
            show_popup(g, title, head + report.text())
        else:
            show_popup(g, title, report.text())
    return report


def _safe_name(item):
    try:
        return item.GetName()
    except Exception:
        return "?"

"""
Fenster "VFX Export": Mins Nuke-Studio-Exportpresets in Resolve.

Jedes Preset hat im Fenster ein Pfad-Feld mit Tokens wie in Nuke Studio, das sich vor jedem
Export aendern laesst. Die Felder werden in vfx_export_presets.json gespeichert.

Tokens: {projectroot} {shot} {track} {clip} {filename} {filebase} {ext} {version}
        {DD} {MM} {YYYY} {YY} {hh} {mm}

  00 EXR Copy      Frames des Schnitts (plus Handles) mit Originalnamen in den Shotordner kopieren
  01 Denoise       im Hintergrund in Nuke mit Mins Denoise-Vorlage (Neat Video) rechnen
  02 Nuke-Skript   .nk wie aus Nuke Studio, danach im Hintergrund ShotSetup (F3) inkl. DasGrain Analyze
  03 Review-MOV    Render-Jobs in Resolves Render Queue
  04 EXR Delivery  ganze Sequenz (oder Schnitt) in den Delivery-Ordner kopieren
  06 Thumbnails    erstes Bild des Schnitts als JPG
Kopieren und Nuke laufen nacheinander in einem eigenen Konsolenfenster, Resolve bleibt frei.
"""
import copy as _copy
import datetime
import glob
import json
import os
import re
import shutil
import struct
import tempfile
import time


# --------------------------------------------------------------------------------------
# Voreinstellungen (werden beim ersten Start in die JSON-Datei geschrieben)
# --------------------------------------------------------------------------------------

DEFAULT_SETTINGS = {
    "version": 4,
    "projectroot": "",            # leer = alles vor \SCENES\ im Pfad des Clips
    "nuke_exe": "",               # leer = neueste C:\Program Files\Nuke17*\Nuke17*.exe
    "nuke_dir": r"G:\Meine Ablage\StockFootage\nuke_Min",
    "start_frame": 1001,
    "prepare_steps": ["copy", "denoise", "nuke", "render"],  # Haken in Prepare Shots
    "presets": [
        {"id": "copy", "name": "00 EXR Copy", "on": False, "tracks": "BG",
         "path": "{projectroot}/SCENES/{shot}/FOOTAGE/{shot}_{track}/{filename}",
         "range": "auto", "handles": 0},
        {"id": "denoise", "name": "01 Denoise", "on": False, "tracks": "BG",
         "path": "{projectroot}/SCENES/{shot}/FOOTAGE/{shot}_{track}_denoise/{filename}",
         "range": "auto", "handles": 0,
         "template": "{projectroot}/NK/denoise_vorlage.nk"},
        {"id": "nuke", "name": "02 Nuke Script", "on": False, "tracks": "",
         "path": "{projectroot}/SCENES/{shot}/NK/{shot}_comp_{version}.nk",
         "write": "{projectroot}/SCENES/{shot}/OUT/{shot}_{version}/{shot}_{version}_####.exr",
         "nkversion": "v01", "hidden_except": "", "shotsetup": True},
        {"id": "render", "name": "03 Nuke Script Render", "on": False, "tracks": "",
         "path": "{projectroot}/SCENES/{shot}/NK/{shot}_comp_{version}.nk", "nkversion": "v01",
         "latest": False},
        {"id": "review", "name": "04 Review MOV", "on": False, "tracks": "VFX",
         "path": "{projectroot}/OUT/{DD}-{MM}-{YYYY}_VFX-review/{clip}.mov",
         "resolution": "UHD"},
        {"id": "edit", "name": "04b Edit MOV", "on": False, "tracks": "VFX",
         "path": "{projectroot}/OUT/{DD}-{MM}-{YYYY}_VFX-edit/{clip}.mov",
         "codec": "DNxHD", "resolution": "UHD"},
        {"id": "delivery", "name": "05 EXR Delivery", "on": False, "tracks": "VFX",
         "path": "{projectroot}/OUT/{DD}-{MM}-{YYYY}_delivery/{clip}/{filename}",
         "range": "full", "handles": 0},
        {"id": "thumbs", "name": "06 JPG Thumbnails", "on": False, "tracks": "BG",
         "path": "{projectroot}/IN/thumbnails/{shot}.jpg", "size": 480},
    ],
}

PRESET_IDS = [p["id"] for p in DEFAULT_SETTINGS["presets"]]
RANGES = [("auto", "Cut + source handles"), ("cut", "Cut only"), ("full", "Whole file")]
# "auto": alles, was die Quelle vor und nach dem Schnitt hat, hoechstens so viele Frames je Seite
# (Schutz bei langen Kamera-Originalen). Das Feld Handles gilt dann nicht.
AUTO_HANDLES_MAX = 48
CODECS = {"DNxHD": ("DNxHD 220x", "220x", "DNxHD"), "H.264": ("H.264", "H264")}
# DNxHD gibt es nur bis 1920x1080; in UHD wird daraus DNxHR HQX (10 Bit, wie 220x in HD).
CODECS_UHD = {"DNxHD": ("DNxHR HQX", "HQX", "DNxHR HQ", "DNxHR"), "H.264": ("H.264", "H264")}
# MOV-Aufloesung: (Schluessel, Breite, Hoehe, Anzeige). 16:9 wie bisher. Resolve skaliert aus der
# Quelle, ein 4K-MOV kommt also aus den vollen Plates und nicht aus einer HD-Timeline.
RESOLUTIONS = [("UHD", 3840, 2160, "4K UHD 3840x2160"), ("HD", 1920, 1080, "HD 1920x1080")]
# Review-MOV so, dass OpenReview nur umpackt statt neu zu kodieren (wie das Nuke-Studio-Preset in
# der OpenReview-README): H.264 High 4:2:0 8 Bit, kein Ton, Bitrate in kbit/s je Hoehe.
REVIEW_BITRATE = {2160: 80000, 1080: 30000}
OPENREVIEW_MAX_GOP = 48
GENERIC_DIRS = {"footage", "in", "out", "plates", "plate", "scenes", "exr", "dpx", "raw", "ocf", "vfx",
                "shots", "media", "renders", "render", "comp", "nk", "denoise", "bg", "fg"}
CAMERA_RE = re.compile(r"^[A-Z]\d{3}(C\d{3}|_C\d{3})", re.IGNORECASE)
TOKEN_RE = re.compile(r"\{([A-Za-z]+)\}")
HASH_RE = re.compile(r"(#+|%0?(\d*)d)")
NK_VERSION = "17.0 v2"


def settings_path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Blackmagic Design", "DaVinci Resolve", "Support", "VFX Tools",
                        "vfx_export_presets.json")


def project_key(project):
    """Dateiname fuer die Einstellungen eines Resolve-Projekts: Name plus ID (Namen koennen doppelt sein)."""
    try:
        name = project.GetName() or "Projekt"
    except Exception:
        name = "Projekt"
    try:
        uid = project.GetUniqueId() or ""
    except Exception:
        uid = ""
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_") or "Projekt"
    return safe + ("_" + re.sub(r"[^A-Za-z0-9]+", "", uid)[:12] if uid else "")


def project_settings_path(project):
    return os.path.join(os.path.dirname(settings_path()), "projects", project_key(project) + ".json")


def load_project_settings(project):
    """Einstellungen fuer ein Projekt: eigene, sonst die Standard-Einstellungen.
    Liefert (settings, 'projekt' oder 'standard')."""
    if project is not None:
        path = project_settings_path(project)
        if os.path.isfile(path):
            return load_settings(path), "projekt"
    return load_settings(), "standard"


def merge_settings(saved):
    """Gespeicherte Werte ueber die Voreinstellungen legen (neue Felder bleiben erhalten)."""
    out = _copy.deepcopy(DEFAULT_SETTINGS)
    if not isinstance(saved, dict):
        return out
    for k, v in saved.items():
        if k != "presets" and k in out:
            out[k] = v
    by_id = {p.get("id"): p for p in saved.get("presets", []) if isinstance(p, dict)}
    for p in out["presets"]:
        for k, v in by_id.get(p["id"], {}).items():
            if k in p and k != "name":  # Namen kommen immer aus dem Code (seit 15.12. Englisch)
                p[k] = v
    # Version 2 (15.12.2026): Copy und Denoise nehmen automatisch die Handles der Quelle
    if int(saved.get("version", 1) or 1) < 2:
        for p in out["presets"]:
            if p["id"] in ("copy", "denoise"):
                p["range"] = "auto"
    # Version 3 (15.12.2026): Rendern ist ein eigener Schritt (05 Nuke rendern), nicht mehr Teil von 02
    if int(saved.get("version", 1) or 1) < 3:
        nk = next(p for p in out["presets"] if p["id"] == "nuke")
        rp = next(p for p in out["presets"] if p["id"] == "render")
        if "render" not in by_id:
            rp["nkversion"] = nk.get("nkversion", "v01")
            rp["path"] = nk.get("path", rp["path"])
    out["version"] = DEFAULT_SETTINGS["version"]
    # 99 war das stille Qt-Maximum der alten Fenster-Version, kein echter Wert
    if out.get("start_frame") == 99:
        out["start_frame"] = DEFAULT_SETTINGS["start_frame"]
    for p in out["presets"]:
        if p["id"] == "thumbs" and p.get("size") == 99:
            p["size"] = 480
    return out


def load_settings(path=None):
    path = path or settings_path()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return merge_settings(json.load(fh))
    except Exception:
        return merge_settings(None)


def save_settings(settings, path=None):
    path = path or settings_path()
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(settings, fh, indent=2, ensure_ascii=False)
    return path


def preset(settings, pid):
    return next(p for p in settings["presets"] if p["id"] == pid)


# --------------------------------------------------------------------------------------
# Namen und Tokens (ohne Resolve, testbar)
# --------------------------------------------------------------------------------------

def clean_clip_name(name):
    """'JPT_0016_010_BG.[0986-1143].exr' -> 'JPT_0016_010_BG'."""
    n = strip_range(name or "").strip()
    base, ext = os.path.splitext(n)
    if ext.lower() in SEQ_EXTS + MOVIE_EXTS:
        n = base
    n = re.sub(r"[._-]?#+$|[._-]?%0?\d*d$", "", n)
    n = re.sub(r"\.\d{3,}$", "", n)
    return n.rstrip("._- ")


def is_camera_name(name):
    return bool(CAMERA_RE.match(name or ""))


def _strip_track_suffix(name, tracks):
    low = name.lower()
    for t in sorted((t for t in tracks if t), key=len, reverse=True):
        suf = "_" + t.lower()
        if low.endswith(suf) and len(name) > len(suf):
            return name[:-len(suf)]
    return name


def _strip_version(name):
    m = last_version_token(name)
    if not m:
        return name
    if m.end() >= len(name.rstrip("._- ")):
        return name[:m.start()].rstrip("._- ")
    return (name[:m.start()].rstrip("._-") + name[m.end():]).rstrip("._- ")


# Endungen, die Build Track und Denoise an Clip- und Spurnamen haengen (JPT_0001_010_BG_copy)
DERIVED_SUFFIXES = ["denoise", "copy", "delivery"]


def _strip_all_suffixes(name, tracks):
    """Spur- und Build-Track-Endungen abschneiden, bis nichts mehr passt (BG_copy, BG_denoise ...)."""
    keys = list(tracks or []) + DERIVED_SUFFIXES
    while True:
        s = _strip_track_suffix(name, keys)
        if s == name:
            return s
        name = s


def shot_for(clip, media_dir, tracks, scenes="SCENES"):
    """Shotname: aus dem Clipnamen; bei Kameranamen (A001C003) aus den Ordnern.
    Wie in Nuke Studio gehoeren alle Clips mit gleichem Shotnamen zu einem Shot, egal auf welcher Spur."""
    name = clip or ""
    if name and not is_camera_name(name):
        s = _strip_all_suffixes(_strip_version(name), tracks)
        if s:
            return s
    parts = os.path.normpath(media_dir or "").replace("\\", "/").split("/")
    low = [p.lower() for p in parts]
    if scenes.lower() in low:
        i = len(low) - 1 - low[::-1].index(scenes.lower())
        if i + 1 < len(parts) and parts[i + 1]:
            return parts[i + 1]
    for p in reversed(parts):
        if not p or p.endswith(":") or is_camera_name(p) or p.lower() in GENERIC_DIRS:
            continue
        if "_" in p and re.search(r"\d", p):
            return _strip_all_suffixes(_strip_version(p), tracks) or p
    return name or "shot"


def project_root(media_dir, override="", scenes="SCENES"):
    if override:
        return override
    parts = os.path.normpath(media_dir or "").replace("\\", "/").split("/")
    low = [p.lower() for p in parts]
    if scenes.lower() in low:
        i = len(low) - 1 - low[::-1].index(scenes.lower())
        root = "/".join(parts[:i])
        return root + "/" if root.endswith(":") else root
    return None


def filename_token(media):
    """{filename} wie Nuke Studio: Sequenz mit %04d."""
    if media is None:
        return ""
    if not media.is_sequence:
        return media.filename
    tok = "%0{}d".format(media.pad) if media.pad > 1 else "%d"
    return media.prefix + tok + media.ext


def fill_tokens(template, ctx):
    """Tokens ersetzen. Unbekannte Tokens bleiben stehen und werden gemeldet."""
    missing = []

    def rep(m):
        key = m.group(1)
        if key in ctx and ctx[key] is not None and ctx[key] != "":
            return str(ctx[key])
        missing.append(key)
        return m.group(0)

    out = TOKEN_RE.sub(rep, template or "")
    out = out.replace("\\", "/")
    out = re.sub(r"(?<!^)/{2,}", "/", out)
    return out, missing


def context_for(clip, today=None, version_override=None):
    today = today or datetime.datetime.now()
    media = clip.get("media")
    fname = filename_token(media)
    base, ext = os.path.splitext(fname)
    if media is not None and media.is_sequence:
        base = media.prefix.rstrip("._- ")
    ver = version_override or clip.get("version") or "v01"
    return {
        "projectroot": clip.get("root"), "shot": clip.get("shot"), "track": clip.get("track"),
        "clip": clip.get("clip"), "filename": fname, "filebase": base, "ext": ext.lstrip("."),
        "version": ver, "DD": today.strftime("%d"), "MM": today.strftime("%m"),
        "YYYY": today.strftime("%Y"), "YY": today.strftime("%y"),
        "hh": today.strftime("%H"), "mm": today.strftime("%M"),
    }


def frame_file(pattern, frame):
    """'.../name.%04d.exr' oder '.../name_####.exr' -> Datei fuer frame."""
    def rep(m):
        if m.group(1).startswith("#"):
            return str(frame).zfill(len(m.group(1)))
        width = int(m.group(2) or 0)
        return str(frame).zfill(width)
    return HASH_RE.sub(rep, pattern, count=1)


def is_pattern(path):
    return bool(HASH_RE.search(os.path.basename(path)))


def source_range(clip, mode, handles):
    """Frames der Quelle: Schnitt plus Handles oder ganze Datei."""
    media = clip["media"]
    if media is None or not media.is_sequence:
        return None
    if mode == "full":
        return media.first, media.last
    if mode == "auto":
        handles = AUTO_HANDLES_MAX
    first = media.first + int(clip["left"]) - int(handles)
    last = media.first + int(clip["left"]) + int(clip["duration"]) - 1 + int(handles)
    return max(first, media.first), min(last, media.last)


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def is_movie(media):
    return media is not None and not media.is_sequence and media.ext.lower() in MOVIE_EXTS


def movie_range(clip, mode):
    """Movie files (long ref QuickTime): frames in Nuke numbering (1 = first frame of the file),
    cut plus the handles the file has (auto), the cut only, or the whole file."""
    n = int(clip.get("frames") or 0)
    cut_in = int(clip["left"]) + 1
    cut_out = cut_in + int(clip["duration"]) - 1
    if mode == "full" and n:
        return 1, n
    if mode == "auto":
        head = min(AUTO_HANDLES_MAX, cut_in - 1)
        tail = min(AUTO_HANDLES_MAX, n - cut_out) if n else 0
        return cut_in - head, cut_out + max(tail, 0)
    return cut_in, cut_out


def movie_piece_target(target, clip):
    """A movie source is not copied whole: its piece goes to <folder>/<shot>_<track>.mov (ProRes Proxy)."""
    name = "{}_{}.mov".format(clip.get("shot") or "shot", clip.get("track") or "track")
    return os.path.join(os.path.dirname(target), name).replace("\\", "/")


def split_tracks(text):
    return [t.strip() for t in re.split(r"[,;]", text or "") if t.strip()]


def track_matches(track, text):
    wanted = [t.lower() for t in split_tracks(text)]
    return not wanted or (track or "").lower() in wanted


# --------------------------------------------------------------------------------------
# Planung: was geht wohin (ohne Resolve, testbar)
# --------------------------------------------------------------------------------------

class Task(object):
    def __init__(self, kind, clip, target, **extra):
        self.kind, self.clip, self.target = kind, clip, target
        self.extra = extra
        self.problem = extra.pop("problem", None)

    def row(self):
        c = self.clip or {}
        return [self.kind, c.get("clip", ""), c.get("track", ""), c.get("shot", ""),
                self.problem or self.target]


KIND_LABEL = {"copy": "EXR Copy", "denoise": "Denoise", "nuke": "Nuke Script", "review": "Review MOV",
              "edit": "Edit MOV",
              "delivery": "EXR Delivery", "thumbs": "Thumbnail",
              "render": "Nuke Render"}


def _target(template, clip, version=None):
    path, missing = fill_tokens(template, context_for(clip, version_override=version))
    problem = None
    if missing:
        problem = "token without value: " + ", ".join("{" + m + "}" for m in missing)
    return path, problem


def plan(clips, settings, exists=os.path.exists):
    """Aufgaben fuer alle eingeschalteten Presets."""
    tasks = []
    on = {p["id"]: p for p in settings["presets"] if p.get("on")}
    for pid in ("copy", "denoise", "delivery"):
        if pid not in on:
            continue
        p = on[pid]
        for c in clips:
            if not track_matches(c["track"], p.get("tracks")):
                continue
            target, problem = _target(p["path"], c)
            if c["media"] is None:
                problem = problem or "no file found on disk"
            rng = source_range(c, p.get("range", "cut"), 0) if c["media"] else None
            extra = {"range": rng}
            if pid == "copy" and is_movie(c["media"]):
                target = movie_piece_target(target, c)
                extra = {"range": movie_range(c, p.get("range", "cut")), "piece": True}
                if os.path.normcase(os.path.normpath(target)) == os.path.normcase(os.path.normpath(c["media"].pattern())):
                    problem = problem or "already the rendered piece"
            if pid == "denoise":
                tpl, prob2 = _target(p.get("template", ""), c)
                extra["template"] = tpl
                if not problem and not prob2 and not exists(tpl):
                    problem = "denoise template missing: " + tpl
                problem = problem or prob2
                if c["media"] is not None and not c["media"].is_sequence:
                    problem = problem or "denoise only works on image sequences, not on " + c["media"].ext
                folder = os.path.dirname(target)
                if not problem and exists(folder) and any(m.is_sequence for m in scan_dir(folder)):
                    problem = "denoise already exists, not overwritten: " + folder
                    extra["exists"] = True
            tasks.append(Task(KIND_LABEL[pid], c, target, problem=problem, pid=pid, **extra))
    if "nuke" in on:
        tasks += plan_nuke(clips, settings, on, exists)
    if "render" in on:
        tasks += plan_render(clips, settings, on["render"], exists)
    for pid in ("review", "edit", "thumbs"):
        if pid not in on:
            continue
        p = on[pid]
        seen = set()
        for c in clips:
            if not track_matches(c["track"], p.get("tracks")):
                continue
            target, problem = _target(p["path"], c)
            if target in seen:
                if pid == "thumbs":
                    continue
                problem = problem or "same file name as another clip, would overwrite it"
            seen.add(target)
            tasks.append(Task(KIND_LABEL[pid], c, target, problem=problem, pid=pid))
    return tasks


def _overlaps(a, b):
    return a["start"] < b["end"] and b["start"] < a["end"]


def read_source(c, settings, on, exists):
    """Pfad und Framebereich fuer den Read einer Spur im Nuke-Skript.
    Wie Nuke Studio: zeigt auf die Ausgabe von EXR Copy/Denoise, wenn die in diesem Export
    mitlaeuft oder schon auf der Platte liegt, sonst auf die Originaldatei."""
    media = c["media"]
    track = c["track"] or ""
    cands = []
    if track.lower().endswith("_denoise"):
        base = dict(c, track=track[:-len("_denoise")])
        p = preset(settings, "denoise")
        cands.append(("denoise", base, p))
    cands.append(("copy", c, preset(settings, "copy")))
    if is_movie(media):
        # long ref movie: the ProRes piece from EXR Copy, if it runs along or exists
        p = preset(settings, "copy")
        target, missing = fill_tokens(p["path"], context_for(c))
        if not missing:
            piece = movie_piece_target(target, c)
            if (("copy" in on and track_matches(c["track"], p.get("tracks"))) or exists(piece)) \
                    and os.path.normcase(os.path.normpath(piece)) != os.path.normcase(os.path.normpath(media.pattern())):
                a, b = movie_range(c, p.get("range", "cut"))
                return piece, (1, b - a + 1), a - 1
        n = int(c.get("frames") or 0)
        return media.pattern().replace("\\", "/"), ((1, n) if n else None), 0
    for pid, cc, p in cands:
        target, missing = fill_tokens(p["path"], context_for(cc))
        if missing:
            continue
        running = pid in on and track_matches(cc["track"], p.get("tracks"))
        folder = os.path.dirname(target)
        if running:
            rng = source_range(c, p.get("range", "cut"), 0)
            return target, rng, 0
        if exists(folder):
            found = [m for m in scan_dir(folder) if m.is_sequence]
            if found:
                m = found[0]
                rng = (m.first, m.last)
                want = source_range(c, p.get("range", "cut"), 0) if media is not None else None
                # Liegt das Gefundene innerhalb dessen, was die Kopie liefern soll, laeuft sie evtl. noch
                # im Hintergrund: dann den vollen Bereich nehmen statt halb kopierter Frames.
                if want and want[0] <= m.first and m.last <= want[1]:
                    rng = tuple(want)
                return filename_pattern(m), rng, 0
    if media is None:
        return None, None, 0
    if media.is_sequence:
        return filename_pattern(media), (media.first, media.last), 0
    return media.pattern().replace("\\", "/"), None, 0


def filename_pattern(media):
    return (os.path.join(media.dir, filename_token(media))).replace("\\", "/")


def render_preset_as_nuke(settings, rp):
    """02-Preset mit Pfad, Version und Spuren aus 05 (Write-Vorlage bleibt die aus 02)."""
    return dict(preset(settings, "nuke"), path=rp.get("path", ""), nkversion=rp.get("nkversion") or "v01",
                tracks=rp.get("tracks", ""))


VERSION_MARK = "\x00VER\x00"


def latest_version(template, clip):
    """Highest existing {version} (v00, v01 ...) for this shot, or None."""
    pattern, missing = fill_tokens(template, context_for(clip, version_override=VERSION_MARK))
    if missing or VERSION_MARK not in pattern:
        return None
    rx = re.compile("^" + re.escape(pattern.replace("\\", "/")).replace(re.escape(VERSION_MARK), r"(v\d+)") + "$",
                    re.I)
    best = None
    for path in glob.glob(pattern.replace(VERSION_MARK, "v*")):
        m = rx.match(path.replace("\\", "/"))
        if m and len(set(g.lower() for g in m.groups())) == 1:
            num = int(m.group(1)[1:])
            if best is None or num > best[0]:
                best = (num, m.group(1))
    return best[1] if best else None


def plan_render(clips, settings, rp, exists):
    """03 Nuke Script Render: render the existing .nk of the chosen shots in the background (Write_exr).
    latest: per shot the highest existing version instead of the fixed one."""
    tasks = []
    pn = render_preset_as_nuke(settings, rp)
    for t in plan_nuke(clips, settings, {"nuke": pn}, exists):
        target, write, ver = t.target, t.extra.get("write"), t.extra.get("version")
        problem = None if t.extra.get("exists") else (t.problem or "Nuke script missing: " + t.target)
        if rp.get("latest"):
            found = latest_version(pn["path"], t.clip)
            if found:
                ver = found
                target, p1 = _target(pn["path"], t.clip, ver)
                write, p2 = _target(pn.get("write", ""), t.clip, ver)
                problem = p1 or p2
            else:
                problem = t.problem if t.problem and "already exists" not in t.problem else \
                    "no Nuke script found for " + t.clip["shot"]
        tasks.append(Task(KIND_LABEL["render"], t.clip, target, problem=problem, pid="render",
                          write=write, version=ver))
    return tasks


def denoise_reads(group, settings, on, exists, running=()):
    """Denoise-Reads, auch wenn die _denoise-Spur (noch) nicht in der Timeline liegt:
    wenn Denoise in diesem Lauf mitlaeuft oder der Denoise-Ordner schon existiert."""
    p = preset(settings, "denoise")
    have = {(c.get("track") or "").lower() for c in group}
    extra = []
    for c in group:
        track = c.get("track") or ""
        if track.lower().endswith("_denoise") or (track + "_denoise").lower() in have:
            continue
        if not track_matches(track, p.get("tracks")) or c.get("media") is None or not c["media"].is_sequence:
            continue
        target, missing = fill_tokens(p["path"], context_for(c))
        if missing:
            continue
        if ("denoise" in on and any(c is r for r in running)) or exists(os.path.dirname(target)):
            extra.append(dict(c, track=track + "_denoise", track_index=c["track_index"] - 0.5,
                              item=None, items=None))
            have.add((track + "_denoise").lower())
    return extra


def plan_nuke(clips, settings, on, exists):
    p = on["nuke"]
    tasks = []
    done_shots = set()
    masters = [c for c in clips if track_matches(c["track"], p.get("tracks"))]
    masters.sort(key=lambda c: (c["start"], -c["track_index"]))
    allclips = settings.get("_all_clips") or clips
    for m in masters:
        if m["shot"] in done_shots:
            continue
        done_shots.add(m["shot"])
        ver = p.get("nkversion") or "v01"
        target, problem = _target(p["path"], m, ver)
        write, prob2 = _target(p.get("write", ""), m, ver)
        problem = problem or prob2
        exists_already = False
        if not problem and exists(target):
            problem = "already exists, not overwritten: " + target
            exists_already = True
        group = [c for c in allclips if c["shot"] == m["shot"] and _overlaps(c, m)]
        if m not in group:
            group.append(m)
        group += denoise_reads(group, settings, on, exists, clips)
        group.sort(key=lambda c: -c["track_index"])
        reads = []
        for c in group:
            path, rng, shift = read_source(c, settings, on, exists)
            reads.append({"clip": c, "path": path, "range": rng, "shift": shift})
        tasks.append(Task(KIND_LABEL["nuke"], m, target, problem=problem, pid="nuke",
                          write=write, reads=reads, version=ver, exists=exists_already))
    return tasks


# --------------------------------------------------------------------------------------
# Nuke-Skript schreiben (Aufbau wie Nuke Studio, ohne Backdrops unter den Reads)
# --------------------------------------------------------------------------------------

ROOT_TEMPLATE = """Root {{
 inputs 0
 name {name}
 frame {first}
 first_frame {first}
 last_frame {last}
 lock_range true
 format "{w} {h} 0 0 {w} {h} 1 "
 fps {fps}
 proxy_type scale
 colorManagement OCIO
 OCIO_config fn-nuke_studio-config-v3.0.0_aces-v2.0_ocio-v2.4
 defaultViewerLUT "OCIO LUTs"
 workingSpaceLUT scene_linear
 monitorLut "ACES 2.0 - SDR 100 nits (Rec.709) (sRGB - Display)"
 monitorOutLUT "ACES 2.0 - SDR 100 nits (Rec.709) (sRGB - Display)"
 int8Lut data
 int16Lut texture_paint
 logLut compositing_log
 floatLut aces_interchange
 addUserKnob {{20 studio l Studio}}
 addUserKnob {{1 timeline_write_node l "Timeline Write Node" t "The name of the Write node which should be used when showing the comp on the timeline."}}
 timeline_write_node Write_exr
}}
"""

HIDDEN_OUT = r"""NoOp {{
 name {track}_HiddenOUT
 onCreate "if nuke.GUI:\n    try:\n        import HiddenThings; HiddenThings.HOonCreate()\n    except:\n        pass"
 knobChanged HiddenThings.HOKnobChanged()
 autolabel "'<center><b>' + nuke.thisNode().name().split('_HiddenOUT')\[0] + '</b>' + (('<p style=\"color:rgb(128,128,128);\">HiddenOUT' + ' COPY' + nuke.thisNode().name().split('_HiddenOUT')\[-1] + '</p>') if nuke.thisNode().name().split('_HiddenOUT')\[-1] != '' else ('<p style=\"color:rgb(128,128,128);\">HiddenOUT</p>'))"
 tile_color 0x3030301
 note_font_size 15
 note_font_color 0xff005f01
 xpos {x}
 ypos {y}
 addUserKnob {{20 hiddenOUT l HiddenOUT}}
 addUserKnob {{22 btn_createHI l "<b>Create HiddenIN" -STARTLINE T HiddenThings.HOCreateHI()}}
 addUserKnob {{22 btn_rename l Rename -STARTLINE T HiddenThings.HORename()}}
 addUserKnob {{26 divider l "" +STARTLINE}}
 addUserKnob {{22 btn_selectAll l "Select all linked HiddenINs" -STARTLINE T HiddenThings.HOSelectAll()}}
 addUserKnob {{26 version l "" +STARTLINE T "\nHiddenThings v1.01\nMay 10 2021\n"}}
 addUserKnob {{20 fixCopy l "Fix Copy"}}
 addUserKnob {{22 btn_fixCopy l "Fix Copy" -STARTLINE T HiddenThings.HOFixCopy()}}
 addUserKnob {{20 internal l Internal +INVISIBLE}}
 addUserKnob {{1 nameBak l "Name Backup" +INVISIBLE}}
 nameBak {track}
}}
"""


def _q(text):
    """Wert fuer .nk: in Anfuehrungszeichen, wenn noetig."""
    text = str(text)
    if re.search(r"[\s{}\[\]\"\\$;]", text):
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("[", "\\[") + '"'
    return text


def nuke_script(task, settings, fps=24):
    """Text der .nk wie Mins v00 aus Nuke Studio (ohne Backdrops ausser _Render)."""
    m = task.clip
    start = int(settings.get("start_frame", 1001))
    first, last = start, start + int(m["duration"]) - 1
    w, h = m.get("resolution") or (1920, 1080)
    fps_s = ("%g" % float(fps))
    out = ["#! C:/Program Files/Nuke17.0v2/nuke-17.0.2.dll -nx", "version " + NK_VERSION]
    out.append(ROOT_TEMPLATE.format(name=_q(task.target), first=first, last=last, w=w, h=h, fps=fps_s))
    # every track gets a HiddenOUT, except the tracks listed in "HiddenOUT except" (e.g. REF)
    no_hidden = [t.lower() for t in split_tracks(preset(settings, "nuke").get("hidden_except"))]
    n = len(task.extra["reads"])
    x0 = 140
    last_x = x0 + 410 * (n - 1)
    out.append("BackdropNode {{\n inputs 0\n name BackdropNode_Render\n tile_color 0xa04040ff\n"
               " label \"<center>{shot}_Render\"\n note_font_size 42\n xpos {x}\n ypos 788\n"
               " bdwidth 381\n bdheight 349\n z_order 1\n}}\n".format(shot=m["shot"], x=last_x - 150))
    tc_frame = start
    master_tc = None
    for i, r in enumerate(task.extra["reads"]):
        c = r["clip"]
        x = x0 + 410 * i
        rfirst, rlast = r["range"] if r["range"] else (1, 1)
        # Bild der Quelle beim Schnitt-Anfang des Shots
        # movies count from frame 1 in Nuke; shift = frames the rendered piece drops at its head
        base = c["media"].first if c["media"] and c["media"].is_sequence else 1
        src_in = base + int(c["left"]) - int(r.get("shift") or 0) + int(m["start"] - c["start"])
        start_at = start - (src_in - rfirst)
        if c is m or master_tc is None:
            tc_frame = start_at
            master_tc = c.get("start_tc")
        cw, ch = c.get("resolution") or (w, h)
        lines = ["Read {", " inputs 0"]
        if r["path"] and r["path"].lower().endswith(".exr"):
            lines.append(" file_type exr")
        lines += [" file " + _q(r["path"] or ""),
                  ' format "{} {} 0 0 {} {} 1 "'.format(cw, ch, cw, ch)]
        if r["range"]:
            lines += [" first {}".format(rfirst), " before black", " last {}".format(rlast), " after black",
                      ' frame_mode "start at"', " frame {}".format(start_at),
                      " origfirst {}".format(rfirst), " origlast {}".format(rlast), " origset true"]
        lines += [" auto_alpha true", " name Read{}".format(n - i), " tile_color 0x8498a0ff",
                  " xpos {}".format(x), " ypos 236", "}"]
        out.append("\n".join(lines))
        out.append("ModifyMetaData {{\n metadata {{\n  {{set hiero/shot {shot}}}\n  {{set hiero/track {track}}}\n"
                   "  {{set hiero/clip {clip}}}\n }}\n name ModifyMetaData{i}\n xpos {x}\n ypos 346\n}}".format(
                       shot=_q(m["shot"]), track=_q(c["track"]), clip=_q(c["clip"]), i=i + 1, x=x))
        y = 386
        if (c["track"] or "").lower() not in no_hidden:
            out.append(HIDDEN_OUT.format(track=node_name(c["track"]), x=x, y=y).rstrip("\n"))
            y += 40
        if r["range"]:
            out.append("TimeClip {{\n time \"\"\n first {f}\n last {l}\n frame_mode \"start at\"\n frame {f}\n"
                       " origfirst {of}\n origlast {ol}\n origset true\n mask_metadata true\n name TimeClip{i}\n"
                       " label \"Set frame range to \\[knob first] - \\[knob last]\"\n xpos {x}\n ypos {y}\n}}".format(
                           f=first, l=last, of=rfirst, ol=rlast, i=i + 1, x=x, y=y))
    tc = master_tc or "00:00:00:00"
    out.append("AddTimeCode {{\n startcode {tc}\n metafps false\n frame {f}\n useFrame true\n name AddTimeCode1\n"
               " xpos {x}\n ypos 932\n}}".format(tc=tc, f=tc_frame, x=last_x))
    out.append("ModifyMetaData {{\n metadata {{\n  {{set input/frame_rate {fps}}}\n }}\n name ModifyMetaData{i}\n"
               " xpos {x}\n ypos 972\n}}".format(fps=float(fps), i=n + 1, x=last_x))
    out.append("Write {{\n file {f}\n file_type exr\n compression DWAA\n dw_compression_level 150\n first_part rgba\n"
               " colorspace ACES2065-1\n create_directories true\n first {a}\n last {b}\n ocioColorspace scene_linear\n"
               " display \"sRGB - Display\"\n view \"ACES 2.0 - SDR 100 nits (Rec.709)\"\n name Write_exr\n"
               " xpos {x}\n ypos 1012\n}}".format(f=_q(task.extra["write"]), a=first, b=last, x=last_x))
    out.append("Viewer {{\n frame {a}\n frame_range {a}-{b}\n viewerProcess \"ACES 2.0 - SDR 100 nits (Rec.709) "
               "(sRGB - Display)\"\n name Viewer1\n xpos {x}\n ypos 1076\n}}".format(a=first, b=last, x=last_x))
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------------------
# Hintergrund: Batchdatei mit Kopien und Nuke-Laeufen
# --------------------------------------------------------------------------------------

NUKE_RUNNER = r'''# -*- coding: utf-8 -*-
# Von "VFX Export" erzeugt. Laeuft in Nuke im Terminalmodus: Nuke.exe -t -i runner.py jobs.json (-i: normale Lizenz statt Render-Lizenz)
import json, os, sys, traceback
import nuke

with open(sys.argv[1], "r", encoding="utf-8") as fh:
    cfg = json.load(fh)
import re
import __main__


def _add_path(p):
    if os.path.isdir(p):
        nuke.pluginAddPath(p)
        if p not in sys.path:
            sys.path.append(p)


for p in cfg.get("plugin_paths", []):
    _add_path(p)
# Wie Nuke mit GUI: alle Pfade, die init.py und menu.py aus nuke_Min eintragen (relativ zu nuke_Min)
_nd = cfg.get("nuke_dir") or ""
for _f in ("init.py", "menu.py"):
    try:
        with open(os.path.join(_nd, _f), "r", encoding="utf-8", errors="replace") as fh:
            for m in re.finditer(r"^\s*nuke\.pluginAddPath\(\s*['\"]([^'\"]+)['\"]", fh.read(), re.M):
                _add_path(os.path.normpath(os.path.join(_nd, m.group(1))))
    except Exception:
        pass
# Knob-Skripte (z.B. btn_reconAll in HiddenIN) laufen im Namensraum von __main__. Im GUI-Nuke
# importiert menu.py diese Module dort, im Terminalmodus nicht, also hier nachholen.
for _mod in cfg.get("main_modules", []):
    try:
        setattr(__main__, _mod, __import__(_mod))
    except Exception as exc:
        print("module %s not loaded: %s" % (_mod, exc))

_toNode = nuke.toNode


class _Knob(object):
    def setValue(self, *a):
        return True

    def value(self):
        return False


class _Prefs(object):
    def knob(self, name):
        return _Knob()

    def __getitem__(self, name):
        return _Knob()


def _safe_toNode(name):
    n = _toNode(name)
    if n is None and name == "preferences":
        return _Prefs()
    return n


nuke.toNode = _safe_toNode
fails = 0


def denoise(job):
    nuke.scriptClear()
    nuke.scriptOpen(job["template"])
    reads = [n for n in nuke.allNodes("Read")]
    writes = [n for n in nuke.allNodes("Write")]
    if len(reads) != 1 or len(writes) != 1:
        raise RuntimeError("template needs exactly one Read and one Write (found: %d/%d)"
                           % (len(reads), len(writes)))
    r, w = reads[0], writes[0]
    a, b = job["first"], job["last"]
    r["file"].fromUserText("%s %d-%d" % (job["src"], a, b))
    w["file"].setValue(job["dst"])
    w["create_directories"].setValue(True)
    for tc in nuke.allNodes("AddTimeCode"):
        if job.get("tc"):
            tc["startcode"].setValue(job["tc"])
            tc["frame"].setValue(job["tc_frame"])
    nuke.root()["first_frame"].setValue(a)
    nuke.root()["last_frame"].setValue(b)
    nk = os.path.splitext(job["dst"].replace("%04d", "").replace("####", ""))[0].rstrip("._-") + ".nk"
    nk_dir = os.path.dirname(nk)
    if not os.path.isdir(nk_dir):
        os.makedirs(nk_dir)
    nuke.scriptSaveAs(nk, overwrite=1)
    nuke.execute(w, a, b)


def shotsetup(job):
    nuke.scriptClear()
    nuke.scriptOpen(job["nk"])
    import ShotSetup
    ShotSetup.cleanup_and_move()
    if nuke.toNode("DasGrain1") is None:
        raise RuntimeError("ShotSetup did not insert SETUP_FRW_04.nk, script left unchanged")
    # scriptSave() speichert im Terminalmodus nicht zuverlaessig, deshalb ausdruecklich unter dem Pfad
    nuke.scriptSaveAs(job["nk"], overwrite=1)
    with open(job["nk"], "r", encoding="utf-8", errors="replace") as fh:
        if "DasGrain1" not in fh.read():
            raise RuntimeError("saved script contains no DasGrain1")


def render(job):
    nuke.scriptClear()
    nuke.scriptOpen(job["nk"])
    w = nuke.toNode(job.get("write") or "Write_exr")
    if w is None:
        raise RuntimeError("no Write node %s in the script" % job.get("write"))
    a = int(nuke.root()["first_frame"].value())
    b = int(nuke.root()["last_frame"].value())
    try:
        w["create_directories"].setValue(True)
    except Exception:
        pass
    d = os.path.dirname(w["file"].evaluate(a) or "")
    if d and not os.path.isdir(d):
        os.makedirs(d)
    print("    rendering %s %d-%d" % (w["file"].value(), a, b))
    nuke.execute(w, a, b)


def movpiece(job):
    """Piece of a long movie (ref) as ProRes 422 Proxy, frame accurate, timecode kept, no color change."""
    nuke.scriptClear()
    r = nuke.nodes.Read(file=job["src"])
    n = int(job["frames"])
    # In -t mode a new Read does not know the length of a movie: set it, otherwise every frame is frame 1
    for k, v in (("first", 1), ("last", n), ("origfirst", 1), ("origlast", n), ("origset", True), ("raw", True)):
        r[k].setValue(v)
    if job.get("fps"):
        nuke.root()["fps"].setValue(job["fps"])
    d = os.path.dirname(job["dst"])
    if d and not os.path.isdir(d):
        os.makedirs(d)
    w = nuke.nodes.Write(file=job["dst"])
    w["file_type"].setValue("mov")
    w["mov64_codec"].setValue("appr")
    w["mov_prores_codec_profile"].setValue("ProRes 4:2:2 Proxy 10-bit")
    w["raw"].setValue(True)
    if job.get("fps"):
        w["mov64_fps"].setValue(job["fps"])
    w.setInput(0, r)
    print("    rendering %s %d-%d" % (job["dst"], job["first"], job["last"]))
    nuke.execute(w, int(job["first"]), int(job["last"]))


RUNNERS = {"denoise": lambda j: denoise(j), "shotsetup": lambda j: shotsetup(j), "render": lambda j: render(j),
           "movpiece": lambda j: movpiece(j)}

for job in cfg["jobs"]:
    print("")
    print("=== %s: %s" % (job["type"], job.get("label", "")))
    try:
        RUNNERS[job["type"]](job)
        print("    done")
    except Exception:
        fails += 1
        traceback.print_exc()
        print("    ERROR in %s" % job.get("label", ""))
print("")
print("Nuke jobs finished, errors: %d" % fails)
'''


# Module, die Mins menu.py in Nuke importiert und auf die Knob-Skripte im Setup zugreifen
NUKE_MAIN_MODULES = ("nukescripts", "HiddenThings", "ShotSetup", "dcSwitch", "readwrite", "alignNodes", "outputsRGB")


def find_nuke(settings):
    exe = settings.get("nuke_exe") or ""
    if exe:
        return exe
    found = sorted(glob.glob(r"C:\Program Files\Nuke17*\Nuke17*.exe"))
    return found[-1] if found else r"C:\Program Files\Nuke17.0v2\Nuke17.0.exe"


def win(path):
    return path.replace("/", "\\") if os.name == "nt" else path


def copy_lines(task, label):
    """Batchzeilen fuer EXR Copy / Delivery."""
    c = task.clip
    media = c["media"]
    target = task.target
    dest_dir = os.path.dirname(target)
    lines = ["echo {} {}".format(label, c["clip"]), 'if not exist "{0}" mkdir "{0}"'.format(win(dest_dir))]
    if not media.is_sequence:
        lines.append('copy /Y "{}" "{}" >nul'.format(win(media.pattern()), win(target)))
        return lines, 1
    first, last = task.extra["range"]
    have = set(media.frames)
    frames = [f for f in range(first, last + 1) if f in have]
    same_names = os.path.basename(target) == filename_token(media)
    if same_names:
        names = [os.path.basename(media.frame_path(f)) for f in frames]
        for i in range(0, len(names), 40):
            chunk = " ".join('"{}"'.format(n) for n in names[i:i + 40])
            lines.append('robocopy "{}" "{}" {} /NJH /NJS /NDL /NP /MT:8 /R:1 /W:1 >nul'.format(
                win(media.dir), win(dest_dir), chunk))
    else:
        for f in frames:
            lines.append('copy /Y "{}" "{}" >nul'.format(win(media.frame_path(f)), win(frame_file(target, f))))
    return lines, len(frames)


def write_batch(tasks, settings, workdir):
    """Batchdatei: erst kopieren, dann Denoise, dann ShotSetup. Gibt (bat, jobs) zurueck."""
    lines = ["@echo off", "chcp 65001 >nul", "title VFX Export", "echo VFX Export", "echo."]
    jobs = []
    for t in tasks:
        if t.problem:
            continue
        if t.extra.get("pid") in ("copy", "delivery") and not t.extra.get("piece"):
            ls, _n = copy_lines(t, t.kind)
            lines += ls
    for t in tasks:
        # movie source (long ref): render the piece as ProRes Proxy instead of copying the whole file
        if t.problem or not t.extra.get("piece"):
            continue
        a, b = t.extra["range"]
        jobs.append({"type": "movpiece", "label": "{} {}".format(t.clip["clip"], t.clip["track"]),
                     "src": t.clip["media"].pattern().replace("\\", "/"), "dst": t.target, "first": a, "last": b,
                     "frames": int(t.clip.get("frames") or b), "fps": float(t.clip.get("fps") or 0)})
    for t in tasks:
        if t.problem or t.extra.get("pid") != "denoise":
            continue
        a, b = t.extra["range"]
        jobs.append({"type": "denoise", "label": "{} {}".format(t.clip["clip"], t.clip["track"]),
                     "template": t.extra["template"], "src": filename_pattern(t.clip["media"]),
                     "dst": t.target, "first": a, "last": b,
                     "tc": t.clip.get("start_tc") or "", "tc_frame": t.clip["media"].first})
    for t in tasks:
        if t.problem or t.extra.get("pid") != "nuke" or not preset(settings, "nuke").get("shotsetup"):
            continue
        jobs.append({"type": "shotsetup", "label": os.path.basename(t.target), "nk": t.target})
    for t in tasks:
        # 05 Nuke rendern: eigener Schritt, nur vorhandene Skripte
        if t.problem or t.extra.get("pid") != "render":
            continue
        jobs.append({"type": "render", "label": os.path.basename(t.target), "nk": t.target, "write": "Write_exr"})
    if jobs:
        nuke_dir = settings.get("nuke_dir") or ""
        cfg = {"plugin_paths": [p for p in (nuke_dir, os.path.join(nuke_dir, "Scripts")) if p],
               "nuke_dir": nuke_dir, "main_modules": list(NUKE_MAIN_MODULES), "jobs": jobs}
        job_file = os.path.join(workdir, "nuke_jobs.json")
        runner = os.path.join(workdir, "vfx_nuke_runner.py")
        with open(job_file, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2, ensure_ascii=False)
        with open(runner, "w", encoding="utf-8") as fh:
            fh.write(NUKE_RUNNER)
        lines += ["echo.", "echo Nuke in the background: {} jobs".format(len(jobs)),
                  '"{}" -t -i "{}" "{}"'.format(find_nuke(settings), runner, job_file)]
    lines += ["echo.", "echo Done.", "pause"]
    if len(lines) <= 8 and not jobs:
        return None, jobs
    bat = os.path.join(workdir, "vfx_export.bat")
    with open(bat, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write("\n".join(lines) + "\n")
    return bat, jobs


# --------------------------------------------------------------------------------------
# Resolve: Clips einsammeln und ausfuehren
# --------------------------------------------------------------------------------------

def _resolution(props):
    m = re.match(r"\s*(\d+)\s*x\s*(\d+)", props.get("Resolution") or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def merge_pieces(clips):
    """Zerschnittene Stuecke desselben Clips zu einem Shot zusammenfassen.

    Liegt ein Clip auf einer Spur in mehreren direkt aufeinander folgenden Stuecken
    (Blade-Schnitte ohne Luecke, Quelle laeuft durch), wird daraus ein Eintrag mit
    Anfang des ersten und Ende des letzten Stuecks. Sonst wuerde jedes Stueck als
    eigener Review-Job mit demselben Dateinamen gerendert und das letzte gewinnt.
    """
    def key(c):
        m = c.get("media")
        return (c.get("track_index"), c.get("clip"), getattr(m, "dir", None))

    out = []
    for c in sorted(clips, key=lambda c: (c.get("track_index", 0), c["start"])):
        prev = out[-1] if out else None
        if (prev is not None and key(prev) == key(c) and prev["end"] == c["start"]
                and int(c["left"]) == int(prev["left"]) + int(prev["duration"])):
            merged = dict(prev)
            merged["items"] = prev.get("items", [prev.get("item")]) + [c.get("item")]
            merged["end"] = c["end"]
            merged["duration"] = c["end"] - prev["start"]
            merged["pieces"] = prev.get("pieces", 1) + 1
            out[-1] = merged
        else:
            out.append(c)
    return out


def unify_shots(clips):
    """Layer clips named <shot>_<anything> (JPT_0001_010_L1, JPT_0001_010_smoke) join the shot
    JPT_0001_010 if another clip in the timeline has exactly that shot name."""
    shots = set(c["shot"] for c in clips if c.get("shot"))
    for c in clips:
        name = c.get("shot") or ""
        best = None
        for s in shots:
            if s != name and name.startswith(s) and name[len(s):len(s) + 1] in ("_", " ", "-", ".") \
                    and (best is None or len(s) > len(best)):
                best = s
        if best:
            c["shot"] = best
    return clips


def node_name(text):
    """Nuke node names: letters, digits and _ only (track 'Layer 1' -> 'Layer_1')."""
    return re.sub(r"\W", "_", str(text or "")).strip("_") or "track"


def collect_clips(session, settings, selected_only=None):
    """Alle Videoclips (markierte, sonst ganze Timeline) mit Shot, Spur, Media."""
    tl = session.timeline
    try:
        selected = [i for i in (tl.GetSelectedClips() or []) if session._is_video(i)]
    except Exception:
        selected = []
    all_items = session.items_for_scope("all")
    track_names = {}
    for t in range(1, (tl.GetTrackCount("video") or 0) + 1):
        try:
            track_names[t] = tl.GetTrackName("video", t) or "V{}".format(t)
        except Exception:
            track_names[t] = "V{}".format(t)
    names = list(track_names.values())

    def info(item):
        try:
            idx = int(item.GetTrackTypeAndIndex()[1])
        except Exception:
            idx = 1
        mpi = session.current_mpi(item)
        props = {}
        try:
            props = (mpi.GetClipProperty() or {}) if mpi else {}
        except Exception:
            props = {}
        media = session._media_of_item(mpi) if mpi else None
        clip = clean_clip_name(item.GetName())
        if media is not None and (not clip or clip == clean_clip_name(props.get("File Name") or "")):
            clip = display_name(media)
        mdir = media.dir if media else props.get("Clip Directory") or ""
        tok = last_version_token(clip) or (last_version_token(os.path.basename(mdir)) if mdir else None)
        start = int(item.GetStart())
        dur = int(round(item.GetDuration()))
        return {"item": item, "mpi": mpi, "clip": clip, "track": track_names.get(idx, "V{}".format(idx)),
                "track_index": idx, "start": start, "end": start + dur, "duration": dur,
                "left": int(round(item.GetLeftOffset() or 0)), "media": media,
                "shot": shot_for(clip, mdir, names),
                "root": project_root(mdir, settings.get("projectroot") or ""),
                "version": tok.group(0) if tok else None,
                "resolution": _resolution(props), "start_tc": props.get("Start TC"),
                "frames": _int(props.get("Frames")), "fps": _float(props.get("FPS"))}

    def uid(item):
        try:
            return item.GetUniqueId()
        except Exception:
            return id(item)

    raw = unify_shots([info(i) for i in all_items])
    by_uid = {uid(c["item"]): c for c in raw}
    all_clips = merge_pieces(raw)
    if selected:
        chosen = merge_pieces([by_uid.get(uid(i)) or info(i) for i in selected])
        return chosen, all_clips, "selected clips ({})".format(len(chosen))
    return all_clips, all_clips, "whole timeline ({} clips)".format(len(all_clips))


def mov_size(settings, pid):
    """(Breite, Hoehe) des MOVs aus der Einstellung des Presets."""
    key = preset(settings, pid).get("resolution", "UHD")
    for k, w, h, _label in RESOLUTIONS:
        if k == key:
            return w, h
    return RESOLUTIONS[0][1], RESOLUTIONS[0][2]


def _pick_codec(project, choice, uhd=False):
    codecs = project.GetRenderCodecs("mov") or {}
    for match in (CODECS_UHD if uhd else CODECS).get(choice, (choice,)):
        for desc, name in codecs.items():
            if match.lower() in (desc + " " + name).lower():
                return name
    raise RuntimeError("codec {} not found".format(choice))


# --------------------------------------------------------------------------------------
# Review MOV: Framenummer als Start-Timecode
# --------------------------------------------------------------------------------------
# Resolve schreibt die Timeline-Zeit (01:00:..) als Timecode ins MOV. OpenReview zaehlt ab 0,
# wenn der Timecode eine Uhrzeit ist, und ab der Framenummer, wenn er eine ist (1001 bei 25 fps
# = 00:00:40:01). Darum wird nach dem Rendern der erste Timecode-Wert im MOV ueberschrieben:
# vier Bytes in der Datei, kein neues Encodieren.

def _boxes(buf, start, end):
    """QuickTime-Atome zwischen start und end: (Typ, Anfang der Nutzdaten, Ende)."""
    pos = start
    while pos + 8 <= end:
        size, kind = struct.unpack_from(">I4s", buf, pos)
        head = 8
        if size == 1:
            size = struct.unpack_from(">Q", buf, pos + 8)[0]
            head = 16
        elif size == 0:
            size = end - pos
        if size < head or pos + size > end:
            return
        yield kind, pos + head, pos + size
        pos += size


def _child(buf, start, end, kind):
    for k, a, b in _boxes(buf, start, end):
        if k == kind:
            return a, b
    return None


def _moov(fh):
    """Das moov-Atom der Datei als Bytes (liegt bei Resolve meist am Ende)."""
    fh.seek(0, 2)
    end = fh.tell()
    pos = 0
    while pos + 8 <= end:
        fh.seek(pos)
        size, kind = struct.unpack(">I4s", fh.read(8))
        head = 8
        if size == 1:
            size = struct.unpack(">Q", fh.read(8))[0]
            head = 16
        elif size == 0:
            size = end - pos
        if size < head:
            break
        if kind == b"moov":
            fh.seek(pos)
            return fh.read(size)
        pos += size
    return None


def timecode_samples(path):
    """Die Timecode-Spuren eines MOV: [{"offset", "fps", "flags"}], offset = Dateiposition des
    ersten Timecode-Werts (Framezaehler, 4 Bytes big-endian)."""
    with open(path, "rb") as fh:
        moov = _moov(fh)
    if moov is None:
        return []
    out = []
    for kind, a, b in _boxes(moov, 8, len(moov)):
        if kind != b"trak":
            continue
        mdia = _child(moov, a, b, b"mdia")
        hdlr = mdia and _child(moov, mdia[0], mdia[1], b"hdlr")
        if not hdlr or moov[hdlr[0] + 8:hdlr[0] + 12] != b"tmcd":
            continue
        minf = _child(moov, mdia[0], mdia[1], b"minf")
        stbl = minf and _child(moov, minf[0], minf[1], b"stbl")
        stsd = stbl and _child(moov, stbl[0], stbl[1], b"stsd")
        if not stsd:
            continue
        entry = stsd[0] + 8
        if moov[entry + 4:entry + 8] != b"tmcd":
            continue
        # Beschreibung: Groesse, "tmcd", 6 reserviert, Datenreferenz (2), 4 reserviert, dann
        # Flags, Zeitbasis, Frame-Dauer (je 4) und Frames pro Sekunde (1).
        flags = struct.unpack_from(">I", moov, entry + 20)[0]
        fps = moov[entry + 32]
        co = _child(moov, stbl[0], stbl[1], b"stco")
        if co:
            offset = struct.unpack_from(">I", moov, co[0] + 8)[0]
        else:
            co = _child(moov, stbl[0], stbl[1], b"co64")
            if not co:
                continue
            offset = struct.unpack_from(">Q", moov, co[0] + 8)[0]
        out.append({"offset": offset, "fps": fps, "flags": flags})
    return out


def read_start_frame(path):
    """Der Start-Timecode des MOV als Framenummer, None ohne Timecode-Spur."""
    tracks = timecode_samples(path)
    if not tracks:
        return None
    with open(path, "rb") as fh:
        fh.seek(tracks[0]["offset"])
        return struct.unpack(">I", fh.read(4))[0]


def set_start_frame(path, frame):
    """Den Start-Timecode des MOV auf die Framenummer setzen. Gibt die Zahl der geaenderten
    Timecode-Spuren zurueck; wirft, wenn es keine passende gibt."""
    tracks = timecode_samples(path)
    if not tracks:
        raise RuntimeError("no timecode track in " + path)
    for t in tracks:
        # Drop-Frame (Bit 0) und reiner Zaehler (Bit 3) zaehlen anders, das wird nicht angefasst.
        if t["flags"] & 0x09:
            raise RuntimeError("drop-frame or counter timecode, left as it is: " + path)
    with open(path, "r+b") as fh:
        for t in tracks:
            fh.seek(t["offset"])
            fh.write(struct.pack(">I", int(frame)))
    return len(tracks)


def _video_colr(moov):
    """Position der Farbangaben (Primaries, Transfer, Matrix je 2 Bytes) im colr-Atom der
    Videospur, relativ zum moov-Anfang, oder None."""
    for kind, a, b in _boxes(moov, 8, len(moov)):
        if kind != b"trak":
            continue
        mdia = _child(moov, a, b, b"mdia")
        hdlr = mdia and _child(moov, mdia[0], mdia[1], b"hdlr")
        if not hdlr or moov[hdlr[0] + 8:hdlr[0] + 12] != b"vide":
            continue
        minf = _child(moov, mdia[0], mdia[1], b"minf")
        stbl = minf and _child(moov, minf[0], minf[1], b"stbl")
        stsd = stbl and _child(moov, stbl[0], stbl[1], b"stsd")
        if not stsd:
            return None
        entry = stsd[0] + 8
        size = struct.unpack_from(">I", moov, entry)[0]
        # Bildbeschreibung: 8 Kopf + 78 feste Bytes, danach Unter-Atome wie colr.
        colr = _child(moov, entry + 86, entry + size, b"colr")
        if colr and moov[colr[0]:colr[0] + 4] in (b"nclc", b"nclx"):
            return colr[0] + 4
        return None
    return None


def colour_tags(path):
    """(Primaries, Transfer, Matrix) aus dem MOV, z.B. (1, 1, 1) fuer Rec.709; None ohne Angabe."""
    with open(path, "rb") as fh:
        moov = _moov(fh)
    at = _video_colr(moov) if moov else None
    return struct.unpack_from(">HHH", moov, at) if at is not None else None


def tag_rec709(path):
    """Rec.709 (1-1-1, wie die Nuke-MOVs) eintragen, wenn Primaries oder Matrix fehlen.

    Resolve schreibt aus einem ACES-Projekt mit Output Rec.709 BT.1886 nur "linear" als
    Transfer und laesst Primaries und Matrix leer: QuickTime zeigt das MOV dann flau, OpenReview
    ratet. Gibt die alten Werte zurueck, wenn geaendert wurde, sonst None."""
    with open(path, "r+b") as fh:
        moov = _moov(fh)
        if moov is None:
            raise RuntimeError("no moov atom in " + path)
        moov_at = fh.tell() - len(moov)
        at = _video_colr(moov)
        if at is None:
            raise RuntimeError("no colour tags in " + path)
        old = struct.unpack_from(">HHH", moov, at)
        if old[0] not in (0, 2) and old[2] not in (0, 2):
            return None
        fh.seek(moov_at + at)
        fh.write(struct.pack(">HHH", 1, 1, 1))
        return old


def keyframe_gap(path):
    """Groesster Abstand zwischen zwei Keyframes der Videospur (1 = nur Keyframes), None wenn
    unbekannt. Ueber 48 kodiert OpenReview neu, statt nur umzupacken."""
    with open(path, "rb") as fh:
        moov = _moov(fh)
    if moov is None:
        return None
    for kind, a, b in _boxes(moov, 8, len(moov)):
        if kind != b"trak":
            continue
        mdia = _child(moov, a, b, b"mdia")
        hdlr = mdia and _child(moov, mdia[0], mdia[1], b"hdlr")
        if not hdlr or moov[hdlr[0] + 8:hdlr[0] + 12] != b"vide":
            continue
        minf = _child(moov, mdia[0], mdia[1], b"minf")
        stbl = minf and _child(moov, minf[0], minf[1], b"stbl")
        if not stbl:
            return None
        stss = _child(moov, stbl[0], stbl[1], b"stss")
        if not stss:
            return 1  # ohne Tabelle ist jedes Bild ein Keyframe
        n = struct.unpack_from(">I", moov, stss[0] + 4)[0]
        sync = [struct.unpack_from(">I", moov, stss[0] + 8 + 4 * i)[0] for i in range(n)]
        stsz = _child(moov, stbl[0], stbl[1], b"stsz")
        total = struct.unpack_from(">I", moov, stsz[0] + 8)[0] if stsz else (sync[-1] if sync else 0)
        marks = sync + [total + 1]
        return max([b2 - a2 for a2, b2 in zip(marks, marks[1:])] or [1])
    return None


def review_start_frame(clip):
    """Framenummer des ersten Bildes im Schnitt, wie Nuke sie zaehlt (z.B. 1009 bei 8 Frames
    Handle vor 1001). None, wenn die Quelle keine Bildsequenz ist: dann bleibt Resolves Timecode."""
    media = clip.get("media")
    if media is None or not getattr(media, "is_sequence", False) or not media.frames:
        return None
    return int(media.first) + int(clip.get("left") or 0)


def _wait_render(project, jobs, poll=1.0, sleep=time.sleep, idle_limit=15.0):
    """Warten, bis Resolve die Jobs fertig hat. Gibt den Status pro Job zurueck."""
    idle = 0.0
    while True:
        states = [(project.GetRenderJobStatus(j) or {}).get("JobStatus") for j in jobs]
        if project.IsRenderingInProgress():
            idle = 0.0
        elif all(st not in ("Ready", "Rendering") for st in states):
            return states
        else:
            # Kurz nach StartRendering kann Resolve noch nicht rendern; haengt ein Job aber
            # dauerhaft auf "Ready", nicht ewig warten.
            idle += poll
            if idle > idle_limit:
                return states
        sleep(poll)


def _review_settings(width, height):
    """Zusaetzliche Render-Einstellungen fuer ein OpenReview-taugliches H.264."""
    return {"EncodingProfile": "High", "VideoQuality": REVIEW_BITRATE.get(height, 30000),
            "NetworkOptimization": True}


def run_movs(session, tasks, settings, report, sleep=time.sleep):
    """04 Review MOV und 04b Edit MOV: Jobs anlegen, gleich rendern, danach die MOVs nachziehen.

    Review: H.264 nach den Regeln, unter denen OpenReview nur umpackt, Framenummer am Schnitt als
    Timecode, Rec.709-Etikett. Edit: DNxHD/DNxHR oder H.264 fuer den Schnitt, Timecode bleibt
    der von Resolve (der Schnitt braucht ihn zum Conformen), Etikett ebenfalls Rec.709."""
    project = session.project
    groups = []
    for pid in ("review", "edit"):
        todo = [t for t in tasks if t.extra.get("pid") == pid and not t.problem]
        if not todo:
            continue
        width, height = mov_size(settings, pid)
        choice = "H.264" if pid == "review" else preset(settings, pid).get("codec", "DNxHD")
        codec = _pick_codec(project, choice, uhd=width > 1920)
        groups.append((pid, todo, width, height, codec))
    if not groups:
        return
    # Einmal auf die Deliver-Page. Pro Clip hin- und herschalten liess Resolve 21.1.2 am
    # 04.12.2026 abstuerzen (108 Seitenwechsel in einer Sekunde).
    try:
        session.resolve.OpenPage("deliver")
    except Exception:
        pass
    project.SetCurrentRenderMode(1)
    jobs = []
    for pid, todo, width, height, codec in groups:
        project.SetCurrentRenderFormatAndCodec("mov", codec)
        extra = _review_settings(width, height) if pid == "review" else {}
        for t in todo:
            target = win(t.target)
            folder, name = os.path.split(target)
            name = os.path.splitext(name)[0]
            if not os.path.isdir(folder):
                os.makedirs(folder)
            base = {"SelectAllFrames": False, "MarkIn": int(t.clip["start"]),
                    "MarkOut": int(t.clip["end"]) - 1,
                    "TargetDir": folder, "CustomName": name, "ExportVideo": True, "ExportAudio": False,
                    "FormatWidth": width, "FormatHeight": height}
            ok = project.SetRenderSettings(dict(base, **extra))
            if not ok and extra:
                # Kennt diese Resolve-Version eine der H.264-Angaben nicht, lieber mit Resolves
                # Vorgabe rendern als gar nicht.
                ok = project.SetRenderSettings(base)
                if ok:
                    report.errors.append("{} {}: profile/bitrate not accepted, rendered with Resolve's "
                                         "H.264 defaults".format(KIND_LABEL[pid], name))
            job = project.AddRenderJob() if ok else None
            if job:
                frame = review_start_frame(t.clip) if pid == "review" else None
                jobs.append((job, target, frame, pid))
            else:
                report.errors.append("{} {} -> job not created".format(KIND_LABEL[pid], name))
    if not jobs:
        return
    # Gleich rendern, damit danach Framenummer und Etikett ins MOV kommen (Min, 21.12.2026).
    if not project.StartRendering([j[0] for j in jobs]):
        for _, target, _, pid in jobs:
            report.errors.append("{} {}: in the render queue, rendering did not start, frame numbers and "
                                 "colour tags not set".format(KIND_LABEL[pid], os.path.basename(target)))
        return
    states = _wait_render(project, [j[0] for j in jobs], sleep=sleep)
    listed = {}
    for info in project.GetRenderJobList() or []:
        listed[info.get("JobId")] = info
    for (job, target, frame, pid), state in zip(jobs, states):
        info = listed.get(job) or {}
        path = target
        if info.get("TargetDir") and info.get("OutputFilename"):
            path = os.path.join(info["TargetDir"], info["OutputFilename"])
        label = os.path.basename(path)
        kind = KIND_LABEL[pid]
        if state != "Complete":
            report.errors.append("{} {}: render {}".format(kind, label, (state or "unknown").lower()))
            continue
        notes = []
        if pid == "review":
            if frame is None:
                notes.append("timecode from Resolve, source is no image sequence")
            else:
                try:
                    set_start_frame(path, frame)
                    notes.append("starts at frame {}".format(frame))
                except Exception as exc:
                    report.errors.append("{} {} rendered, frame number not set: {}".format(kind, label, exc))
        try:
            if tag_rec709(path):
                notes.append("tagged Rec.709")
        except Exception as exc:
            report.errors.append("{} {} rendered, colour tags not set: {}".format(kind, label, exc))
        if pid == "review":
            try:
                gap = keyframe_gap(path)
            except Exception:
                gap = None
            if gap is not None and gap > OPENREVIEW_MAX_GOP:
                report.errors.append("{} {}: keyframe every {} frames, OpenReview will encode it again. In "
                                     "Resolve's Deliver page set H.264 Key Frames to 'Every 12'.".format(
                                         kind, label, gap))
        report.done.append("{} {} ({})".format(kind, path, ", ".join(notes) or "as rendered"))


# Alter Name, falls ein anderes Modul ihn noch ruft.
run_review = run_movs


def run_thumbs(tasks, settings, report):
    size = int(preset(settings, "thumbs").get("size", 480))
    for t in tasks:
        if t.extra.get("pid") != "thumbs" or t.problem:
            continue
        target = win(t.target)
        folder = os.path.dirname(target)
        if not os.path.isdir(folder):
            os.makedirs(folder)
        res = {}
        try:
            res = t.clip["item"].ExportFrame(0, {"outputType": "file", "filePath": target,
                                                  "maxDimension": size}) or {}
        except Exception as exc:
            res = {"success": False, "error": str(exc)}
        if res.get("success"):
            report.done.append("Thumbnail {}".format(target))
        else:
            report.errors.append("Thumbnail {}: {}".format(t.clip["clip"], res.get("error") or "failed"))


def existing_tasks(tasks):
    """Tasks whose result already exists (Nuke scripts, denoise folders): skipped unless overwrite."""
    return [t for t in tasks if t.extra.get("pid") in ("nuke", "denoise") and t.extra.get("exists")]


existing_nuke_tasks = existing_tasks  # alter Name


def existing_text(tasks):
    """Short line for the status: what exists already."""
    ex = existing_tasks(tasks)
    parts = []
    for pid, label in (("denoise", "denoise"), ("nuke", "Nuke script")):
        shots = sorted(set(t.clip.get("shot") or "" for t in ex if t.extra.get("pid") == pid))
        if shots:
            parts.append("{} {}(s) exist ({}{})".format(len(shots), label, ", ".join(shots[:4]),
                                                        " ..." if len(shots) > 4 else ""))
    return "; ".join(parts)


def allow_overwrite(tasks, stamp=None):
    """Vorhandenes zum Ueberschreiben freigeben, vorher sichern:
    .nk -> Kopie <name>.nk.bak_<Datum_Zeit>, Denoise-Ordner -> umbenannt in <ordner>.bak_<Datum_Zeit>."""
    stamp = stamp or datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backups = []
    for t in existing_tasks(tasks):
        if t.extra.get("pid") == "denoise":
            src = win(os.path.dirname(t.target))
            bak = "{}.bak_{}".format(src, stamp)
            if os.path.isdir(src):
                os.rename(src, bak)
        else:
            src = win(t.target)
            bak = "{}.bak_{}".format(src, stamp)
            shutil.copy2(src, bak)
        backups.append(bak)
        t.problem = None
        t.extra["overwrite"] = True
    return backups


def ask_yes_no(g, fu, title, text, yes="Yes", no="Cancel", geometry=(300, 200, 760, 380)):
    """Small question window. Only call it outside an event handler (crash rule). True = yes."""
    ui = fu.UIManager
    disp = g["bmd"].UIDispatcher(ui)
    win_ = disp.AddWindow({"ID": "VFXAskWin", "WindowTitle": title, "Geometry": list(geometry)},
                          [ui.VGroup([ui.TextEdit({"ID": "Body", "Text": text, "ReadOnly": True}),
                                      ui.HGroup({"Weight": 0}, [ui.HGap(0, 1),
                                                                ui.Button({"ID": "Yes", "Text": yes}),
                                                                ui.Button({"ID": "No", "Text": no})])])])
    answer = {"yes": False}

    def on_yes(ev):
        answer["yes"] = True
        disp.ExitLoop()

    def on_no(ev):
        disp.ExitLoop()

    win_.On.Yes.Clicked = on_yes
    win_.On.No.Clicked = on_no
    win_.On.VFXAskWin.Close = on_no
    win_.Show()
    disp.RunLoop()
    win_.Hide()
    return answer["yes"]


def ask_overwrite(g, fu, paths):
    """Asked after the export window closed (never in a handler). True = overwrite."""
    text = ("{} Nuke script(s) already exist:\n\n{}\n\nOverwrite? A backup .bak_<date> of each is saved "
            "next to it first. Skip leaves them unchanged.").format(len(paths), "\n".join(paths))
    return ask_yes_no(g, fu, "Nuke scripts exist", text, "Overwrite", "Skip")


def run_nuke_scripts(session, tasks, settings, report):
    fps = 24
    try:
        fps = float(session.timeline.GetSetting("timelineFrameRate") or 24)
    except Exception:
        pass
    for t in tasks:
        if t.extra.get("pid") != "nuke" or t.problem:
            continue
        folder = os.path.dirname(win(t.target))
        if not os.path.isdir(folder):
            os.makedirs(folder)
        with open(win(t.target), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(nuke_script(t, settings, fps))
        report.done.append("Nuke script {}{}".format(t.target, " (overwritten)" if t.extra.get("overwrite") else ""))


def execute(session, tasks, settings, launch=True):
    report = Report("VFX Export", ("Done / started", "Skipped"))
    for t in tasks:
        if t.problem:
            report.skipped.append("{} {}: {}".format(t.kind, t.clip.get("clip"), t.problem))
    run_nuke_scripts(session, tasks, settings, report)
    # Kopien und Nuke-Jobs zuerst starten: Sie laufen ausserhalb von Resolve weiter.
    workdir = tempfile.mkdtemp(prefix="vfx_export_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S_"))
    bat, jobs = write_batch(tasks, settings, workdir)
    n_copy = sum(1 for t in tasks if not t.problem and t.extra.get("pid") in ("copy", "delivery")
                 and not t.extra.get("piece"))
    if bat:
        report.done.append("Background: {} copies, {} Nuke jobs ({})".format(n_copy, len(jobs), bat))
        if launch and os.name == "nt":
            os.startfile(bat)
    run_thumbs(tasks, settings, report)
    try:
        run_movs(session, tasks, settings, report)
    except Exception as exc:
        report.errors.append("Review/Edit MOV: {}".format(exc))
    return report


# --------------------------------------------------------------------------------------
# Fenster
# --------------------------------------------------------------------------------------

PRESET_INFO = {
    "copy": "Copies the plates with their grain into the shot folders. Long movies become ProRes Proxy pieces.",
    "denoise": "Neat denoise of the plates in the background (Nuke). The plate with grain stays in its own folder, "
               "the Nuke script gets both.",
    "nuke": "One Nuke script per shot: a Read for every track (plus its denoise), F3 ShotSetup, Write_exr.",
    "render": "Renders existing Nuke scripts (Write_exr) in the background. Bring them in with VFX Import.",
    "review": "Review MOVs for OpenReview: H.264 it only repackages, frame numbers as in Nuke, Rec.709.",
    "edit": "MOVs for the edit: DNxHD (DNxHR in 4K) or H.264, Resolve's timecode, Rec.709.",
    "delivery": "EXR delivery of the VFX clips.",
    "thumbs": "One JPG thumbnail per shot.",
}
TOKENS_HELP = ("Tokens: {projectroot} {shot} {track} {clip} {filename} {filebase} {ext} {version} "
               "{DD} {MM} {YYYY} {YY} {hh} {mm}")


def _label(ui, text, width=110):
    return ui.Label({"Text": text, "Weight": 0, "MinimumSize": [width, 24], "MaximumSize": [width, 24]})


def _ui_page_preset(ui, p):
    """Options of one preset. Only the page of the chosen preset is visible (Stack)."""
    pid = p["id"]
    first = [_label(ui, "Tracks"),
             ui.LineEdit({"ID": "tracks_" + pid, "Text": p.get("tracks", ""), "Weight": 0,
                          "MinimumSize": [160, 24], "MaximumSize": [220, 24], "PlaceholderText": "all",
                          "ToolTip": "Resolve track names separated by commas, empty = all"})]
    if "range" in p:
        first += [ui.Label({"Text": "Frames", "Weight": 0}),
                  ui.ComboBox({"ID": "range_" + pid, "Weight": 0, "MinimumSize": [170, 24]})]
    if pid == "edit":
        first += [ui.Label({"Text": "Codec", "Weight": 0}),
                  ui.ComboBox({"ID": "codec_edit", "Weight": 0, "MinimumSize": [100, 24],
                               "ToolTip": "DNxHD 220x in HD, DNxHR HQX in 4K"})]
    if pid in ("review", "edit"):
        first += [ui.Label({"Text": "Size", "Weight": 0}),
                  ui.ComboBox({"ID": "res_" + pid, "Weight": 0, "MinimumSize": [150, 24]})]
    if pid == "thumbs":
        first += [ui.Label({"Text": "Pixel", "Weight": 0}),
                  ui.SpinBox({"ID": "size_thumbs", "Minimum": 64,
                              "Maximum": 4096, "Weight": 0, "MinimumSize": [70, 24]})]
    if pid == "nuke":
        first += [ui.Label({"Text": "{version}", "Weight": 0}),
                  ui.LineEdit({"ID": "nkversion_nuke", "Text": p.get("nkversion", "v01"), "Weight": 0,
                               "MinimumSize": [70, 24], "MaximumSize": [70, 24]}),
                  ui.Label({"Text": "HiddenOUT except", "Weight": 0}),
                  ui.LineEdit({"ID": "hidden_nuke", "Text": p.get("hidden_except", ""), "Weight": 0,
                               "MinimumSize": [120, 24], "MaximumSize": [160, 24],
                               "PlaceholderText": "none, e.g. REF",
                               "ToolTip": "Every track gets a HiddenOUT, except the tracks listed here"}),
                  ui.CheckBox({"ID": "shotsetup_nuke", "Text": "F3 ShotSetup in the background",
                               "Checked": bool(p.get("shotsetup", True)), "Weight": 0})]
    if pid == "render":
        first += [ui.Label({"Text": "{version}", "Weight": 0}),
                  ui.LineEdit({"ID": "nkversion_render", "Text": p.get("nkversion", "v01"), "Weight": 0,
                               "MinimumSize": [70, 24], "MaximumSize": [70, 24]}),
                  ui.CheckBox({"ID": "latest_render", "Text": "Latest", "Checked": bool(p.get("latest")),
                               "Weight": 0,
                               "ToolTip": "Per shot the highest existing script version instead of the version on the left"})]
    first.append(ui.HGap(0, 1))
    rows = [ui.Label({"Text": "<i>{}</i>".format(PRESET_INFO.get(pid, "")), "Weight": 0, "WordWrap": True}),
            ui.HGroup({"Weight": 0}, first),
            ui.HGroup({"Weight": 0}, [
                _label(ui, "Script" if pid == "render" else "Output"),
                ui.LineEdit({"ID": "path_" + pid, "Text": p["path"], "Weight": 1, "ToolTip": TOKENS_HELP}),
                _pick_button(ui, "path_" + pid)])]
    if pid == "denoise":
        rows.append(ui.HGroup({"Weight": 0}, [
            _label(ui, "Neat template"),
            ui.LineEdit({"ID": "template_denoise", "Text": p.get("template", ""), "Weight": 1,
                         "ToolTip": ".nk with one Read and one Write. " + TOKENS_HELP}),
            _pick_button(ui, "template_denoise")]))
    if pid == "nuke":
        rows.append(ui.HGroup({"Weight": 0}, [
            _label(ui, "Write"),
            ui.LineEdit({"ID": "write_nuke", "Text": p.get("write", ""), "Weight": 1, "ToolTip": TOKENS_HELP}),
            _pick_button(ui, "write_nuke")]))
    rows.append(ui.Label({"ID": "example_" + pid, "Text": "", "Weight": 0, "WordWrap": True,
                          "StyleSheet": "color: #9a9a9a;"}))
    rows.append(ui.VGap(0, 1))
    return ui.VGroup({"ID": "page_" + pid}, rows)


def _ui_page_general(ui, settings):
    return ui.VGroup({"ID": "page_general"}, [
        ui.Label({"Text": "<i>Settings for all exports</i>", "Weight": 0}),
        ui.HGroup({"Weight": 0}, [
            _label(ui, "{projectroot}"),
            ui.LineEdit({"ID": "projectroot", "Text": settings.get("projectroot", ""), "Weight": 1,
                         "PlaceholderText": "automatic: everything before \\SCENES\\"}),
            _pick_button(ui, "projectroot"),
            ui.Label({"Text": "Start frame", "Weight": 0}),
            ui.SpinBox({"ID": "start_frame", "Minimum": 0,
                        "Maximum": 100000, "Weight": 0, "MinimumSize": [80, 24]})]),
        ui.HGroup({"Weight": 0}, [
            _label(ui, "Nuke"),
            ui.LineEdit({"ID": "nuke_exe", "Text": settings.get("nuke_exe", ""), "Weight": 1,
                         "PlaceholderText": find_nuke({})}),
            _pick_button(ui, "nuke_exe")]),
        ui.HGroup({"Weight": 0}, [
            _label(ui, "nuke_Min"),
            ui.LineEdit({"ID": "nuke_dir", "Text": settings.get("nuke_dir", ""), "Weight": 1}),
            _pick_button(ui, "nuke_dir")]),
        ui.Label({"Text": TOKENS_HELP + ".  Tracks: Resolve track names separated by commas, empty = all.",
                  "Weight": 0, "WordWrap": True, "StyleSheet": "color: #9a9a9a;"}),
        ui.VGap(0, 1)])


def example_text(tasks, pid):
    """Where the first clip of the chosen preset goes, as a real path (instead of reading tokens)."""
    for t in tasks or []:
        if t.extra.get("pid") == pid and t.target:
            line = "{}  ->  {}".format(t.clip.get("clip") or "", t.target)
            if t.extra.get("template"):
                line += "\nNeat template: " + t.extra["template"]
            if t.problem:
                line += "\n" + t.problem
            return line
    return "No clip for this export in the current scope (check Tracks)."


def read_ui(items, settings):
    s = _copy.deepcopy(settings)
    s["projectroot"] = items["projectroot"].Text.strip()
    s["nuke_exe"] = items["nuke_exe"].Text.strip()
    s["nuke_dir"] = items["nuke_dir"].Text.strip()
    s["start_frame"] = int(items["start_frame"].Value)
    for p in s["presets"]:
        pid = p["id"]
        p["on"] = bool(items["on_" + pid].Checked)
        p["tracks"] = items["tracks_" + pid].Text.strip()
        p["path"] = items["path_" + pid].Text.strip()
        if "range" in p:
            p["range"] = RANGES[int(items["range_" + pid].CurrentIndex)][0]
            p["handles"] = 0  # kein eigener Zaehler mehr: "auto" nimmt die Handles der Quelle
        if pid == "edit":
            p["codec"] = list(CODECS)[int(items["codec_edit"].CurrentIndex)]
        if pid in ("review", "edit"):
            p["resolution"] = RESOLUTIONS[int(items["res_" + pid].CurrentIndex)][0]
        if pid == "thumbs":
            p["size"] = int(items["size_thumbs"].Value)
        if pid == "denoise":
            p["template"] = items["template_denoise"].Text.strip()
        if pid == "nuke":
            p["write"] = items["write_nuke"].Text.strip()
            p["nkversion"] = items["nkversion_nuke"].Text.strip() or "v01"
            p["hidden_except"] = items["hidden_nuke"].Text.strip()
            p["shotsetup"] = bool(items["shotsetup_nuke"].Checked)
        if pid == "render":
            p["nkversion"] = items["nkversion_render"].Text.strip() or "v01"
            p["latest"] = bool(items["latest_render"].Checked)
    return s


# Auswahl-Knoepfe hinter den Pfadfeldern: Feld-ID -> Art
#   dir      Ordner, absoluter Pfad
#   file     Datei, absoluter Pfad
#   file_tpl Datei, Projektwurzel wird wieder zu {projectroot}
#   dir_tpl  Ordner fuer eine Token-Vorlage: Dateiteil der Vorlage bleibt, bekannte Werte werden zu Tokens
PICKERS = {"projectroot": "dir", "nuke_exe": "file", "nuke_dir": "dir",
           "template_denoise": "file_tpl", "write_nuke": "dir_tpl"}
PICKERS.update(dict(("path_" + pid, "dir_tpl") for pid in PRESET_IDS))


def _pick_button(ui, field):
    tip = "Choose file" if PICKERS[field].startswith("file") else "Choose folder"
    # plain "..." like Resolve's own browse buttons (the folder emoji showed up yellow)
    return ui.Button({"ID": "Pick_" + field, "Text": "...", "Weight": 0, "MinimumSize": [30, 24],
                      "MaximumSize": [34, 28], "ToolTip": tip})


def first_clip(tasks):
    for t in tasks or []:
        if t.clip:
            return t.clip
    return None


def root_hint(tasks):
    """Startordner fuer den Dialog: automatisch erkannte Projektwurzel des ersten Clips."""
    for t in tasks or []:
        root = (t.clip or {}).get("root")
        if root and os.path.isdir(root):
            return root
    return ""


def _strip_sep(path):
    path = str(path or "")
    while len(path) > 3 and path[-1] in "\\/":
        path = path[:-1]
    return path


def pick_dir(fu, start=""):
    """Ordnerdialog von Resolve/Fusion. Liefert den Pfad ohne abschliessenden Trenner, oder ''."""
    try:
        path = fu.RequestDir(start or "")
    except Exception:
        return ""
    return _strip_sep(path) if path else ""


def pick_file(fu, start=""):
    try:
        path = fu.RequestFile(start or "")
    except Exception:
        return ""
    if isinstance(path, dict):  # manche Versionen liefern eine Tabelle
        path = next(iter(path.values()), "")
    return str(path) if path else ""


def existing_parent(path):
    path = (path or "").replace("/", os.sep)
    while path and not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            return ""
        path = parent
    return path


def _sub_value(text, value, token):
    if not value or len(str(value)) < 2:
        return text
    rx = re.compile(r"(?<![A-Za-z0-9])" + re.escape(str(value)) + r"(?![A-Za-z0-9])", re.IGNORECASE)
    return rx.sub(lambda m: token, text)


def tokenize_dir(path, clip=None, root="", today=None):
    """Gewaehlten Ordner zurueck in Tokens: Projektwurzel, Shot, Spur, Datum."""
    path = path.replace("\\", "/")
    clip = clip or {}
    root = (root or clip.get("root") or "").replace("\\", "/").rstrip("/")
    if root and (path.lower() == root.lower() or path.lower().startswith(root.lower() + "/")):
        rest = path[len(root):]
    else:
        return path
    today = today or datetime.datetime.now()
    rest = rest.replace(today.strftime("%d-%m-%Y"), "{DD}-{MM}-{YYYY}")
    rest = rest.replace(today.strftime("%Y-%m-%d"), "{YYYY}-{MM}-{DD}")
    rest = _sub_value(rest, clip.get("shot"), "{shot}")
    rest = _sub_value(rest, clip.get("track"), "{track}")
    return "{projectroot}" + rest


def template_with_dir(template, folder):
    """Ordnerteil einer Vorlage ersetzen, Dateiteil (z.B. {filename}) behalten."""
    tail = (template or "").replace("\\", "/").rsplit("/", 1)[-1]
    return folder.rstrip("/") + "/" + tail if tail else folder


def start_for_template(template, clip, root=""):
    """Wo der Dialog fuer eine Vorlage startet: Vorlage mit den Werten des ersten Clips, naechster vorhandener Ordner."""
    if not clip:
        return existing_parent(root)
    ctx = context_for(clip)
    if root:
        ctx["projectroot"] = root
    filled, _missing = fill_tokens(template, ctx)
    return existing_parent(filled)


def pick_for_field(fu, field, text, settings_root, tasks):
    """Dialog fuer ein Feld oeffnen und den neuen Feldinhalt liefern ('' = abgebrochen)."""
    kind = PICKERS[field]
    clip = first_clip(tasks)
    root = settings_root or root_hint(tasks)
    if kind == "dir":
        start = existing_parent(text) or (root if field == "projectroot" else "")
        return pick_dir(fu, start)
    if kind == "file":
        return pick_file(fu, existing_parent(os.path.dirname(text)) if text else "")
    if kind == "file_tpl":
        picked = pick_file(fu, start_for_template(os.path.dirname(text), clip, root))
        if not picked:
            return ""
        folder, name = picked.replace("\\", "/").rsplit("/", 1)
        return tokenize_dir(folder, None, root).rstrip("/") + "/" + name
    picked = pick_dir(fu, start_for_template(text.replace("\\", "/").rsplit("/", 1)[0], clip, root))
    if not picked:
        return ""
    return template_with_dir(text, tokenize_dir(picked, clip, root))


def only_one_on(settings, keep=None):
    """Immer nur ein Export aktiv. keep = ID, die an bleiben soll, sonst die erste eingeschaltete."""
    on = [p["id"] for p in settings["presets"] if p.get("on")]
    keep = keep if keep in PRESET_IDS else (on[0] if on else None)
    for p in settings["presets"]:
        p["on"] = p["id"] == keep
    return keep


def show_window(g):
    resolve = get_resolve(g)
    session = ResolveSession(resolve)
    settings, source = load_project_settings(session.project)
    only_one_on(settings)
    fu = g.get("fusion") or g.get("fu") or resolve.Fusion()
    bmd_mod = g["bmd"]
    ui = fu.UIManager
    disp = bmd_mod.UIDispatcher(ui)

    active = only_one_on(settings) or "copy"
    only_one_on(settings, active)
    # Top: choose the export (one at a time). Below: only the options of that export.
    choose = [ui.Button({"ID": "on_" + p["id"], "Text": p["name"], "Checkable": True, "Checked": p["id"] == active,
                         "Weight": 0, "MinimumSize": [120, 28], "ToolTip": PRESET_INFO.get(p["id"], "")})
              for p in settings["presets"]]
    top = ui.HGroup({"Weight": 0}, choose + [
        ui.HGap(12, 0),
        ui.Button({"ID": "BtnGeneral", "Text": "Settings", "Checkable": True, "Weight": 0,
                   "ToolTip": "Project root, start frame, Nuke"}),
        ui.HGap(0, 1),
        ui.Label({"ID": "Source", "Text": "", "Weight": 0}),
        ui.Button({"ID": "BtnSave", "Text": "Save for Project", "Weight": 0,
                   "ToolTip": "Save the settings for this Resolve project only"}),
        ui.Button({"ID": "BtnSaveDefault", "Text": "Save as Default", "Weight": 0,
                   "ToolTip": "Save the settings as default for new projects"})])
    pages = [_ui_page_preset(ui, p) for p in settings["presets"]] + [_ui_page_general(ui, settings)]
    stack = ui.Stack({"ID": "Options", "Weight": 0, "MinimumSize": [600, 170]}, pages)
    tree = ui.Tree({"ID": "Preview", "Weight": 1, "AlternatingRowColors": True, "RootIsDecorated": False})
    buttons = ui.HGroup({"Weight": 0}, [
        ui.Label({"ID": "Status", "Text": "", "Weight": 1}),
        ui.Button({"ID": "BtnPreview", "Text": "Preview", "Weight": 0}),
        ui.Button({"ID": "BtnExport", "Text": "Export", "Weight": 0}),
        ui.Button({"ID": "BtnOverwrite", "Text": "Export + Overwrite", "Weight": 0, "Enabled": False,
                   "ToolTip": "Denoises and Nuke scripts that already exist are made again. The old ones are kept "
                              "as .bak_<date> next to them. 'Export' skips them."}),
        ui.Button({"ID": "BtnClose", "Text": "Close", "Weight": 0})])
    win_ = disp.AddWindow({"ID": "VFXExportWin", "WindowTitle": "VFX Export", "Geometry": [100, 80, 1520, 820]},
                          [ui.VGroup([top, stack, tree, buttons])])
    items = win_.GetItems()
    # Werte erst nach Minimum/Maximum setzen: Im Konstruktor greift sonst noch das
    # Qt-Maximum 99, und 1001 bzw. 480 werden still auf 99 gekappt.
    items["start_frame"].Maximum = 100000
    items["start_frame"].Value = int(settings.get("start_frame", 1001))
    for p in settings["presets"]:
        if p["id"] == "thumbs":
            items["size_thumbs"].Maximum = 4096
            items["size_thumbs"].Value = int(p.get("size", 480))
    for p in settings["presets"]:
        if "range" in p:
            cb = items["range_" + p["id"]]
            for _k, label in RANGES:
                cb.AddItem(label)
            cb.CurrentIndex = [k for k, _l in RANGES].index(p.get("range", "cut"))
    for c in CODECS:
        items["codec_edit"].AddItem(c)
    names = list(CODECS)
    cur = preset(settings, "edit").get("codec", "DNxHD")
    items["codec_edit"].CurrentIndex = names.index(cur) if cur in names else 0
    keys = [r[0] for r in RESOLUTIONS]
    for pid in ("review", "edit"):
        for _k, _w, _h, label in RESOLUTIONS:
            items["res_" + pid].AddItem(label)
        cur = preset(settings, pid).get("resolution", "UHD")
        items["res_" + pid].CurrentIndex = keys.index(cur) if cur in keys else 0
    tree.SetHeaderLabels(["Export", "Clip", "Track", "Shot", "Target"])
    tree.ColumnCount = 5
    for i, wdt in enumerate((100, 200, 90, 140, 700)):
        tree.ColumnWidth[i] = wdt
    state = {"tasks": [], "settings": settings, "source": source}

    def refresh(ev=None):
        s = read_ui(items, state["settings"])
        state["settings"] = s
        clips, all_clips, scope = collect_clips(session, s)
        s2 = dict(s, _all_clips=all_clips)
        tasks = plan(clips, s2)
        state["tasks"] = tasks
        tree.Clear()
        for t in tasks:
            it = tree.NewItem()
            for i, val in enumerate(t.row()):
                it.Text[i] = str(val)
            tree.AddTopLevelItem(it)
        bad = sum(1 for t in tasks if t.problem)
        existing = existing_tasks(tasks)
        items["BtnOverwrite"].Enabled = bool(existing)
        for p in s["presets"]:
            if p.get("on"):
                items["example_" + p["id"]].Text = example_text(tasks, p["id"])
        items["Status"].Text = "Scope: {}.  {} tasks{}".format(
            scope, len(tasks), ", {} with problems".format(bad) if bad else "")
        if existing:
            items["Status"].Text = ('<span style="color:#ff9a3c"><b>Careful:</b> {}. \'Export\' skips them, '
                                    '\'Export + Overwrite\' makes them again (old ones kept as .bak).</span>'
                                    ).format(existing_text(tasks))

    def show_source():
        items["Source"].Text = ("Settings: this project" if state["source"] == "projekt"
                                else "Settings: default")

    def save(ev=None):
        s = read_ui(items, state["settings"])
        state["settings"] = s
        path = save_settings(s, project_settings_path(session.project))
        state["source"] = "projekt"
        show_source()
        items["Status"].Text = "Saved for project: " + path

    def save_default(ev=None):
        # Confirmation inside this window (click twice): a second window from here hung Resolve on 15.12.2026
        now = time.time()
        if now - state.get("confirm_default", 0) > 6:
            state["confirm_default"] = now
            items["BtnSaveDefault"].Text = "Sure? Click again"
            items["Status"].Text = ("Click 'Sure? Click again' within 6 seconds to overwrite the default settings "
                                    "for all new projects.")
            return
        state["confirm_default"] = 0
        items["BtnSaveDefault"].Text = "Save as Default"
        s = read_ui(items, state["settings"])
        state["settings"] = s
        path = save_settings(s)
        items["Status"].Text = "Saved as default: " + path

    def export(ev=None):
        # Nur planen und Fenster schliessen. Exportiert wird erst nach dem Ende der
        # Event-Schleife: Render-API und ein zweites Fenster aus einem Button-Handler
        # heraus haben Resolve 21.1.2 abstuerzen lassen.
        refresh()
        # Beim Exportieren merkt sich das Projekt seine Einstellungen, der Standard bleibt unberuehrt
        save_settings(state["settings"], project_settings_path(session.project))
        state["export"] = True
        disp.ExitLoop()

    def export_overwrite(ev=None):
        state["overwrite"] = True
        export()

    def close(ev=None):
        disp.ExitLoop()

    def make_pick(field):
        def handler(ev=None):
            # Dialog erst nach ExitLoop oeffnen, nie im Handler (Absturzregel)
            state["pick"] = field
            disp.ExitLoop()
        return handler

    for field in PICKERS:
        getattr(win_.On, "Pick_" + field).Clicked = make_pick(field)
    def show_page(pid):
        ids = PRESET_IDS + ["general"]
        items["Options"].CurrentIndex = ids.index(pid)
        items["BtnGeneral"].Checked = pid == "general"

    def make_exclusive(pid):
        def handler(ev=None):
            # Nur Haken umsetzen und Seite wechseln, das ist im Handler unkritisch
            for other in PRESET_IDS:
                items["on_" + other].Checked = other == pid
            show_page(pid)
            refresh()
        return handler

    def show_general(ev=None):
        if items["BtnGeneral"].Checked:
            show_page("general")
        else:
            on = [pid for pid in PRESET_IDS if items["on_" + pid].Checked]
            show_page(on[0] if on else PRESET_IDS[0])

    for pid in PRESET_IDS:
        getattr(win_.On, "on_" + pid).Clicked = make_exclusive(pid)
    win_.On.BtnGeneral.Clicked = show_general
    win_.On.BtnPreview.Clicked = refresh
    win_.On.BtnSave.Clicked = save
    win_.On.BtnSaveDefault.Clicked = save_default
    win_.On.BtnExport.Clicked = export
    win_.On.BtnOverwrite.Clicked = export_overwrite
    win_.On.BtnClose.Clicked = close
    win_.On.VFXExportWin.Close = close
    show_source()
    show_page(active)
    refresh()
    win_.Show()
    while True:
        state["pick"] = None
        disp.RunLoop()
        field = state["pick"]
        if not field:
            break
        new = pick_for_field(fu, field, items[field].Text.strip(), items["projectroot"].Text.strip(),
                             state["tasks"])
        if new:
            items[field].Text = new
            refresh()
    win_.Hide()
    if not state.get("export"):
        return
    s = state["settings"]
    clips, all_clips, scope = collect_clips(session, s)
    backups = []
    # Overwrite was chosen with the button in the window: no second window here (hang on 15.12.2026)
    if state.get("overwrite") and existing_tasks(state["tasks"]):
        backups = allow_overwrite(state["tasks"])
    report = execute(session, state["tasks"], dict(s, _all_clips=all_clips))
    report.info.append("Scope: {}\n".format(scope))
    if backups:
        report.info.append("Backups of what was overwritten: {} (.bak_...)\n".format(len(backups)))
    show_popup(g, "VFX Export", report.text())


def run_window(g):
    try:
        show_window(g)
    except Exception as exc:
        import traceback
        show_popup(g, "VFX Export", "Error: {}\n\n{}".format(exc, traceback.format_exc()))

"""
VFX Copy Cuts wie in Nuke Studio: Die Schnitte einer Spur (z.B. VFX oder BG) auf ein langes
Referenz-File einer anderen Spur uebertragen. Jedes Stueck bekommt den Namen des Schnitts darueber.
Die Stuecke landen auf einer neuen Spur "<Referenzspur>_cuts" oder auf einer gewaehlten vorhandenen
Spur (z.B. alle Laeufe in dieselbe _cuts-Spur). Das Original bleibt unangetastet. Auf einer vorhandenen
Spur wird nichts geloescht: Stuecke, deren Bereich dort schon belegt ist, werden uebersprungen.
"""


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

"""
Farbmanagement fuer VFX-Projekte, passend zu Mins Nuke-Studio-Setup:
  OCIO ACES 2.0, VFX-EXRs als ACES2065-1 (AP0 linear), Review in Rec.709 "ACES 2.0 - SDR 100 nits".
In Resolve heisst das: Color Science ACEScct, ACES 2.0, Input Transform "No Input Transform"
(= Material ist bereits ACES2065-1), Output Transform Rec.709 SDR 100 nits.

Die genauen Namen der Transforms unterscheiden sich je nach Resolve-Version. Deshalb werden
mehrere Schreibweisen probiert und das Ergebnis jeweils zurueckgelesen. Wer seine Einstellung
einmal von Hand im Projekt gesetzt hat, speichert sie mit "VFX Farbe als Standard speichern";
"VFX Farbe Setup" nimmt dann genau diese Werte.
"""
import json
import os


# Color Science wird NICHT per Skript umgestellt: Der Wechsel per SetSettings hat Resolve 21.1
# im Test abstuerzen lassen. Das Skript arbeitet nur in Projekten, die schon auf ACEScct/ACEScc stehen.
ACES_MODES = ("acescct", "acescc")
NEVER_SET = ("colorScienceMode",)

COLOR_TARGET = [
    ("acesVersion", ["aces_2.0", "aces_2", "ACES 2.0", "2.0"]),
    ("colorAcesIDT", ["No Input Transform", "ACES2065-1", "None"]),
    ("colorAcesODT", ["Rec.709 BT.1886", "Rec.709 (ACES 2.0 SDR 100 nits)", "Rec.709 - SDR 100 nits", "Rec.709 100 nits",
                      "Rec.709 (D65)", "Rec.709", "Rec.1886 Rec.709 - Display"]),
]

# Diese Schluessel werden beim Speichern als Standard mitgenommen
COLOR_KEYS = [
    "colorScienceMode", "acesVersion", "isAutoColorManage", "rcmPresetMode", "separateColorSpaceAndGamma",
    "colorAcesIDT", "colorAcesODT", "colorAcesGamutCompressType", "colorAcesNodeLUTProcessingSpace",
    "colorSpaceInput", "colorSpaceInputGamma", "colorSpaceTimeline", "colorSpaceTimelineGamma",
    "colorSpaceOutput", "colorSpaceOutputGamma", "colorSpaceOutputToneMapping", "inputDRT", "outputDRT",
    "timelineWorkingLuminanceMode", "timelineWorkingLuminance", "colorSpaceOutputGamutMapping",
    "imageResizingGamma", "graphicsWhiteLevel", "useCATransform", "useColorSpaceAwareGradingTools",
]


def standard_file():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Blackmagic Design", "DaVinci Resolve", "Support", "vfx_color_standard.json")


def _get(project, key):
    try:
        return (project.GetSettings() or {}).get(key)
    except Exception:
        try:
            return project.GetSetting(key)
        except Exception:
            return None


def _set(project, key, value):
    try:
        project.SetSettings({key: value})
    except Exception:
        try:
            project.SetSetting(key, value)
        except Exception:
            pass
    got = _get(project, key)
    return got is not None and str(got).lower() == str(value).lower()


def apply_color(project, report, target=None):
    saved = None
    path = standard_file()
    if target is None and os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        report.info.append("Saved default: {}\n".format(path))
        order = [k for k, _ in COLOR_TARGET] + [k for k in COLOR_KEYS if k not in dict(COLOR_TARGET)]
        target = [(k, [saved[k]]) for k in order if k in saved and saved[k] not in (None, "")]
    elif target is None:
        target = COLOR_TARGET
    mode = str(_get(project, "colorScienceMode") or "")
    if mode.lower() not in ACES_MODES:
        report.errors.append("Color science is '{}', not ACEScct.".format(mode or "?"))
        report.info.append("Please switch it once by hand: File > Project Settings > Color Management >\n"
                           "Color Science 'DaVinci ACEScct', save, then run this script again.\n"
                           "(The script does not switch color science itself on purpose, Resolve crashes when it does.)\n")
        return
    target = [(k, c) for k, c in target if k not in NEVER_SET]
    for key, candidates in target:
        before = _get(project, key)
        if before is not None and str(before).lower() in [str(c).lower() for c in candidates[:1]]:
            report.skipped.append("{} = {} (already set)".format(key, before))
            continue
        hit = next((c for c in candidates if _set(project, key, c)), None)
        if hit is not None:
            report.done.append("{}: {} -> {}".format(key, before, hit))
        else:
            report.errors.append("{}: none of the values accepted ({}), current: {}".format(
                key, " / ".join(candidates), _get(project, key)))
    if report.errors:
        report.info.append("Please set the missing values once by hand (Project Settings > Color Management)\n"
                           "and then run 'VFX > Color Save as Default'.\n")


def save_standard(project, report):
    settings = project.GetSettings() or {}
    data = {k: settings.get(k) for k in COLOR_KEYS if settings.get(k) not in (None, "")}
    path = standard_file()
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        os.makedirs(folder)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    report.info.append("Saved to {}\n".format(path))
    report.done += ["{} = {}".format(k, v) for k, v in data.items()]


def show_color(project, report):
    settings = project.GetSettings() or {}
    report.done += ["{} = {}".format(k, settings.get(k)) for k in COLOR_KEYS if k in settings]


COLOR_TITLES = {"apply": "VFX Color Setup", "save": "VFX Color Save as Default", "show": "VFX Color Show"}


def run_color(g, mode):
    title = COLOR_TITLES[mode]
    heads = {"apply": ("Set", "Unchanged"), "save": ("Saved", ""), "show": ("Current values", "")}
    report = Report(title, heads[mode])
    try:
        resolve = get_resolve(g)
        project = resolve.GetProjectManager().GetCurrentProject()
        if not project:
            raise RuntimeError("No project open.")
        {"apply": apply_color, "save": save_standard, "show": show_color}[mode](project, report)
        if mode == "apply":
            resolve.GetProjectManager().SaveProject()
    except Exception as exc:
        report.errors.append(str(exc))
    show_popup(g, title, report.text())
    return report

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
        choice["ids"] = [pid for pid, _s, _l in BUILD_PRESETS if it["bt_" + pid].Checked]
        disp.ExitLoop()

    def cancel(ev):
        disp.ExitLoop()

    win.On.Go.Clicked = go
    win.On.Cancel.Clicked = cancel
    win.On.VFXBuildTrackWin.Close = cancel
    win.Show()
    disp.RunLoop()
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


PREP_STEPS = [("copy", "00 Copy plates"), ("denoise", "01 Denoise"), ("nuke", "02 Nuke scripts"),
              ("render", "03 Render Nuke scripts")]
PREP_DEFAULT = ("copy", "denoise", "nuke", "render")
# what VFX Import places for each step (render -> import the Nuke renders)
IMPORT_FOR_STEP = {"copy": "copy", "denoise": "denoise", "render": "nuke"}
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


# Every warning with what to do about it. level "warn" needs a look, "info" is only a note.
WARNINGS = {
    "root": ("warn", "project root unknown",
             "Set {projectroot} above (the folder that contains SCENES), then Rescan."),
    "missing_file": ("warn", "file not found",
                     "Relink the clip in the media pool (right click > Relink Clips) or remove it from the timeline."),
    "too_long": ("warn", "cut is longer than the file",
                 "Trim the clip in the timeline to the frames the file has."),
    "gaps": ("warn", "{n} frames missing in the cut (e.g. {f})",
             "Get the missing frames (vendor, render). Copy and Nuke would show black frames there."),
    "own_shot": ("warn", "own shot: name does not match another clip",
                 "If it belongs to a shot: click the row, enter SHOT_TRACK as new name, Rename in timeline. "
                 "If it really is its own shot: ignore."),
    "no_plate": ("warn", "no plate for this shot on the plate tracks ({tracks})",
                 "Put the plate of this shot on a plate track, or add its track to 'Plate tracks' above."),
    "not_copied": ("info", "track not in plate tracks: not copied, Nuke reads the original",
                   "Fine for elements that stay where they are. To copy it into the shot folder, add the track to "
                   "'Plate tracks' above."),
    "no_handles": ("info", "no handles {where}",
                   "Only a note: the source has no extra frames there. Ask the vendor if you need handles."),
    "movie": ("info", "movie: copy renders the piece as ProRes Proxy", "Only a note, nothing to do."),
    "pieces": ("info", "{n} pieces, handled as one shot", "Only a note, nothing to do."),
}


def _warn(key, **kw):
    level, text, fix = WARNINGS[key]
    return {"key": key, "level": level, "text": text.format(**kw), "fix": fix}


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
            if not c.get("root") and not settings.get("projectroot"):
                warn.append(_warn("root"))
            if m is None:
                warn.append(_warn("missing_file"))
            else:
                if m.is_sequence:
                    a = m.first + int(c["left"])
                    b = a + int(c["duration"]) - 1
                    gaps = [f for f in m.missing if a <= f <= b]
                    if a < m.first or b > m.last:
                        warn.append(_warn("too_long"))
                    if gaps:
                        warn.append(_warn("gaps", n=len(gaps), f=gaps[0]))
                elif is_movie(m) and role == "plate":
                    warn.append(_warn("movie"))
                h = available_handles(c)
                if h is not None and role == "plate" and (h[0] == 0 or (h[1] is not None and h[1] == 0)):
                    warn.append(_warn("no_handles", where="at the head" if h[0] == 0 else "at the tail"))
            if len(group) == 1 and role != "plate":
                warn.append(_warn("own_shot"))
            if role == "layer" and copy_tracks and not track_matches(c.get("track"), ",".join(copy_tracks)):
                warn.append(_warn("not_copied"))
            if role == "vfx" and "plate" not in roles:
                warn.append(_warn("no_plate", tracks=", ".join(copy_tracks) or "all"))
            if c.get("pieces", 1) > 1:
                warn.append(_warn("pieces", n=c["pieces"]))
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


def warn_count(row):
    return sum(1 for w in row["warnings"] if w["level"] == "warn")


def warnings_text(row):
    return "; ".join(("! " if w["level"] == "warn" else "i ") + w["text"] for w in row["warnings"])


def summary(rows):
    shots = sorted(set(r["shot"] for r in rows))
    warn = sum(1 for r in rows if warn_count(r))
    return "{} shots, {} clips, {} need a look (!), i = only a note".format(len(shots), len(rows), warn)


def suggested_name(row):
    c = row["clip"]
    return "{}_{}".format(row["shot"], c.get("track") or "track")


# --------------------------------------------------------------------------------------
# Run: one chain from the existing presets
# --------------------------------------------------------------------------------------

def import_ids(steps):
    """VFX Import presets for the checked steps, in import order (nothing checked -> ask)."""
    return [IMPORT_FOR_STEP[p] for p in ("copy", "denoise", "render") if p in steps]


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

class _AsTask(object):
    """pick_for_field wants tasks: it only looks at .clip (start folder of the dialog)."""

    def __init__(self, clip):
        self.clip = clip


def show_prepare(g):
    resolve = get_resolve(g)
    session = ResolveSession(resolve)
    settings, source = load_project_settings(session.project)
    fu = g.get("fusion") or g.get("fu") or resolve.Fusion()
    ui = fu.UIManager
    disp = g["bmd"].UIDispatcher(ui)

    chosen = settings.get("prepare_steps")
    if not isinstance(chosen, list):
        chosen = list(PREP_DEFAULT)
    steps_ui = [ui.CheckBox({"ID": "step_" + pid, "Text": label, "Checked": pid in chosen, "Weight": 0})
                for pid, label in PREP_STEPS]
    pick = lambda field: ui.Button({"ID": "Pick_" + field, "Text": "...", "Weight": 0, "MinimumSize": [30, 24],
                                    "MaximumSize": [34, 28]})
    small = lambda: {"Weight": 0, "MinimumSize": [110, 24], "MaximumSize": [140, 24]}
    win_ = disp.AddWindow({"ID": "VFXPrepareWin", "WindowTitle": "VFX Prepare Shots",
                           "Geometry": [140, 100, 1420, 800]}, [ui.VGroup([
        ui.HGroup({"Weight": 0}, [
            ui.Label({"Text": "{projectroot}", "Weight": 0}),
            ui.LineEdit({"ID": "projectroot", "Text": settings.get("projectroot", ""), "Weight": 1,
                         "PlaceholderText": "automatic: everything before \\SCENES\\ in the clip path"}),
            pick("projectroot"),
            ui.Label({"Text": "Plate tracks", "Weight": 0}),
            ui.LineEdit(dict(small(), ID="tracks_copy", Text=preset(settings, "copy").get("tracks", ""),
                             ToolTip="Tracks that are copied into the shot folders (00 EXR Copy)")),
            ui.Label({"Text": "Denoise tracks", "Weight": 0}),
            ui.LineEdit(dict(small(), ID="tracks_denoise", Text=preset(settings, "denoise").get("tracks", ""))),
            ui.Label({"Text": "Script version", "Weight": 0}),
            ui.LineEdit({"ID": "nkversion", "Text": preset(settings, "nuke").get("nkversion", "v01"), "Weight": 0,
                         "MinimumSize": [70, 24], "MaximumSize": [70, 24]}),
            ui.Label({"Text": "Start frame", "Weight": 0}),
            ui.LineEdit({"ID": "start_frame", "Text": str(settings.get("start_frame", 1001)), "Weight": 0,
                         "MinimumSize": [70, 24], "MaximumSize": [70, 24]})]),
        ui.HGroup({"Weight": 0}, [
            ui.Label({"Text": "Neat template", "Weight": 0}),
            ui.LineEdit({"ID": "template_denoise", "Text": preset(settings, "denoise").get("template", ""),
                         "Weight": 1}),
            pick("template_denoise"),
            ui.Label({"ID": "Source", "Text": "", "Weight": 0}),
            ui.Button({"ID": "BtnSave", "Text": "Save for Project", "Weight": 0,
                       "ToolTip": "Save these settings for this Resolve project (also used by VFX Export)"}),
            ui.Button({"ID": "BtnRescan", "Text": "Rescan", "Weight": 0})]),
        ui.Label({"Weight": 0, "WordWrap": True, "Text":
                  "Paths, HiddenOUT, Nuke and the rest come from VFX Export. Run also saves these settings "
                  "for the project."}),
        ui.Label({"ID": "Scope", "Text": "", "Weight": 0}),
        ui.Tree({"ID": "Table", "Weight": 1, "AlternatingRowColors": True, "RootIsDecorated": False}),
        ui.HGroup({"Weight": 0}, [
            ui.Label({"Text": "Selected clip", "Weight": 0}),
            ui.Label({"ID": "SelClip", "Text": "-", "Weight": 0, "MinimumSize": [220, 24]}),
            ui.Label({"Text": "new name", "Weight": 0}),
            ui.LineEdit({"ID": "NewName", "Text": "", "Weight": 1,
                         "PlaceholderText": "<shot>_<track>, e.g. JPT_0001_010_L1"}),
            ui.Button({"ID": "BtnRename", "Text": "Rename in timeline", "Weight": 0,
                       "ToolTip": "Renames the clip in the timeline (all its pieces). The file stays unchanged."})]),
        ui.Label({"ID": "Fix", "Text": "Click a row to see what to do about its warnings.", "Weight": 0,
                  "WordWrap": True, "MinimumSize": [100, 40]}),
        ui.HGroup({"Weight": 0}, steps_ui + [ui.HGap(0, 1)]),
        ui.HGroup({"Weight": 0}, [
            ui.Label({"ID": "Status", "Text": "", "Weight": 1}),
            ui.Button({"ID": "BtnRun", "Text": "Run", "Weight": 0,
                       "ToolTip": "Runs the checked steps for the shots in the table in the background"}),
            ui.Button({"ID": "BtnOverwrite", "Text": "Run + Overwrite", "Weight": 0, "Enabled": False,
                       "ToolTip": "Makes existing denoises and Nuke scripts again. The old ones are kept as .bak_<date>."}),
            ui.Button({"ID": "BtnImport", "Text": "Import results", "Weight": 0,
                       "ToolTip": "VFX Import for the checked steps: copies, denoise track and Nuke renders into the timeline"}),
            ui.Button({"ID": "BtnClose", "Text": "Close", "Weight": 0})]),
    ])])
    items = win_.GetItems()
    tree = items["Table"]
    tree.SetHeaderLabels([c for c, _w in COLUMNS])
    tree.ColumnCount = len(COLUMNS)
    for i, (_c, wdt) in enumerate(COLUMNS):
        tree.ColumnWidth[i] = wdt
    state = {"rows": [], "clips": [], "all": [], "scope": "", "sel": None, "action": None, "source": source}

    def read_fields():
        settings["projectroot"] = items["projectroot"].Text.strip()
        preset(settings, "copy")["tracks"] = items["tracks_copy"].Text.strip()
        preset(settings, "denoise")["tracks"] = items["tracks_denoise"].Text.strip()
        preset(settings, "denoise")["template"] = items["template_denoise"].Text.strip()
        preset(settings, "nuke")["nkversion"] = items["nkversion"].Text.strip() or "v01"
        settings["prepare_steps"] = [pid for pid, _l in PREP_STEPS if items["step_" + pid].Checked]
        try:
            settings["start_frame"] = int(items["start_frame"].Text.strip())
        except ValueError:
            items["start_frame"].Text = str(settings.get("start_frame", 1001))

    def show_source():
        items["Source"].Text = "Settings: " + ("this project" if state["source"] == "projekt" else "default")

    def save_project():
        read_fields()
        path = save_settings(settings, project_settings_path(session.project))
        state["source"] = "projekt"
        show_source()
        return path

    def rescan():
        read_fields()
        clips, all_clips, scope = collect_clips(session, settings)
        state.update(clips=clips, all=all_clips, scope=scope, rows=scan(clips, settings), sel=None)
        tree.Clear()
        for i, r in enumerate(state["rows"]):
            it = tree.NewItem()
            vals = [str(i + 1), r["shot"], r["clip"].get("track") or "", r["role"], r["clip"].get("clip") or "",
                    r["format"], r["cut"], r["handles"], warnings_text(r)]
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
            items["Fix"].Text = "\n".join("{}: {}".format(w["text"], w["fix"]) for w in r["warnings"]) or \
                "No warnings for this clip."

    def act(name):
        def handler(ev=None):
            state["action"] = name
            disp.ExitLoop()
        return handler

    win_.On.Table.ItemClicked = on_click
    win_.On.BtnRescan.Clicked = act("rescan")
    win_.On.BtnSave.Clicked = act("save")
    win_.On.Pick_projectroot.Clicked = act("pick:projectroot")
    win_.On.Pick_template_denoise.Clicked = act("pick:template_denoise")
    win_.On.BtnRename.Clicked = act("rename")
    win_.On.BtnRun.Clicked = act("run")
    win_.On.BtnOverwrite.Clicked = act("run_overwrite")
    win_.On.BtnImport.Clicked = act("import")
    win_.On.BtnClose.Clicked = act("close")
    win_.On.VFXPrepareWin.Close = act("close")

    show_source()
    rescan()
    win_.Show()
    while True:
        state["action"] = None
        disp.RunLoop()
        action = state["action"] or "close"
        if action == "rescan":
            state["warned"] = False
            items["BtnOverwrite"].Enabled = False
            items["BtnRun"].Text = "Run"
            rescan()
            continue
        if action == "save":
            items["Status"].Text = "Saved for project: " + save_project()
            rescan()
            continue
        if action.startswith("pick:"):
            field = action[5:]
            new = pick_for_field(fu, field, items[field].Text.strip(), items["projectroot"].Text.strip(),
                                 [_AsTask(c) for c in state["clips"][:1]])
            if new:
                items[field].Text = new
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
        if action in ("run", "run_overwrite"):
            steps = [pid for pid, _l in PREP_STEPS if items["step_" + pid].Checked]
            if not steps:
                items["Status"].Text = "Check at least one step."
                continue
            overwrite = action == "run_overwrite"
            save_project()
            rescan()
            if not overwrite and not state.get("warned"):
                # Ask inside this window (a second window hung Resolve on 15.12.2026)
                _s, check_tasks = plan_chain(state["clips"], state["all"], settings, steps)
                if existing_tasks(check_tasks):
                    state["warned"] = True
                    items["BtnOverwrite"].Enabled = True
                    items["BtnRun"].Text = "Run, skip existing"
                    items["Status"].Text = ('<span style="color:#ff9a3c"><b>Careful:</b> {}.</span> '
                                            '"Run + Overwrite" makes them again (old ones kept as .bak), '
                                            '"Run, skip existing" leaves them.').format(existing_text(check_tasks))
                    continue
            win_.Hide()
            s2, tasks = plan_chain(state["clips"], state["all"], settings, steps, overwrite)
            report = execute(session, tasks, s2)
            report.info.append("Prepare Shots: {}\nSteps: {}{}\n".format(
                state["scope"], ", ".join(l for p, l in PREP_STEPS if p in steps),
                "\nExisting denoises and Nuke scripts were made again (old ones as .bak)" if overwrite else ""))
            show_popup(g, "VFX Prepare Shots", report.text())
            return report
        if action == "import":
            steps = [pid for pid, _l in PREP_STEPS if items["step_" + pid].Checked]
            ids = import_ids(steps)
            win_.Hide()
            return run_build_track(g, ids or None)
        win_.Hide()
        return None


def run_prepare(g):
    try:
        return show_prepare(g)
    except Exception as exc:
        import traceback
        show_popup(g, "VFX Prepare Shots", "Error: {}\n\n{}".format(exc, traceback.format_exc()))

"""
VFX Panel: schmales, schwebendes Fenster mit Buttons fuer alle VFX-Tools.

Startet ueber Workspace > Scripts > VFX Panel, setzt sich an den rechten Bildschirmrand
und bleibt offen, bis es geschlossen wird. Oben zeigt es live, welche Version der Clip
unter dem Playhead hat und ob es eine neuere gibt.

Wichtig (aus den Abstuerzen vom 04.12.2026): Ein Button-Handler fuehrt nichts selbst aus.
Er merkt sich nur die Aktion und beendet die Event-Schleife. Ausgefuehrt wird danach
ausserhalb des Handlers, dann startet die Schleife neu. So laufen Render-API und
weitere Fenster (Export, Copy Cuts, Popups) nie aus einem Event-Handler heraus.
"""
import json
import os
import time


# --------------------------------------------------------------------------------------
# Einstellungen
# --------------------------------------------------------------------------------------

PANEL_WIDTH = 240
PANEL_HEIGHT = 720          # wird auf die Bildschirmhoehe begrenzt
PANEL_MARGIN = 8            # Abstand zum rechten Rand
STAY_ON_TOP = True          # Panel bleibt ueber dem Resolve-Fenster ...
ONLY_OVER_RESOLVE = True    # ... aber nur solange Resolve vorne ist (Nuke & Co. liegen dann darueber)
FOCUS_INTERVAL_MS = 400     # wie oft geprueft wird, welches Programm vorne ist
LIVE_INFO = True            # Info zum Clip unter dem Playhead automatisch aktualisieren
LIVE_INTERVAL_MS = 1500     # wie oft
VERSION_CACHE_SEC = 10      # so lange wird ein Versionsordner nicht neu eingelesen (Netzlaufwerk schonen)

# (ID, Beschriftung, Tooltip) pro Gruppe. Die Aktion steht in panel_actions().
PANEL_GROUPS = [
    ("Versions", [
        ("up", "Version Up", "Selected clips, otherwise the clip under the playhead, one version up"),
        ("down", "Version Down", "Selected clips, otherwise the clip under the playhead, one version down"),
        ("latest", "Version Latest", "Selected clips, otherwise the clip under the playhead, to the latest version"),
        ("latest_all", "Latest whole timeline", "All video tracks to the latest version"),
        ("status_all", "Status whole timeline", "Shows which clips are outdated, changes nothing"),
    ]),
    ("View", [
        ("wipe", "Wipe on / off", "Crops the right half of the VFX clips, plate below"),
        ("names", "Clip names whole timeline", "Name timeline clips like Nuke Studio"),
    ]),
    ("Export", [
        ("prepare", "Prepare Shots ...", "Scan the timeline, fix names, run Copy, Denoise, Nuke scripts and render in one go"),
        ("export", "VFX Export ...", "Window with all exports (EXR Copy, Denoise, Nuke Script, Review, Delivery, Nuke Render)"),
        ("build_track", "VFX Import ...", "Put export results (Copy, Denoise, Nuke Render, Delivery) from the shot folders into the timeline"),
        ("copycuts", "Copy Cuts ...", "Transfer the cuts of one track onto a long reference file"),
    ]),
    ("Color", [
        ("color_apply", "Color Setup", "ACES 2.0, output Rec.709 SDR in the current project"),
        ("color_show", "Color Show", "Show the current color settings, changes nothing"),
        ("color_save", "Color Save as Default", "Save this project's color settings as default"),
    ]),
]


# Aktion -> installiertes Menue-Skript. Das Panel fuehrt bei jedem Klick die Datei frisch aus,
# damit ein Update der Skripte sofort greift, ohne das Panel neu zu oeffnen.
ACTION_SCRIPTS = {
    "up": "VFX/Version Up.py", "down": "VFX/Version Down.py", "latest": "VFX/Version Latest.py",
    "latest_all": "VFX/Version Latest (whole timeline).py", "status_all": "VFX/Version Status (whole timeline).py",
    "wipe": "VFX/Wipe on-off.py", "names": "VFX/Clip Names (whole timeline).py", "export": "VFX/Export.py",
    "copycuts": "VFX/Copy Cuts.py", "build_track": "VFX/Import.py", "prepare": "VFX/Prepare Shots.py", "color_apply": "VFX/Color Setup.py",
    "color_show": "VFX/Color Show.py", "color_save": "VFX/Color Save as Default.py",
}
HOST_GLOBALS = ("resolve", "fusion", "fu", "bmd", "app", "comp", "composition", "__builtins__")


def script_dir(g):
    here = g.get("__file__")
    if here and os.path.isfile(here):
        return os.path.dirname(os.path.abspath(here))
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Blackmagic Design", "DaVinci Resolve", "Support", "Fusion", "Scripts", "Utility")


def run_installed(g, bid, fallback):
    """Installiertes Skript frisch ausfuehren, sonst die eingebaute Fassung."""
    path = os.path.join(script_dir(g), *ACTION_SCRIPTS.get(bid, "").split("/"))
    if not ACTION_SCRIPTS.get(bid) or not os.path.isfile(path):
        return fallback(g)
    with open(path, "r", encoding="utf-8") as fh:
        code = compile(fh.read(), path, "exec")
    env = dict((k, g[k]) for k in HOST_GLOBALS if k in g)
    env.update({"__name__": "__main__", "__file__": path})
    exec(code, env)


def panel_actions():
    return {
        "up": lambda g: run(g, "up", "auto"),
        "down": lambda g: run(g, "down", "auto"),
        "latest": lambda g: run(g, "latest", "auto"),
        "latest_all": lambda g: run(g, "latest", "all"),
        "status_all": lambda g: run(g, "status", "all"),
        "wipe": lambda g: run(g, "wipe"),
        "names": lambda g: run(g, "names", "all"),
        "export": run_window,
        "copycuts": run_copycuts,
        "build_track": run_build_track,
        "prepare": run_prepare,
        "color_apply": lambda g: run_color(g, "apply"),
        "color_show": lambda g: run_color(g, "show"),
        "color_save": lambda g: run_color(g, "save"),
    }


# --------------------------------------------------------------------------------------
# Position: rechter Bildschirmrand, letzte Position wird gemerkt
# --------------------------------------------------------------------------------------

def panel_settings_file():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Blackmagic Design", "DaVinci Resolve", "Support", "VFX Tools", "vfx_panel.json")


def load_panel_settings():
    try:
        with open(panel_settings_file(), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_panel_settings(data):
    try:
        path = panel_settings_file()
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
    except Exception:
        pass


def work_area():
    """Arbeitsbereich des Hauptbildschirms ohne Taskleiste in Qt-Koordinaten: (links, oben, rechts, unten).

    Windows liefert echte Pixel, Qt (und damit Geometry) rechnet bei Skalierung in logischen Pixeln.
    Bei 4K mit 150 % ist der Bildschirm fuer Qt also nur 2560 breit. Deshalb durch DPI/96 teilen."""
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        old_ctx = None
        try:
            user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            # Echte Pixel abfragen, egal wie der Prozess eingestellt ist (PER_MONITOR_AWARE_V2 = -4)
            old_ctx = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            old_ctx = None
        rect = wintypes.RECT()
        ok = user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
        try:
            dpi = int(user32.GetDpiForSystem()) or 96
        except Exception:
            dpi = 96
        if old_ctx:
            try:
                user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(old_ctx))
            except Exception:
                pass
        if ok:
            return scale_area((rect.left, rect.top, rect.right, rect.bottom), dpi)
    except Exception:
        pass
    return 0, 0, 1920, 1040


class ResolveFocus(object):
    """Panel nur ueber Resolve: liegt ein anderes Programm vorne, kommt das Panel nach hinten,
    ist Resolve (oder eins seiner Fenster) wieder vorne, liegt es wieder oben (21.12.2026, Min).
    Nur Windows, sonst tut es nichts."""
    HWND_TOPMOST, HWND_NOTOPMOST, HWND_BOTTOM = -1, -2, 1
    FLAGS = 0x0001 | 0x0002 | 0x0010  # SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE

    def __init__(self, title):
        self.title = title
        self.hwnd = None
        self.pid = None
        self.on_top = None
        self.ok = os.name == "nt"
        self.tries = 0

    def _api(self):
        import ctypes
        from ctypes import wintypes
        return ctypes, wintypes, ctypes.windll.user32, ctypes.windll.kernel32

    def _exe(self, pid):
        ctypes, wintypes, user32, kernel32 = self._api()
        h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).lower()
            return ""
        finally:
            kernel32.CloseHandle(h)

    def _pid_of(self, hwnd):
        ctypes, wintypes, user32, _k = self._api()
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        return int(pid.value)

    def find(self):
        """Panel-Fenster: sichtbares Fenster mit dem Panel-Titel, das zu Resolve gehoert."""
        ctypes, wintypes, user32, _k = self._api()
        found = []
        proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _lp):
            if user32.IsWindowVisible(hwnd):
                n = user32.GetWindowTextLengthW(hwnd)
                if n == len(self.title):
                    buf = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(hwnd, buf, n + 1)
                    if buf.value == self.title:
                        pid = self._pid_of(hwnd)
                        if "resolve" in self._exe(pid):
                            found.append((hwnd, pid))
            return True
        user32.EnumWindows(proto(cb), 0)
        if found:
            self.hwnd, self.pid = found[0]
        return self.hwnd

    def tick(self):
        if not self.ok:
            return
        try:
            if not self.hwnd:
                self.tries += 1
                if self.tries > 20 or not self.find():
                    if self.tries > 20:
                        self.ok = False
                        panel_log("Focus: panel window not found, stays on top of everything")
                    return
                panel_log("Focus: panel window found")
            ctypes, wintypes, user32, _k = self._api()
            fg = user32.GetForegroundWindow()
            if not fg:
                return
            want = self._pid_of(fg) == self.pid
            if want == self.on_top:
                return
            user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                            ctypes.c_int, ctypes.c_int, ctypes.c_uint]
            if want:
                user32.SetWindowPos(self.hwnd, wintypes.HWND(self.HWND_TOPMOST), 0, 0, 0, 0, self.FLAGS)
            else:
                user32.SetWindowPos(self.hwnd, wintypes.HWND(self.HWND_NOTOPMOST), 0, 0, 0, 0, self.FLAGS)
                user32.SetWindowPos(self.hwnd, wintypes.HWND(self.HWND_BOTTOM), 0, 0, 0, 0, self.FLAGS)
            self.on_top = want
        except Exception as exc:
            self.ok = False
            panel_log("Focus: off after error {}".format(exc))


def scale_area(area, dpi):
    f = 96.0 / (dpi or 96)
    return tuple(int(round(v * f)) for v in area)


def panel_log(text):
    """Kurzes Protokoll neben den Einstellungen, zum Nachsehen wenn das Panel nicht erscheint."""
    try:
        path = os.path.join(os.path.dirname(panel_settings_file()), "vfx_panel.log")
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        if os.path.isfile(path) and os.path.getsize(path) > 200000:
            os.remove(path)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("{}  {}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except Exception:
        pass


def default_geometry(area=None):
    left, top, right, bottom = area or work_area()
    height = min(PANEL_HEIGHT, max(300, bottom - top - 60))
    x = right - PANEL_WIDTH - PANEL_MARGIN - 16   # 16: Fensterrahmen
    y = top + 40                                  # Platz fuer die Titelleiste
    return [x, y, PANEL_WIDTH, height]


def _geometry_list(value):
    """UIManager liefert Geometry je nach Version als Liste oder als Dict {1: x, 2: y, ...}."""
    if value is None:
        return None
    if isinstance(value, dict):
        try:
            value = [value[k] for k in sorted(value)]
        except Exception:
            return None
    try:
        out = [int(v) for v in list(value)[:4]]
    except Exception:
        return None
    return out if len(out) == 4 and out[2] > 50 and out[3] > 50 else None


def start_geometry(saved, area=None):
    """Gespeicherte Position nur nehmen, wenn sie noch auf dem Bildschirm liegt."""
    geo = _geometry_list(saved)
    left, top, right, bottom = area or work_area()
    if geo and left - 50 <= geo[0] <= right - 100 and top - 50 <= geo[1] <= bottom - 100:
        return geo
    return default_geometry((left, top, right, bottom))


# --------------------------------------------------------------------------------------
# Live-Info zum Clip unter dem Playhead
# --------------------------------------------------------------------------------------

class VersionCache(object):
    def __init__(self, seconds=VERSION_CACHE_SEC, clock=time.time):
        self.seconds, self.clock, self.data = seconds, clock, {}

    def versions(self, media):
        key = media.key()
        hit = self.data.get(key)
        now = self.clock()
        if hit and now - hit[0] < self.seconds:
            return hit[1]
        vers = find_versions(media)
        self.data[key] = (now, vers)
        return vers


def clip_info(session, item, cache=None):
    """Zeilen fuer die Info-Anzeige und ein Zustand: 'none', 'plain', 'latest', 'old'."""
    if item is None:
        return ["No clip under the playhead"], "none"
    try:
        name = item.GetName()
    except Exception:
        name = "?"
    lines = [name]
    try:
        ttype, idx = item.GetTrackTypeAndIndex()[:2]
        tname = ""
        try:
            tname = session.timeline.GetTrackName(ttype, idx) or ""
        except Exception:
            pass
        lines.append("Track V{}{}".format(idx, "  " + tname if tname else ""))
    except Exception:
        pass
    media = session.media_of(item)
    if media is None:
        lines.append("no file")
        return lines, "plain"
    versions = (cache.versions(media) if cache else find_versions(media)) or []
    if not versions:
        lines.append("no versions found")
        return lines, "plain"
    cur = next((v.number for v in versions if v.media.key() == media.key()), None)
    latest = versions[-1].number
    takes = 0
    try:
        takes = int(item.GetTakesCount() or 0)
    except Exception:
        pass
    lines.append("Version v{:02d} of {}".format(cur, ", ".join("v{:02d}".format(v.number) for v in versions[-6:]))
                 if cur is not None else "Version unknown")
    if takes:
        lines.append("{} takes in the clip".format(takes))
    if cur is not None and cur < latest:
        lines.append("Newer version: v{:02d}".format(latest))
        return lines, "old"
    lines.append("Latest version")
    return lines, "latest"


def info_html(lines, state):
    color = {"old": "#ff9a3c", "latest": "#7fd37f"}.get(state)
    out = []
    for i, line in enumerate(lines):
        line = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        if i == 0:
            line = "<b>{}</b>".format(line)
        if color and i == len(lines) - 1:
            line = '<span style="color:{}"><b>{}</b></span>'.format(color, line)
        out.append(line)
    return "<br>".join(out)


# --------------------------------------------------------------------------------------
# Fenster
# --------------------------------------------------------------------------------------

def show_panel(g):
    resolve = get_resolve(g)
    fu = g.get("fusion") or g.get("fu") or resolve.Fusion()
    ui = fu.UIManager
    disp = g["bmd"].UIDispatcher(ui)
    settings = load_panel_settings()
    actions = panel_actions()
    cache = VersionCache()

    content = [
        ui.Label({"ID": "Info", "Text": "", "WordWrap": True, "Weight": 0, "MinimumSize": [100, 92],
                  "Alignment": {"AlignTop": True, "AlignLeft": True}}),
        ui.HGroup({"Weight": 0}, [
            ui.CheckBox({"ID": "Live", "Text": "Live", "Checked": bool(settings.get("live", LIVE_INFO)), "Weight": 1}),
            ui.Button({"ID": "Refresh", "Text": "Info", "Weight": 0, "ToolTip": "Refresh info now"}),
        ]),
    ]
    button_ids = []
    for title, buttons in PANEL_GROUPS:
        content.append(ui.Label({"Text": "<b>{}</b>".format(title), "Weight": 0}))
        for bid, text, tip in buttons:
            content.append(ui.Button({"ID": "Btn_" + bid, "Text": text, "ToolTip": tip, "Weight": 0,
                                      "MinimumSize": [100, 26]}))
            button_ids.append(bid)
    content += [
        ui.VGap(0, 1),
        ui.Label({"ID": "Status", "Text": "", "WordWrap": True, "Weight": 0}),
        ui.Button({"ID": "BtnClose", "Text": "Close Panel", "Weight": 0}),
    ]
    area = work_area()
    geo = start_geometry(settings.get("geometry"), area)
    panel_log("Start, screen {} panel {}".format(area, geo))
    props = {"ID": "VFXPanel", "WindowTitle": "VFX", "Geometry": geo}
    if STAY_ON_TOP:
        props["WindowFlags"] = {"Window": True, "WindowStaysOnTopHint": True}
    win = disp.AddWindow(props, [ui.VGroup({"Spacing": 4}, content)])
    items = win.GetItems()
    state = {"action": None, "closed": False, "busy": False}

    def update_info(ev=None):
        if state["busy"]:
            return
        try:
            session = ResolveSession(get_resolve(g))
            item = session.versioned_under_playhead() or session.timeline.GetCurrentVideoItem()
            lines, kind = clip_info(session, item, cache)
            text = info_html(lines, kind)
        except Exception as exc:
            text = "<i>{}</i>".format(str(exc).replace("<", "&lt;"))
        if items["Info"].Text != text:
            items["Info"].Text = text

    def make_handler(bid):
        def handler(ev):
            # Nur merken, ausgefuehrt wird nach RunLoop (siehe Kopf der Datei)
            if state["busy"]:
                return
            state["action"] = bid
            disp.ExitLoop()
        return handler

    def close(ev=None):
        state["closed"] = True
        disp.ExitLoop()

    def window_closed(ev=None):
        # Also comes when Resolve quits. Then no more calls into the UI after the loop:
        # on 21.12.2026 Resolve hung twice while quitting with the panel open (it waited for the
        # script, the script waited for Resolve). Geometry is saved during work instead.
        state["window_closed"] = True
        close()

    for bid in button_ids:
        getattr(win.On, "Btn_" + bid).Clicked = make_handler(bid)
    win.On.Refresh.Clicked = update_info
    win.On.BtnClose.Clicked = close
    win.On.VFXPanel.Close = window_closed

    timer = None
    try:
        timer = ui.Timer({"ID": "VFXPanelTimer", "Interval": LIVE_INTERVAL_MS, "SingleShot": False})

        def tick(ev):
            if items["Live"].Checked:
                update_info()
            remember_soon()
        disp.On.VFXPanelTimer.Timeout = tick
    except Exception as exc:
        panel_log("No timer: {}".format(exc))
        timer = None

    focus = ResolveFocus("VFX") if (STAY_ON_TOP and ONLY_OVER_RESOLVE) else None
    focus_timer = None
    if focus is not None and focus.ok:
        try:
            focus_timer = ui.Timer({"ID": "VFXPanelFocus", "Interval": FOCUS_INTERVAL_MS, "SingleShot": False})
            disp.On.VFXPanelFocus.Timeout = lambda ev: focus.tick()
        except Exception as exc:
            panel_log("No focus timer: {}".format(exc))
            focus_timer = None

    def set_enabled(on):
        for bid in button_ids:
            try:
                items["Btn_" + bid].Enabled = on
            except Exception:
                pass

    def remember_soon():
        """Save position and Live now and then while the panel is open (not only at the end)."""
        now = time.time()
        if now - state.get("saved_at", 0) < 5:
            return
        state["saved_at"] = now
        try:
            geo_now = _geometry_list(win.Geometry)
            live = bool(items["Live"].Checked)
        except Exception:
            return
        if (geo_now, live) != state.get("saved"):
            state["saved"] = (geo_now, live)
            data = load_panel_settings()
            if geo_now:
                data["geometry"] = geo_now
            data["live"] = live
            save_panel_settings(data)

    def remember():
        try:
            geo_now = _geometry_list(win.Geometry)
        except Exception:
            geo_now = None
        data = load_panel_settings()
        if geo_now:
            data["geometry"] = geo_now
        try:
            data["live"] = bool(items["Live"].Checked)
        except Exception:
            pass
        save_panel_settings(data)

    update_info()
    win.Show()
    try:
        stray = 0
        while True:
            state["action"] = None
            _timer(timer, "Start")
            _timer(focus_timer, "Start")
            try:
                disp.RunLoop()
            except KeyError as exc:
                # A late event of a window that is already gone (KeyError 'On' in Dispatch, 15.12.2026).
                # Ignore it and keep the panel alive instead of ending in an error popup.
                stray += 1
                panel_log("Ignored stray event {}: {}".format(stray, exc))
                _timer(timer, "Stop")
                _timer(focus_timer, "Stop")
                if stray < 20 and not state["closed"]:
                    continue
                raise
            if state.get("window_closed"):
                panel_log("End (window closed, maybe Resolve quits: no more UI calls)")
                return
            _timer(timer, "Stop")
            _timer(focus_timer, "Stop")
            if state["closed"] or not state["action"]:
                panel_log("End ({})".format("closed" if state["closed"] else "loop ended without action"))
                break
            bid = state["action"]
            label = next(t for _g, bs in PANEL_GROUPS for b, t, _tip in bs if b == bid)
            state["busy"] = True
            set_enabled(False)
            items["Status"].Text = label + " ..."
            panel_log("Action " + bid)
            try:
                run_installed(g, bid, actions[bid])
                items["Status"].Text = "{}: done ({})".format(label, time.strftime("%H:%M"))
            except Exception as exc:
                import traceback
                panel_log("Error {}: {}".format(bid, traceback.format_exc()))
                items["Status"].Text = "{}: error".format(label)
                show_popup(g, "VFX Panel", "{}: {}\n\n{}".format(label, exc, traceback.format_exc()))
            state["busy"] = False
            set_enabled(True)
            cache.data.clear()
            update_info()
    finally:
        if not state.get("window_closed"):
            remember()
            win.Hide()


def _timer(timer, method):
    if timer is None:
        return
    try:
        getattr(timer, method)()
    except Exception:
        pass


def run_panel(g):
    try:
        show_panel(g)
    except Exception as exc:
        import traceback
        panel_log("Error: " + traceback.format_exc())
        show_popup(g, "VFX Panel", "Error: {}\n\n{}".format(exc, traceback.format_exc()))

run_panel(globals())
