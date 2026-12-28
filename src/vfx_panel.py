# -*- coding: utf-8 -*-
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
import threading
import time

from vfx_versions_core import (ResolveSession, find_versions, get_resolve, show_popup, run)  # BUILD:STRIP
from vfx_exportwin import run_window  # BUILD:STRIP
from vfx_copycuts import run_copycuts  # BUILD:STRIP
from vfx_color import run_color  # BUILD:STRIP
from vfx_buildtrack import run_build_track  # BUILD:STRIP
from vfx_prepare import run_prepare  # BUILD:STRIP

# --------------------------------------------------------------------------------------
# Einstellungen
# --------------------------------------------------------------------------------------

PANEL_WIDTH = 240
PANEL_HEIGHT = 720          # wird auf die Bildschirmhoehe begrenzt
PANEL_MARGIN = 8            # Abstand zum rechten Rand
STAY_ON_TOP = True          # Panel bleibt ueber dem Resolve-Fenster ...
ONLY_OVER_RESOLVE = True    # ... aber nur solange Resolve vorne ist (Nuke & Co. liegen dann darueber)
FOCUS_INTERVAL_MS = 400     # wie oft geprueft wird, welches Programm vorne ist
VERSION_HOTKEYS = True      # Alt+Pfeil hoch/runter = Version Up/Down (wie Nuke Studio), nur solange Resolve
                            # vorne und das Panel offen ist. Ersetzt dort Resolves "Move Clips Up/Down".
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

    def resolve_main(self):
        """Hauptfenster von Resolve: groesstes sichtbares Fenster desselben Prozesses mit
        "DaVinci Resolve" im Titel."""
        ctypes, wintypes, user32, _k = self._api()
        best = []
        proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _lp):
            if hwnd != self.hwnd and user32.IsWindowVisible(hwnd) and self._pid_of(hwnd) == self.pid:
                n = user32.GetWindowTextLengthW(hwnd)
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if "DaVinci Resolve" in buf.value:
                    r = wintypes.RECT()
                    user32.GetWindowRect(hwnd, ctypes.byref(r))
                    best.append(((r.right - r.left) * (r.bottom - r.top), hwnd))
            return True
        user32.EnumWindows(proto(cb), 0)
        return max(best)[1] if best else None

    def own(self):
        """Panel an das Resolve-Fenster haengen (Windows "owned window"): es liegt dann immer ueber
        Resolve, verschwindet mit Resolve hinter anderen Programmen und wird mit Resolve minimiert.
        Kein Abfragen noetig (28.12.2026, Min: Panel lag trotz Fokus-Check ueber Nuke)."""
        ctypes, wintypes, user32, _k = self._api()
        main = self.resolve_main()
        if not main:
            return False
        set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        set_long(self.hwnd, -8, main)  # GWLP_HWNDPARENT = Owner
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        user32.SetWindowPos(self.hwnd, wintypes.HWND(self.HWND_NOTOPMOST), 0, 0, 0, 0, self.FLAGS)
        user32.GetWindow.restype = wintypes.HWND
        owner = user32.GetWindow(wintypes.HWND(self.hwnd), 4)  # GW_OWNER
        return bool(owner) and int(owner) == int(main)

    def run_thread(self, stop):
        """Laeuft in einem eigenen Python-Thread und macht nur Win32-Aufrufe (keine UI- oder
        Resolve-Aufrufe). ui.Timer feuert in Resolve 21.1.2 nicht (live geprueft 28.12.2026),
        darum kein Timer. Erst das Panel an Resolve haengen, klappt das nicht, alle 0,4 s pruefen."""
        try:
            for _i in range(50):
                if stop.is_set():
                    return
                if self.hwnd or self.find():
                    break
                stop.wait(0.2)
            if not self.hwnd:
                panel_log("Focus: panel window not found, stays on top of everything")
                return
            try:
                if self.own():
                    panel_log("Focus: panel attached to the Resolve window")
                    return
                panel_log("Focus: could not attach to the Resolve window, checking the front program")
            except Exception as exc:
                panel_log("Focus: attach failed ({}), checking the front program".format(exc))
            while not stop.wait(FOCUS_INTERVAL_MS / 1000.0):
                self.tick()
                if not self.ok:
                    return
        except Exception as exc:
            panel_log("Focus thread ended: {}".format(exc))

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


class VersionHotkeys(object):
    """Alt+Pfeil hoch/runter fuer Version Up/Down (28.12.2026, Min). Resolve kann Skripten keine
    Tastenkuerzel geben, darum ein Windows-Hotkey in einem eigenen Thread. Er ist nur angemeldet,
    solange ein Fenster von Resolve vorne liegt, sonst bekommen andere Programme die Tasten.
    Ausgefuehrt wird das installierte Skript in einem eigenen fuscript-Prozess, also nie aus diesem
    Thread heraus (Resolve-API und ExitLoop aus einem zweiten Thread haengen, live geprueft)."""
    MOD_ALT, MOD_NOREPEAT = 0x0001, 0x4000
    VK_UP, VK_DOWN = 0x26, 0x28
    WM_HOTKEY = 0x0312

    PAGES = ("edit",)               # nur auf diesen Seiten (28.12.2026, Min: nur im Edit)
    WATCHER = """# VFX Panel page watcher, written and started by the VFX Panel, ends with it
import os, sys, time
import DaVinciResolveScript as dvr
out, stop = sys.argv[1], sys.argv[2]
resolve = dvr.scriptapp("Resolve")
last = None
while resolve and not os.path.exists(stop):
    try:
        page = resolve.GetCurrentPage() or ""
    except Exception:
        break
    if page != last:
        with open(out, "w") as fh:
            fh.write(page)
        last = page
    time.sleep(0.4)
"""

    def __init__(self, focus, scripts):
        self.focus = focus          # ResolveFocus (pid von Resolve)
        self.scripts = scripts      # {1: Pfad Version Up.py, 2: Pfad Version Down.py}
        self.proc = None
        self.registered = False
        self.watcher = None
        base = os.path.dirname(panel_settings_file())
        self.page_file = os.path.join(base, "vfx_page.txt")
        self.stop_file = os.path.join(base, "vfx_page.stop")
        self.page = None
        self.page_read = 0

    def start_watcher(self):
        """Die Seite (Edit, Color ...) kann dieser Thread nicht selbst fragen (Resolve-API aus einem
        zweiten Thread haengt). Ein kleiner fuscript-Prozess fragt sie extern ab und schreibt sie in
        eine Datei."""
        import subprocess
        exe = self.fuscript()
        if not exe:
            return
        base = os.path.dirname(self.page_file)
        script = os.path.join(base, "vfx_page_watcher.py")
        for f in (self.stop_file, self.page_file):
            try:
                os.remove(f)
            except OSError:
                pass
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(self.WATCHER)
        self.watcher = subprocess.Popen([exe, script, self.page_file, self.stop_file],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        creationflags=0x08000000)

    def stop_watcher(self):
        try:
            open(self.stop_file, "w").close()
        except OSError:
            pass
        if self.watcher is not None:
            try:
                self.watcher.wait(2)
            except Exception:
                try:
                    self.watcher.terminate()  # nur den eigenen Watcher
                except Exception:
                    pass

    def page_ok(self):
        if self.watcher is None or (self.watcher.poll() is not None and not os.path.exists(self.stop_file)):
            if self.watcher is not None:
                panel_log("Hotkeys: page watcher stopped (exit {}), keys work on every page".format(
                    self.watcher.poll()))
                self.watcher = None
            return True  # ohne Watcher auf allen Seiten
        now = time.time()
        if now - self.page_read > 0.3:
            self.page_read = now
            try:
                with open(self.page_file) as fh:
                    self.page = fh.read().strip().lower()
            except OSError:
                self.page = None
        return self.page in self.PAGES

    def fuscript(self):
        for base in (os.environ.get("RESOLVE_INSTALL_DIR"), os.path.join(
                os.environ.get("ProgramFiles", r"C:\Program Files"), "Blackmagic Design", "DaVinci Resolve")):
            if base and os.path.isfile(os.path.join(base, "fuscript.exe")):
                return os.path.join(base, "fuscript.exe")
        return None

    def _set(self, user32, on):
        if on == self.registered:
            return
        if on:
            ok1 = user32.RegisterHotKey(None, 1, self.MOD_ALT | self.MOD_NOREPEAT, self.VK_UP)
            ok2 = user32.RegisterHotKey(None, 2, self.MOD_ALT | self.MOD_NOREPEAT, self.VK_DOWN)
            if not (ok1 and ok2):
                panel_log("Hotkeys: Alt+Up/Down taken by another program")
        else:
            user32.UnregisterHotKey(None, 1)
            user32.UnregisterHotKey(None, 2)
        self.registered = on

    def _fire(self, user32, hid):
        # Alt allein loslassen wuerde sonst Resolves Menue aktivieren: Dummy-Taste dazwischen
        user32.keybd_event(0xE8, 0, 0, 0)
        user32.keybd_event(0xE8, 0, 2, 0)
        if self.proc is not None and self.proc.poll() is None:
            return  # vorheriger Schritt laeuft noch
        exe, script = self.fuscript(), self.scripts.get(hid)
        if not exe or not script or not os.path.isfile(script):
            panel_log("Hotkeys: fuscript.exe or script missing ({}, {})".format(exe, script))
            return
        import subprocess
        log = os.path.join(os.path.dirname(panel_settings_file()), "vfx_hotkeys.log")
        try:
            out = open(log, "a", encoding="utf-8")
            out.write("\n{}  {}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), os.path.basename(script)))
            out.flush()
            self.proc = subprocess.Popen([exe, script], stdout=out, stderr=out,
                                         creationflags=0x08000000)  # CREATE_NO_WINDOW
            out.close()
        except Exception as exc:
            panel_log("Hotkeys: start failed {}".format(exc))

    def run_thread(self, stop):
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            msg = wintypes.MSG()
            try:
                self.start_watcher()
            except Exception as exc:
                self.watcher = None
                panel_log("Hotkeys: no page watcher ({}), keys work on every page".format(exc))
            panel_log("Hotkeys: Alt+Up/Down = Version Up/Down while Resolve is in front, pages {}".format(
                "all" if self.watcher is None else ", ".join(self.PAGES)))
            while not stop.is_set():
                fg = user32.GetForegroundWindow()
                pid = self.focus.pid
                if pid is None and self.focus.find():
                    pid = self.focus.pid
                self._set(user32, bool(fg) and pid is not None and self.focus._pid_of(fg) == pid
                          and self.page_ok())
                while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):  # PM_REMOVE
                    if msg.message == self.WM_HOTKEY:
                        self._fire(user32, int(msg.wParam))
                stop.wait(0.05)
            self._set(user32, False)
        except Exception as exc:
            panel_log("Hotkeys thread ended: {}".format(exc))
        finally:
            self.stop_watcher()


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
    focus_timer = None  # frueher ui.Timer, der in Resolve nicht feuert; jetzt ein Thread (siehe unten)
    focus_stop = threading.Event()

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
    if focus is not None and focus.ok:
        threading.Thread(target=focus.run_thread, args=(focus_stop,), name="VFXPanelFocus",
                         daemon=True).start()
    if VERSION_HOTKEYS and os.name == "nt":
        hk_focus = focus if focus is not None else ResolveFocus("VFX")
        base = script_dir(g)
        hotkeys = VersionHotkeys(hk_focus, {1: os.path.join(base, *ACTION_SCRIPTS["up"].split("/")),
                                            2: os.path.join(base, *ACTION_SCRIPTS["down"].split("/"))})
        threading.Thread(target=hotkeys.run_thread, args=(focus_stop,), name="VFXPanelHotkeys",
                         daemon=True).start()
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
                hide_orphans(ui)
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
        focus_stop.set()
        if not state.get("window_closed"):
            remember()
            win.Hide()


ORPHAN_WINDOWS = ("VFXVersionsWin", "VFXBuildTrackWin", "VFXAskWin", "VFXExportWin", "VFXPrepareWin",
                  "VFXCopyCutsWin")


def hide_orphans(ui):
    """Stray events come from a tool window whose loop already ended (26.12.2026: the VFX Import
    report stayed open and OK/X did nothing). No tool window is running while the panel loop runs,
    so hide every tool window that is still around."""
    for wid in ORPHAN_WINDOWS:
        try:
            found = ui.FindWindows(wid) or {}
        except Exception:
            continue
        for w in found.values():
            try:
                w.Hide()
                panel_log("Hid leftover window " + wid)
            except Exception:
                pass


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
