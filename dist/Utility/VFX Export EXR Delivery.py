# -*- coding: utf-8 -*-
# VFX Export EXR Delivery
# Wirkt auf: markierte Clips, sonst alle VFX-Clips der Timeline
# Automatisch erzeugt aus src/, bitte dort aendern und build.py laufen lassen.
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
            problem = "neue Version deckt den Schnitt nicht ab (braucht {}-{}, hat {}-{})".format(
                new_media.first + start, new_media.first + end, new_media.first, new_media.last)
        else:
            gaps = [f for f in new_media.missing
                    if new_media.first + start <= f <= new_media.first + end]
            if gaps:
                problem = "{} fehlende Frames im Schnittbereich (z.B. {})".format(len(gaps), gaps[0])
    return start, end, problem


# --------------------------------------------------------------------------------------
# Resolve-Teil
# --------------------------------------------------------------------------------------

class Report(object):
    def __init__(self, title, headings=("Geaendert", "Uebersprungen")):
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
            lines.append("Fehler ({}):".format(len(self.errors)))
            lines += ["  " + s for s in self.errors]
        if not (self.done or self.skipped or self.errors):
            lines.append("Keine VFX-Clips gefunden. Clip unter dem Playhead oder Clips markieren.")
        return "\n".join(lines)


class ResolveSession(object):
    def __init__(self, resolve):
        self.resolve = resolve
        self.project = resolve.GetProjectManager().GetCurrentProject()
        if not self.project:
            raise RuntimeError("Kein Projekt offen.")
        self.timeline = self.project.GetCurrentTimeline()
        if not self.timeline:
            raise RuntimeError("Keine Timeline offen.")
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
            raise RuntimeError("Import fehlgeschlagen: " + media.pattern())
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
        return [cur] if cur else []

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
            report.skipped.append("{}: Spur gesperrt".format(name))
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
            what = {"up": "keine hoehere Version", "down": "keine niedrigere Version"}.get(
                action, "schon aktuell")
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
            msg += " [Achtung: {}]".format(problem)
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
            return bool(ok), "Take {} gewaehlt".format(idx) if ok else "Take-Wechsel fehlgeschlagen"
        attempts = []
        if first_frame:
            attempts.append((first_frame + start, first_frame + end))
        attempts.append((start, end))
        fallback = None
        last_error = "AddTake fehlgeschlagen"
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
            return True, "Achtung Timing: Offset {} statt {}".format(fallback[1], expected_left)
        return False, last_error

    @staticmethod
    def _add_and_select(item, new_mpi, start, end):
        if not item.AddTake(new_mpi, start, end):
            return False, "AddTake fehlgeschlagen", None
        idx = item.GetTakesCount()
        if not item.SelectTakeByIndex(idx):
            return False, "neuer Take {} nicht waehlbar".format(idx), None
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
            note += ", wirkt auf {} Verwendungen".format(usage)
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
            return selected, "markierte Clips"
        out = []
        for item in self.items_for_scope("all"):
            media = self.media_of(item)
            if media is not None and find_versions(media):
                out.append(item)
        return out, "alle VFX-Clips der Timeline"

    def name_item(self, item, report):
        media = self.media_of(item)
        if media is None:
            return
        new = display_name(media)
        old = item.GetName()
        if old == new:
            report.skipped.append("{}: schon richtig".format(new))
        elif self._rename(item, new):
            report.done.append("{} -> {}".format(old, new))
        else:
            report.errors.append("{}: Umbenennen fehlgeschlagen".format(old))

    def wipe(self, report):
        items, scope = self.vfx_items()
        if not items:
            report.info.append("Keine VFX-Clips gefunden. Clips markieren oder VFX-Versionen in die Timeline legen.")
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
        report.headings = ("Wipe an" if turn_on else "Wipe aus", "Uebersprungen")
        for item in items:
            if self._is_locked(item):
                report.skipped.append("{}: Spur gesperrt".format(item.GetName()))
                continue
            ok = False
            try:
                ok = item.SetProperty("CropRight", value)
            except Exception:
                ok = False
            if not ok and hasattr(item, "SetProperties"):
                ok = item.SetProperties({"CropRight": value})
            (report.done if ok else report.errors).append(item.GetName())
        report.info.append("Auswahl: {}\n".format(scope))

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
            report.done.append("{}: v{:02d} aktiv, neueste v{:02d}".format(item.GetName(), cur, latest))
        else:
            report.skipped.append("{}: aktuell (v{:02d})".format(item.GetName(), cur or latest))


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


TITLES = {"up": "VFX Version hoch", "down": "VFX Version runter", "latest": "VFX neueste Version",
          "status": "VFX Versionsstatus", "names": "VFX Clipnamen", "wipe": "VFX Wipe"}


def run(g, action, scope="auto"):
    title = TITLES.get(action, "VFX Versions")
    report = Report(title, ("Veraltet", "Aktuell") if action == "status" else ("Geaendert", "Uebersprungen"))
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
             and not any("Achtung" in d for d in report.done))
    if quiet:
        print("[{}]\n{}".format(title, report.text()))
    else:
        if action == "status" and not report.errors:
            head = "" if report.done else "Alle VFX-Clips sind aktuell.\n\n"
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
Export-Teil: Review-MOVs pro Clip rendern und EXR-Shots als Kopie in einen Output-Ordner legen.
Nachgebaut nach Mins Nuke-Studio-Presets:
  03_MOV_previews_H264 / 08_MOV_previews_for_EDIT -> {projectroot}/OUT/{DD}-{MM}-{YYYY}_VFX-review/{clip}.mov
  04_EXR_delivery                                -> {projectroot}/OUT/{DD}-{MM}-{YYYY}_delivery/{clip}/{filename}
"""
import datetime
import os
import subprocess
import tempfile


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
    """{clip} wie in Nuke Studio."""
    return display_name(media)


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
    return session.vfx_items()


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

run_export(globals(), 'delivery')
