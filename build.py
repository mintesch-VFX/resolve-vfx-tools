# -*- coding: utf-8 -*-
"""Erzeugt die eigenstaendigen Menue-Skripte fuer Workspace > Scripts in dist/Utility."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "src")
OUT = os.path.join(HERE, "dist", "Utility")

# Dateiname: (Module, Aufruf, Beschreibung)
SCRIPTS = {
    "VFX Panel.py": (["vfx_versions_core", "vfx_exportwin", "vfx_copycuts", "vfx_color", "vfx_denoiseplace", "vfx_panel"],
                     "run_panel(globals())",
                     "schwebendes Panel mit Buttons fuer alle VFX-Tools, Live-Info zum Clip unter dem Playhead"),
    "VFX Version Up.py": (["vfx_versions_core"], "run(globals(), 'up', 'auto')",
                          "markierte Clips, sonst Clip unter dem Playhead"),
    "VFX Version Down.py": (["vfx_versions_core"], "run(globals(), 'down', 'auto')",
                            "markierte Clips, sonst Clip unter dem Playhead"),
    "VFX Version Latest.py": (["vfx_versions_core"], "run(globals(), 'latest', 'auto')",
                              "markierte Clips, sonst Clip unter dem Playhead"),
    "VFX Version Latest (ganze Timeline).py": (["vfx_versions_core"], "run(globals(), 'latest', 'all')",
                                               "alle Videospuren der Timeline"),
    "VFX Version Status (ganze Timeline).py": (["vfx_versions_core"], "run(globals(), 'status', 'all')",
                                               "alle Videospuren der Timeline, aendert nichts"),
    "VFX Wipe an-aus.py": (["vfx_versions_core"], "run(globals(), 'wipe')",
                           "markierte Clips, sonst alle VFX-Clips: rechte Haelfte weg, darunter die Plate"),
    "VFX Clipnamen (ganze Timeline).py": (["vfx_versions_core"], "run(globals(), 'names', 'all')",
                                           "alle Clips: Name ohne Frame-Nummern und Endung"),
    "VFX Export Review MOVs.py": (["vfx_versions_core", "vfx_export"], "run_export(globals(), 'review')",
                                  "markierte Clips, sonst alle VFX-Clips der Timeline"),
    "VFX Export EXR Delivery.py": (["vfx_versions_core", "vfx_export"], "run_export(globals(), 'delivery')",
                                   "markierte Clips, sonst alle VFX-Clips der Timeline"),
    "VFX Export.py": (["vfx_versions_core", "vfx_exportwin"], "run_window(globals())",
                      "Fenster mit allen Exporten (EXR Copy, Denoise, Nuke-Skript, Review, Delivery, Thumbnails)"),
    "VFX Denoise einsetzen.py": (["vfx_versions_core", "vfx_exportwin", "vfx_denoiseplace"], "run_place_denoise(globals())",
                                 "Denoise-Sequenzen aus den Shot-Ordnern framegenau auf Spur <Spur>_denoise ueber das Original"),
    "VFX Copy Cuts.py": (["vfx_versions_core", "vfx_exportwin", "vfx_copycuts"], "run_copycuts(globals())",
                         "Schnitte einer Spur auf ein langes Referenz-File uebertragen, neue Spur"),
    "VFX Farbe Setup.py": (["vfx_versions_core", "vfx_color"], "run_color(globals(), 'apply')",
                           "aktuelles Projekt: ACES 2.0, ACEScct, Output Rec.709 SDR"),
    "VFX Farbe als Standard speichern.py": (["vfx_versions_core", "vfx_color"], "run_color(globals(), 'save')",
                                            "speichert die Farbeinstellungen des aktuellen Projekts als Standard"),
    "VFX Farbe anzeigen.py": (["vfx_versions_core", "vfx_color"], "run_color(globals(), 'show')",
                              "zeigt die Farbeinstellungen des aktuellen Projekts, aendert nichts"),
}

HEADER = '''# -*- coding: utf-8 -*-
# {name}
# Wirkt auf: {desc}
# Automatisch erzeugt aus src/, bitte dort aendern und build.py laufen lassen.
'''


def load(module):
    with open(os.path.join(SRC, module + ".py"), "r", encoding="utf-8") as fh:
        text = fh.read()
    text = text.replace("# -*- coding: utf-8 -*-\n", "", 1)
    return "\n".join(l for l in text.splitlines() if "BUILD:STRIP" not in l)


def main():
    os.makedirs(OUT, exist_ok=True)
    for old in os.listdir(OUT):
        if old.startswith("VFX ") and old.endswith(".py"):
            os.remove(os.path.join(OUT, old))
    for name, (modules, call, desc) in SCRIPTS.items():
        body = HEADER.format(name=os.path.splitext(name)[0], desc=desc)
        body += "\n\n".join(load(m) for m in modules)
        body += "\n\n" + call + "\n"
        with open(os.path.join(OUT, name), "w", encoding="utf-8", newline="\r\n") as fh:
            fh.write(body)
        print("geschrieben:", name)


if __name__ == "__main__":
    main()
