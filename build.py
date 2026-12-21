# -*- coding: utf-8 -*-
"""Erzeugt die eigenstaendigen Menue-Skripte fuer Workspace > Scripts in dist/Utility.
VFX Panel liegt direkt in Utility, alle anderen im Unterordner VFX (Untermenue in Resolve)."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "src")
OUT = os.path.join(HERE, "dist", "Utility")

# Dateiname: (Module, Aufruf, Beschreibung)
SCRIPTS = {
    "VFX Panel.py": (["vfx_versions_core", "vfx_exportwin", "vfx_copycuts", "vfx_color", "vfx_buildtrack", "vfx_prepare", "vfx_panel"],
                     "run_panel(globals())",
                     "floating panel with buttons for all VFX tools, live info for the clip under the playhead"),
    "VFX/Version Up.py": (["vfx_versions_core"], "run(globals(), 'up', 'auto')",
                          "selected clips, otherwise the clip under the playhead"),
    "VFX/Version Down.py": (["vfx_versions_core"], "run(globals(), 'down', 'auto')",
                            "selected clips, otherwise the clip under the playhead"),
    "VFX/Version Latest.py": (["vfx_versions_core"], "run(globals(), 'latest', 'auto')",
                              "selected clips, otherwise the clip under the playhead"),
    "VFX/Version Latest (whole timeline).py": (["vfx_versions_core"], "run(globals(), 'latest', 'all')",
                                               "all video tracks of the timeline"),
    "VFX/Version Status (whole timeline).py": (["vfx_versions_core"], "run(globals(), 'status', 'all')",
                                               "all video tracks of the timeline, changes nothing"),
    "VFX/Wipe on-off.py": (["vfx_versions_core"], "run(globals(), 'wipe')",
                           "selected clips, otherwise all VFX clips: crop the right half, plate below"),
    "VFX/Clip Names (whole timeline).py": (["vfx_versions_core"], "run(globals(), 'names', 'all')",
                                           "all clips: name without frame numbers and extension"),
    "VFX/Export.py": (["vfx_versions_core", "vfx_exportwin"], "run_window(globals())",
                      "window with all exports (EXR Copy, Denoise, Nuke Script, Review, Delivery, Nuke Render, Thumbnails)"),
    "VFX/Import.py": (["vfx_versions_core", "vfx_exportwin", "vfx_buildtrack"], "run_build_track(globals())",
                      "export results (Copy, Denoise, Nuke Render, Delivery) frame accurate into the timeline"),
    "VFX/Prepare Shots.py": (["vfx_versions_core", "vfx_exportwin", "vfx_buildtrack", "vfx_prepare"], "run_prepare(globals())",
                             "scan the timeline, fix names, run Copy, Denoise, Nuke scripts and render in one go"),
    "VFX/Copy Cuts.py": (["vfx_versions_core", "vfx_exportwin", "vfx_copycuts"], "run_copycuts(globals())",
                         "transfer the cuts of one track onto a long reference file, new track"),
    "VFX/Color Setup.py": (["vfx_versions_core", "vfx_color"], "run_color(globals(), 'apply')",
                           "current project: ACES 2.0, ACEScct, output Rec.709 SDR"),
    "VFX/Color Save as Default.py": (["vfx_versions_core", "vfx_color"], "run_color(globals(), 'save')",
                                     "saves the color settings of the current project as default"),
    "VFX/Color Show.py": (["vfx_versions_core", "vfx_color"], "run_color(globals(), 'show')",
                          "shows the color settings of the current project, changes nothing"),
}

HEADER = '''# -*- coding: utf-8 -*-
# {name}
# Acts on: {desc}
# Generated from src/, edit there and run build.py.
'''


def load(module):
    with open(os.path.join(SRC, module + ".py"), "r", encoding="utf-8") as fh:
        text = fh.read()
    text = text.replace("# -*- coding: utf-8 -*-\n", "", 1)
    return "\n".join(l for l in text.splitlines() if "BUILD:STRIP" not in l)


def main():
    os.makedirs(os.path.join(OUT, "VFX"), exist_ok=True)
    for folder in (OUT, os.path.join(OUT, "VFX")):
        for old in os.listdir(folder):
            if old.endswith(".py"):
                os.remove(os.path.join(folder, old))
    for name, (modules, call, desc) in SCRIPTS.items():
        body = HEADER.format(name=os.path.splitext(os.path.basename(name))[0], desc=desc)
        body += "\n\n".join(load(m) for m in modules)
        body += "\n\n" + call + "\n"
        with open(os.path.join(OUT, name), "w", encoding="utf-8", newline="\r\n") as fh:
            fh.write(body)
        print("written:", name)


if __name__ == "__main__":
    main()
