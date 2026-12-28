# Resolve VFX Tools

Nuke Studio workflows for DaVinci Resolve Studio: version VFX clips up and down, export copies, denoise, Nuke scripts,
review MOVs and deliveries, and bring the results back into the timeline.
Built against the scripting docs of the installed version (Resolve 21.1.2).

## Menu entries (Workspace > Scripts)

Only **VFX Panel** sits directly in the menu, all other scripts are in the **VFX** submenu.

| Script | Acts on |
|---|---|
| **VFX Panel** | floating window at the right screen edge with buttons for all tools (see below) |
| VFX > Version Up / Down / Latest | selected clips, otherwise the clip under the playhead |
| VFX > Version Latest (whole timeline) | all video tracks |
| VFX > Version Status (whole timeline) | only shows which clips are outdated, changes nothing |
| VFX > Wipe on-off, Clip Names (whole timeline) | see below |
| VFX > **Prepare Shots** | scan table of all shots with warnings, rename clips, then Copy, Denoise, Nuke scripts and render in one run (see below) |
| VFX > **Export** | window with all exports, paths editable with tokens (see below) |
| VFX > **Import** | puts export results (Copy, Denoise, Nuke Render, Delivery) frame accurate into the timeline |
| VFX > **Copy Cuts** | transfers the cuts of one track onto a long reference file (like Copy Cuts in Nuke Studio) |
| VFX > Color Setup / Color Show / Color Save as Default | see color management |

Several clips at once: select clips in the timeline (e.g. a whole track), then Up, Down or Latest.

## VFX Panel

Workspace > Scripts > **VFX Panel** opens a narrow window at the right screen edge that stays open while you work.
Buttons for Version Up/Down/Latest, Latest and Status of the whole timeline, Wipe, Clip Names, VFX Export,
VFX Import, Copy Cuts and the three color scripts.

* At the top it shows the clip under the playhead live: name, track, active version, available versions, and
  orange if there is a newer one ("Live" checkbox, otherwise the "Info" button).
* The panel stays above Resolve (`STAY_ON_TOP`), but only above Resolve: on Windows the helper process below checks the front program and puts the panel behind when you switch to Nuke or any other program (`ONLY_OVER_RESOLVE`). Attaching it to the Resolve window as an owned window (`ATTACH_TO_RESOLVE`) is off: the panel then no longer closed with X. Resolve cannot dock script windows into its pages and has no page-change event, so the panel is opened once per session (Workspace > Scripts > VFX Panel; Resolve cannot give scripts a keyboard shortcut). Alt+Up / Alt+Down run Version Up / Version Down while the panel is open, Resolve is in front and the Edit page is shown (`VERSION_HOTKEYS`, Windows). A small helper process (`VFX Tools\vfx_panel_helper.py`, started with fuscript by the panel and ended with it) registers the keys only then, because Resolve cannot bind keys to scripts and Python threads inside the panel barely run. This replaces Resolve's own Alt+Up/Down (Move Clips Up/Down) there; in other programs the keys stay untouched. The step runs in its own fuscript process, output in `VFX Tools\vfx_hotkeys.log`. It remembers its position when closed
  (`%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\VFX Tools\vfx_panel.json`) and
  moves back to the right edge if the remembered position is off screen.
* Docking into the Resolve layout is not possible, Resolve does not allow it for script windows.
* Each click loads the installed script fresh, so updates work without reopening the panel.
* A button never runs anything inside the event handler: it stores the action, ends the event loop,
  the action runs, then the loop restarts. While an action runs, the buttons are disabled.
  This way the render API and further windows never run from a handler (crash on 04.12.).
* Settings at the top of `src/vfx_panel.py`: width, height, live interval, button order.

## Folder structure

```
X:\Constantin\JACKPOT\SCENES\JPT_0001_030\OUT\JPT_0001_030_v01\JPT_0001_030_v01.1001.exr
X:\Constantin\JACKPOT\SCENES\JPT_0001_030\OUT\JPT_0001_030_v02\JPT_0001_030_v02.1001.exr
```

The version is looked for in the folder name (`_v01`). If it is only in the file name (e.g. `SH010_comp_v003.mov`),
sibling files in the same folder are used. If EXR and JPG are in the same version folder,
the script keeps the format of the clip in the timeline.

## How versioning works

* The new version is attached to the timeline clip as a **take** (Take Selector) and selected.
  Old versions stay in the clip, Down switches back to the existing take without importing again.
  Right click > Finalize Take turns a clip back into a normal clip.
* New versions go into the media pool under `VFX Versions/<Shot>`. Already imported ones are reused.
* **Timing:** matched by frame number. If frame 1009 of v01 is at the cut in, frame 1009 of v02 is at the cut in too,
  even if v02 has different handles. Position and length in the timeline stay the same.
* If the new version does not cover the cut or frames are missing in it, the clip is skipped
  and reported in the popup. Locked tracks are not touched.
* Alternative `METHOD = "replace"` (top of `src/vfx_versions_core.py`): replaces the file of the media pool clip.
  This affects every timeline that uses the clip.

## Shot names

All tools find the shot from the **timeline clip name** (the name Resolve shows on the clip, not the file name):

1. Version removed: `JPT_0016_010_v03` → `JPT_0016_010`.
2. Track and derived endings removed, repeatedly: the names of all video tracks (`_BG`, `_FG`, `_VFX` …)
   plus `_copy`, `_denoise`, `_delivery`. So `JPT_0001_010_BG_copy` and `JPT_0001_010_BG_denoise` both become `JPT_0001_010`.
3. Camera names (`A001C003…`) carry no shot: then the folder after `\SCENES\` is used, otherwise the nearest shot folder in the path.

Like Nuke Studio, all clips with the same shot name belong to one shot, whatever track they are on.
VFX Import names denoise and delivery clips `<clip>_denoise` / `<clip>_delivery`, copies keep the original name.

## VFX Prepare Shots

One window on top of the single tools (they all stay as they are, for single shots or steps by hand).

0. **Settings at the top:** {projectroot} (empty = automatic, everything before `\SCENES\` in the clip path),
   plate tracks (copied), denoise tracks, Neat template, script version, start frame. "Save for Project" stores them
   (Run does too), VFX Export uses the same settings. Everything else (path templates, Write, HiddenOUT except,
   ShotSetup, Nuke) stays in VFX Export, the defaults fit.
1. **Scan:** lists every clip of the selection (otherwise the whole timeline) with shot, track, role
   (plate = on the Copy tracks, vfx = has a version, layer, denoise), format, cut, available handles
   (capped at 48) and warnings: file not found, frames missing, cut longer than the file, no handles,
   clip forms its own shot (name does not match), layer track not in the Copy tracks, VFX without plate, movie source.
2. **Fix:** every warning shows what to do when you click its row (! needs a look, i is only a note). Click a row, enter the new clip name (suggested `<shot>_<track>`), "Rename in timeline", the table rescans.
3. **Run:** the checked steps (00 Copy plates, 01 Denoise, 02 Nuke scripts, 03 Render Nuke scripts) run as one chain in the
   background: copies first, then denoise, ShotSetup, render. The render takes the script version written in this run.
   If denoises or Nuke scripts already exist, the first "Run" only warns in the status line (which shots).
   Then "Run + Overwrite" makes them again (old script copied to `.bak_<date>`, old denoise folder renamed to
   `<folder>.bak_<date>`), "Run, skip existing" leaves them (existing scripts are still rendered).
   Paths, tracks and versions come from the VFX Export settings of the project.
4. **Import results:** same as VFX Import (copies, denoise, Nuke renders into the timeline), once the background is done.

## VFX Export window

One window for all Nuke Studio presets. The top row chooses the export (one at a time), below it only the options
of that export are shown: a short description, **Tracks** (Resolve track names separated by commas, empty = all),
frames, the **target path with tokens** (token list in its tooltip) and, in grey, where the first clip really goes.
"Settings" (top row) shows project root, start frame and Nuke. "Preview" lists every clip with shot, track and target.
Existing denoises and Nuke scripts are named in orange in the status line: "Export" skips them,
"Export + Overwrite" makes them again (old script as `.bak_<date>`, old denoise folder renamed to `<folder>.bak_<date>`).

**Settings:** default for new projects in `%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\VFX Tools\vfx_export_presets.json`,
per Resolve project in `VFX Tools\projects\<Project>_<ID>.json`. The window shows at the top right which one is active.
"Save for Project" and "Save as Default" (top right) write the respective file. "Save as Default" has to be clicked twice ("Sure? Click again"). On export the project remembers
its settings automatically, the default stays unchanged.
Range per row: "Cut + source handles" (up to 48 per side), "Cut only" or "Whole file". There is no handles counter.

Every path field has a folder button with Resolve's file dialog:
* {projectroot}, nuke_Min, Nuke: absolute path.
* Neat template: chosen .nk, if it is inside the project the start becomes `{projectroot}` again.
* Target paths with tokens: you choose the folder, the file part (`{filename}`, `{clip}.mov` …) stays.
  Project root, shot, track and today's date of the first clip become tokens again,
  so the template works for all shots. The dialog starts in the matching folder of the first clip.

Tokens: `{projectroot} {shot} {track} {clip} {filename} {filebase} {ext} {version} {DD} {MM} {YYYY} {YY} {hh} {mm}`

* Scope: selected clips, otherwise all clips of the timeline. Each preset only takes its tracks.
* `{shot}`: see shot names above.
* `{projectroot}`: everything before `\SCENES\`, or set it at the top.
* `{track}`: name of the Resolve track (BG, BG_denoise, VFX …).

| Row | does |
|---|---|
| 00 EXR Copy | copies the frames of the cut plus all source handles (at most 48 per side) with original names, robocopy in the background |
| 01 Denoise | renders in the background in Nuke with your **Neat template**: a .nk with exactly one Read, your Neat setup and one Write. The script fills in path, frames and target, the .nk is saved next to the result |
| 02 Nuke Script | writes `{shot}_comp_{version}.nk` like Nuke Studio (Reads per track, a HiddenOUT for every track except those in "HiddenOUT except", AddTimeCode1, Write_exr). Then your ShotSetup (F3) incl. DasGrain Analyze runs in the background. Reads point to the copy or denoise if they run along or already exist. Existing .nk are skipped by 'Export'; 'Export + Overwrite' rewrites them after saving a backup `.bak_<date>` |
| 03 Nuke Script Render | renders the existing scripts of the shots in the background (Write_exr), fixed version or Latest |
| 04 Review MOV | for OpenReview: renders right away as H.264 that OpenReview only repackages (4K UHD or HD), then writes the frame number of the cut as start timecode and Rec.709 colour tags into each MOV, see below |
| 04b Edit MOV | for the edit: DNxHD 220x in HD, DNxHR HQX in 4K, or H.264; Resolve's timecode stays for the conform, Rec.709 colour tags. Target `OUT/{date}_VFX-edit/` |
| 05 EXR Delivery | copies the whole sequence (or the cut) |
| 06 JPG Thumbnails | first frame of the cut, longest edge 480 |

**04 Review MOV and 04b Edit MOV** are the two MOV exports, as "for Review" and "for Edit" were in Nuke Studio.
The review MOV is H.264 High 4:2:0 8 bit without audio, 80 Mbit/s in 4K UHD and 30 Mbit/s in HD, the values of
the Nuke Studio preset in the OpenReview README. OpenReview then only repackages it (seconds, no generation loss)
and builds its 1080p proxy afterwards. If a review MOV comes out with a keyframe interval above 48, OpenReview
would encode it again; the report says so (in Resolve's Deliver page: H.264 Key Frames "Every 12"). Resolve
scales from the source media, so a 4K MOV comes from the full plates, not from an HD timeline.

**04 Review MOV** renders its jobs at once and waits for Resolve. Resolve stamps a review MOV with the timeline
time (01:00:00:00 and on), so OpenReview counted it from 0. After the render the script overwrites the start
timecode in the MOV with the frame number of the first frame in the cut: a VFX clip `_v03.1001-1100.exr` trimmed
by 8 frames starts at 1009, as in Nuke, and OpenReview counts from 1009 (at 25 fps the timecode reads 00:00:40:09).
Only these four bytes of the file change, nothing is encoded again.

In the same step the colour tags are set to Rec.709 (1-1-1), as Nuke writes them. From an ACES project Resolve
tags the MOV with only "linear" as transfer and leaves primaries and matrix empty, although the picture is
Rec.709 BT.1886: QuickTime then showed it washed out and OpenReview had to guess. A MOV whose tags already name
primaries and matrix (e.g. an HDR render) keeps them. Left as Resolve wrote it: a clip whose source
is a movie rather than an image sequence, a drop-frame timecode, and a render that failed or was stopped (listed
in the report).

**03 Nuke Script Render** is its own step: renders the existing scripts of the selected shots in the background
via `Write_exr`, either the `{version}` in row 03 (e.g. v00) or, with **Latest**, the highest existing script version per shot.
A missing script is listed under Skipped. VFX Import > 03 Nuke Script Render then places the renders per shot
frame accurate on track VFX (same version choice).

**Formats:** EXR Copy works for all image sequences (EXR, DPX, TIF, PNG, JPG …) with the cut plus source handles.
Movie files (MOV, MP4, MXF), e.g. a long ref cut with Copy Cuts, are not copied: each piece is rendered by Nuke
in the background as ProRes 422 Proxy (cut plus source handles, timecode kept, no color change) to
`<copy folder>/{shot}_{track}.mov`. The Nuke script reads that piece, VFX Import replaces the cut pieces with it. Denoise only works on
image sequences. VFX Import only brings in image sequences. Only clips on the tracks in the row's Tracks field are exported.

Only one export is active at a time: one checkbox clears the others. For a Nuke script that points to the copy or denoise,
export 00 EXR Copy or 01 Denoise first, then 02 Nuke Script. The Reads find the results on disk
(a copy that is still running gets the full range too). Start ShotSetup with DasGrain Analyze only
when the copy window is finished, Analyze needs all frames.

## VFX Import (export structure)

Like "Build Track from Export Structure" in Nuke Studio. After the export: **VFX > Import** (also in the VFX Panel)
asks in a small dialog which exports to bring in: 00 EXR Copy, 01 Denoise, 03 Nuke Script Render, 05 EXR Delivery,
several in one step (default: Copy and Denoise). Per preset it takes the selected clips, otherwise all
clips on the tracks of the preset, and looks for the sequence in the target folder of the preset.
**EXR Copy replaces** the clips directly on their track (same material, split pieces stay split, name stays).
Denoise and Delivery go frame accurate onto `<track>_denoise` or `<track>_delivery`. If the track is missing,
it is inserted directly above the original track (otherwise at the top, noted in the report).
Nuke renders go onto track VFX, one clip per shot. The original stays, no relink.
Occupied places, missing folders and too short ranges are listed in the report.
The sequences go into the media pool under `VFX Versions/<Shot>`.

## Copy Cuts

"VFX > Copy Cuts" asks for the track with the cuts (e.g. VFX) and the track with the long reference file.
For each cut the matching piece of the reference is placed on a **new track** `<reference track>_cuts`,
at the same position and with the name of the cut (without frames and extension). The original stays unchanged.
Cuts without a reference below or only partly covered are listed in the report.

## Wipe and clip names

- **VFX > Wipe on-off**: crops the right half of the selected clips (otherwise of all VFX clips in the timeline) (Inspector > Cropping > Crop Right). The VFX version plays on the left, the plate on the track below on the right, both in sync and zoomable. Run again to switch back. Amount via `WIPE_FRACTION`.
- **VFX > Clip Names (whole timeline)**: names all timeline clips like Nuke Studio, i.e. `JPT_0001_030_v02` instead of `JPT_0001_030_v02.[1001-1100].exr`. Media pool clips and files stay unchanged.
- When versioning, the clip name follows automatically (`RENAME_CLIPS`).

## Color management

Matching the Nuke Studio setup (OCIO ACES 2.0, VFX EXRs in ACES2065-1, review in Rec.709 SDR 100 nits):

* **VFX > Color Setup** sets ACES 2.0 in the open project,
  input transform "No Input Transform" (material is already ACES2065-1) and output transform Rec.709.
  You have to set the color science "DaVinci ACEScct" once by hand first: switching it by script
  crashed Resolve 21.1 in testing, so the script deliberately does not do it.
  Every value is read back, the popup shows what worked.
* **VFX > Color Save as Default**: set up a project perfectly by hand once, then run it.
  From then on "Color Setup" sets exactly these values in every new project.
* **VFX > Color Show** lists the current values, changes nothing.

Plates that are not ACES2065-1 (e.g. ARRI LogC4) get their input transform via right click in the media pool
(ACES Input Transform), so the VFX EXRs stay unchanged.

## Installation

Double click `install.bat`. It copies the VFX Panel to
`%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Utility` and all other scripts
into the subfolder `Utility\VFX` (old files there and old single files directly in Utility are removed).
They then show up on all pages under Workspace > Scripts.

## Keyboard shortcuts

The scripting API has no function for keyboard shortcuts on scripts. Try
DaVinci Resolve > Keyboard Customization: search for "VFX Version" at the top right.
If the scripts do not show up there: the VFX Panel has all tools as buttons.

## Development

* Change code only in `src/`, then run `python build.py` (generates `dist/Utility/*.py`).
* Offline tests with a real folder structure and a mocked Resolve API: `python tests/test_*.py`.
* All names, UI texts and reports are in English (since 15.12.2026).
