# -*- coding: utf-8 -*-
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

from vfx_versions_core import Report, get_resolve, show_popup  # BUILD:STRIP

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
