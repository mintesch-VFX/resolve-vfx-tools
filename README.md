# Resolve VFX Tools

Nuke-Studio-Workflows für DaVinci Resolve Studio: VFX-Clips hoch- und runterversionieren, Review-MOVs pro Clip rendern, EXR-Shots als Delivery kopieren.
Gebaut gegen die Scripting-Doku deiner installierten Version (Resolve 21.1.2).

## Menüeinträge (Workspace > Scripts)

Direkt im Menü steht nur **VFX Panel**, alle anderen Skripte liegen im Untermenü **VFX**.

| Skript | Wirkt auf |
|---|---|
| **VFX Panel** | schwebendes Fenster am rechten Rand mit Buttons für alle Tools (siehe unten) |
| VFX > Version Up / Down / Latest | markierte Clips, sonst Clip unter dem Playhead |
| VFX > Version Latest (ganze Timeline) | alle Videospuren |
| VFX > Version Status (ganze Timeline) | zeigt nur an, welche Clips veraltet sind, ändert nichts |
| VFX > Wipe an-aus, Clipnamen (ganze Timeline) | siehe unten |
| VFX > **Export** | Fenster mit allen Exporten, Pfade mit Tokens änderbar (siehe unten) |
| VFX > **Build Track** | legt Export-Ergebnisse (Copy, Denoise, Delivery) framegenau auf `<Spur>_copy`/`_denoise` über das Original |
| VFX > **Copy Cuts** | Schnitte einer Spur auf ein langes Referenz-File übertragen (wie Copy Cuts in Nuke Studio) |
| VFX > Farbe Setup / anzeigen / als Standard speichern | siehe Farbmanagement |

Die früheren Einzelskripte „Export Review MOVs“ und „Export EXR Delivery“ sind entfallen, beides steckt im Fenster Export.

Mehrere Clips auf einmal: Clips in der Timeline markieren (z.B. ganze Spur), dann Up, Down oder Latest.

## VFX Panel

Workspace > Scripts > **VFX Panel** öffnet ein schmales Fenster am rechten Bildschirmrand, das offen bleibt,
während Du arbeitest. Buttons für Version Up/Down/Latest, Latest und Status der ganzen Timeline, Wipe,
Clipnamen, VFX Export, Copy Cuts und die drei Farb-Skripte.

* Oben steht live der Clip unter dem Playhead: Name, Spur, aktive Version, vorhandene Versionen und
  in Orange, wenn es eine neuere gibt (Haken „Live“, sonst Knopf „Info“).
* Das Panel bleibt über Resolve (`STAY_ON_TOP`), merkt sich seine Position beim Schließen
  (`%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\VFX Tools\vfx_panel.json`) und
  setzt sich wieder an den rechten Rand, wenn die gemerkte Position nicht mehr auf dem Bildschirm liegt.
* Andocken an das Resolve-Layout geht nicht, Resolve erlaubt das für Skriptfenster nicht.
* Ein Button führt nichts im Event-Handler aus: Er merkt sich die Aktion, beendet die Event-Schleife,
  die Aktion läuft, dann startet die Schleife neu. Während eine Aktion läuft, sind die Buttons gesperrt.
  So laufen Render-API und weitere Fenster nie aus einem Handler heraus (Absturz vom 04.12.).
* Einstellungen oben in `src/vfx_panel.py`: Breite, Höhe, Live-Intervall, Reihenfolge der Buttons.

## Ordnerstruktur

```
X:\Constantin\JACKPOT\SCENES\JPT_0001_030\OUT\JPT_0001_030_v01\JPT_0001_030_v01.1001.exr
X:\Constantin\JACKPOT\SCENES\JPT_0001_030\OUT\JPT_0001_030_v02\JPT_0001_030_v02.1001.exr
```

Die Version wird im Ordnernamen gesucht (`_v01`). Liegt sie nur im Dateinamen (z.B. `SH010_comp_v003.mov`),
werden die Geschwisterdateien im selben Ordner genommen. Liegen EXR und JPG im selben Versionsordner,
bleibt das Skript beim Format des Clips in der Timeline.

## Wie versioniert wird

* Die neue Version wird als **Take** an den Timeline-Clip gehängt (Take Selector) und ausgewählt.
  Alte Versionen bleiben im Clip, Down schaltet auf den vorhandenen Take zurück, ohne neu zu importieren.
  Mit Rechtsklick > Finalize Take kannst du einen Clip wieder zu einem normalen Clip machen.
* Neue Versionen landen im Media Pool unter `VFX Versions/<Shot>`. Schon importierte werden wiederverwendet.
* **Timing:** Abgleich über die Frame-Nummer. Liegt am Schnitt-In von v01 Frame 1009, liegt auch bei v02
  Frame 1009 am Schnitt-In, selbst wenn v02 andere Handles hat. Position und Länge in der Timeline bleiben gleich.
* Deckt die neue Version den Schnittbereich nicht ab oder fehlen Frames darin, wird der Clip übersprungen
  und im Popup gemeldet. Gesperrte Spuren werden nicht angefasst.
* Alternative `METHOD = "replace"` (oben in `src/vfx_versions_core.py`): ersetzt die Datei des Media-Pool-Clips.
  Wirkt dann auf alle Timelines, die diesen Clip benutzen.

## Fenster VFX Export

Ein Fenster für alle Nuke-Studio-Presets. Jede Zeile: Haken an/aus, **Spuren** (Resolve-Spurnamen mit Komma,
leer = alle) und das **Zielpfad-Feld mit Tokens**, das Du vor jedem Export ändern kannst.
„Vorschau“ zeigt jeden Clip mit Shot, Spur und Zielpfad.

**Einstellungen:** Standard für neue Projekte in `%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\VFX Tools\vfx_export_presets.json`,
pro Resolve-Projekt in `VFX Tools\projects\<Projekt>_<ID>.json`. Das Fenster zeigt unten, welche gerade gelten.
„Fürs Projekt speichern“ und „Als Standard speichern“ schreiben die jeweilige Datei. Beim Exportieren merkt sich
das Projekt seine Einstellungen automatisch, der Standard bleibt dabei unverändert.

Hinter jedem Pfadfeld sitzt ein Ordner-Knopf mit dem Auswahldialog von Resolve:
* {projectroot}, nuke_Min, Nuke: absoluter Pfad.
* Neat-Vorlage: gewählte .nk, liegt sie im Projekt, wird der Anfang wieder zu `{projectroot}`.
* Zielpfade mit Tokens: Du wählst den Ordner, der Dateiteil (`{filename}`, `{clip}.mov` …) bleibt.
  Projektwurzel, Shot, Spur und das heutige Datum des ersten Clips werden wieder zu Tokens,
  damit die Vorlage für alle Shots gilt. Der Dialog startet im passenden Ordner des ersten Clips.

Tokens: `{projectroot} {shot} {track} {clip} {filename} {filebase} {ext} {version} {DD} {MM} {YYYY} {YY} {hh} {mm}`

* Auswahl: markierte Clips, sonst alle Clips der Timeline. Jedes Preset nimmt davon nur seine Spuren.
* `{shot}`: aus dem Clipnamen ohne Version und ohne Spur-Endung (`JPT_0016_010_BG` → `JPT_0016_010`).
  Bei Kameranamen (`A001C003…`) aus dem Ordner nach `\SCENES\`, sonst dem nächsten Shot-Ordner im Pfad.
* `{projectroot}`: alles vor `\SCENES\`, oder oben fest eintragen.
* `{track}`: Name der Resolve-Spur (BG, BG_denoise, VFX …).

| Zeile | macht |
|---|---|
| 00 EXR Copy | kopiert die Frames des Schnitts plus alle Handles der Quelle (höchstens 48 je Seite) mit Originalnamen, robocopy im Hintergrund |
| 01 Denoise | rechnet im Hintergrund in Nuke mit Deiner **Neat-Vorlage**: eine .nk mit genau einem Read, Deinem Neat-Setup und einem Write. Pfad, Frames und Ziel setzt das Skript ein, neben dem Ergebnis landet die .nk |
| 02 Nuke-Skript | schreibt `{shot}_comp_{version}.nk` wie Nuke Studio (Reads pro Spur, HiddenOUT für die eingetragenen Spuren, AddTimeCode1, Write_exr). Danach läuft im Hintergrund Dein ShotSetup (F3) inkl. DasGrain Analyze. Reads zeigen auf die Kopie bzw. den Denoise, wenn die mitlaufen oder schon da sind. Vorhandene .nk nur nach Rückfrage überschrieben, vorher Sicherung `.bak_<Datum>` |
| 03 Review-MOV | Render-Jobs in die Render Queue, DNxHD 220x oder H.264, 1920x1080 |
| 04 EXR Delivery | kopiert die ganze Sequenz (oder den Schnitt) |
| 05 Nuke rendern | vorhandene Skripte der Shots im Hintergrund rendern (Write_exr) |
| 06 JPG Thumbnails | erstes Bild des Schnitts, längste Kante 480 |

**05 Nuke rendern** ist ein eigener Schritt: rendert die vorhandenen Skripte der gewählten Shots (Pfad und `{version}`
in Zeile 05, z.B. v00) im Hintergrund über `Write_exr`. Fehlt ein Skript, steht es unter Übersprungen.
Build Track > 02 Nuke-Render legt die Renders danach pro Shot framegenau auf die Spur VFX (Version aus Zeile 05).
Gibt es beim Export von 02 schon Skripte, fragt das Fenster nach: Überschreiben (vorher `.bak_<Datum>`) oder Überspringen.

Es ist immer nur ein Export aktiv: Ein Haken nimmt die anderen weg. Für ein Nuke-Skript, das auf Kopie oder Denoise zeigt,
erst 00 EXR Copy bzw. 01 Denoise exportieren, dann 02 Nuke-Skript. Die Reads finden die Ergebnisse auf der Platte
(auch eine Kopie, die noch läuft, bekommt den vollen Bereich). ShotSetup mit DasGrain Analyze erst starten,
wenn das Kopierfenster fertig ist, Analyze braucht alle Frames.

## Export (einzelne Skripte)

Nachgebaut nach deinen Nuke-Studio-Presets. Die Projektwurzel wird aus dem Clip-Pfad gelesen
(alles vor `\SCENES\`, also z.B. `X:\Constantin\JACKPOT`).

**VFX Export Review MOVs** (wie `03_MOV_previews_H264` / `08_MOV_previews_for_EDIT`)
* Legt pro Clip einen Render-Job an: Schnittbereich ohne Handles, Name = Versionsordner (`JPT_0001_030_v02.mov`).
* Ziel: `<Projekt>\OUT\<TT-MM-JJJJ>_VFX-review\`
* Standard: QuickTime H.264, 1920x1080. Für DNxHD wie im EDIT-Preset oben in `src/vfx_export.py`
  `REVIEW_CODEC_MATCH = ("DNxHD 220x", "DNxHD 220")` setzen. Oder in Resolve ein eigenes Render-Preset speichern
  und dessen Namen bei `REVIEW_PRESET` eintragen, dann gelten alle Einstellungen aus dem Preset.
* Die Jobs landen in der Render Queue (Deliver-Page), dort "Render All". `AUTO_START_RENDER = True` rendert sofort.
* Farbe: Gerendert wird mit dem Output Color Space des Projekts. Für Rec.709 wie in Nuke Studio
  (ACES 2.0 SDR 100 nits) muss der in den Projekteinstellungen unter Color Management stehen.
* Gerendert wird die Timeline im Schnittbereich. Liegen über dem VFX-Clip noch Titel oder Letterbox, sind die mit drin.

**VFX Export EXR Delivery** (wie `04_EXR_delivery`)
* Kopiert die Dateien der aktiven Version 1:1 (keine Neuberechnung) nach
  `<Projekt>\OUT\<TT-MM-JJJJ>_delivery\<Versionsordner>\`.
* Die Kopie läuft per robocopy in einem eigenen Konsolenfenster, Resolve bleibt bedienbar.
  Schon kopierte, unveränderte Dateien werden beim zweiten Mal übersprungen.
* Standard ist die ganze Sequenz. `DELIVERY_MODE = "cut"` kopiert nur Schnittbereich plus `DELIVERY_HANDLES`.

## Farbmanagement

Passend zu deinem Nuke-Studio-Setup (OCIO ACES 2.0, VFX-EXRs in ACES2065-1, Review in Rec.709 SDR 100 nits):

* **VFX Farbe Setup** setzt im offenen Projekt ACES 2.0,
  Input Transform "No Input Transform" (Material ist schon ACES2065-1) und Output Transform Rec.709.
  Die Color Science "DaVinci ACEScct" musst du vorher einmal von Hand setzen: Der Wechsel per Skript
  hat Resolve 21.1 im Test abstürzen lassen, deshalb macht das Skript ihn bewusst nicht.
  Jeder Wert wird zurückgelesen, das Popup zeigt, was geklappt hat.
* **VFX Farbe als Standard speichern**: Projekt einmal von Hand perfekt einstellen, dann ausführen.
  Ab dann setzt "VFX Farbe Setup" in jedem neuen Projekt genau diese Werte.
* **VFX Farbe anzeigen** listet die aktuellen Werte, ändert nichts.

Plates, die nicht ACES2065-1 sind (z.B. ARRI LogC4), bekommen ihren Input Transform per Rechtsklick im Media Pool
(ACES Input Transform), damit die VFX-EXRs unverändert bleiben.

## Installation

`install.bat` doppelklicken. Kopiert das VFX Panel nach
`%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Utility` und alle anderen Skripte
in den Unterordner `Utility\VFX` (alte Einzeldateien direkt in Utility werden entfernt).
Sie erscheinen dann auf allen Pages unter Workspace > Scripts.

## Tastenkürzel

Die Scripting-API hat keine Funktion für Tastenkürzel auf Skripte. Versuch es unter
DaVinci Resolve > Keyboard Customization: oben rechts nach "VFX Version" suchen.
Falls die Skripte dort nicht auftauchen: Das VFX Panel hat alle Tools als Buttons.

## Entwicklung

* Logik nur in `src/vfx_versions_core.py` ändern, dann `python build.py` (erzeugt `dist/Utility/*.py`).
* Offline-Tests mit echter Ordnerstruktur und nachgebauter Resolve-API: `python tests/test_versions.py`, `python tests/test_export.py`, `python tests/test_panel.py`

## Wipe und Clipnamen

- **VFX Wipe an-aus**: schneidet bei den markierten Clips (sonst bei allen VFX-Clips der Timeline) die rechte Haelfte weg (Inspector > Cropping > Crop Right). Links laeuft die VFX-Version, rechts die Plate auf der Spur darunter, beides synchron und auf jeder Seite mit Zoom. Nochmal ausfuehren schaltet zurueck. Anteil ueber `WIPE_FRACTION`.
- **VFX Clipnamen (ganze Timeline)**: benennt alle Timeline-Clips wie in Nuke Studio, also `JPT_0001_030_v02` statt `JPT_0001_030_v02.[1001-1100].exr`. Media-Pool-Clips und Dateien bleiben unveraendert.
- Beim Versionieren wird der Clipname automatisch mitgezogen (`RENAME_CLIPS`).

## Build Track (Export-Struktur)

Wie „Build Track from Export Structure“ in Nuke Studio. Nach dem Export: **VFX Build Track** (auch im VFX Panel)
fragt in einem kleinen Dialog, welche Exporte eingesetzt werden sollen: 00 EXR Copy, 01 Denoise, 04 EXR Delivery,
auch mehrere in einem Schritt (Standard: Copy und Denoise). Pro Preset nimmt es die markierten Clips, sonst alle
Clips auf den Spuren des Presets, und sucht die Sequenz im Zielordner des Presets. **EXR Copy ersetzt** die Clips direkt
auf ihrer Spur (gleiches Material, zerschnittene Stücke bleiben zerschnitten, Name bleibt). Denoise und Delivery
kommen framegenau auf `<Spur>_denoise` bzw. `<Spur>_delivery`. Fehlt die Spur, wird sie direkt
über der Originalspur eingefügt (sonst ganz oben, steht im Bericht). Das Original bleibt, kein Relink.
Schon belegte Stellen, fehlende Ordner und zu kurze Bereiche stehen im Bericht.
Die Sequenzen landen im Media Pool unter `VFX Versions/<Shot>`.

## Copy Cuts

„VFX Copy Cuts“ fragt nach der Spur mit den Schnitten (z.B. VFX) und der Spur mit dem langen Referenz-File.
Für jeden Schnitt wird das passende Stück der Referenz auf einer **neuen Spur** `<Referenzspur>_cuts` angelegt,
an derselben Position und mit dem Namen des Schnitts (ohne Frames und Endung). Das Original bleibt unverändert.
Schnitte ohne Referenz darunter oder nur teilweise abgedeckt stehen im Bericht.
