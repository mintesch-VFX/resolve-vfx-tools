# -*- coding: utf-8 -*-
"""Offline-Test fuer das VFX Panel: Info, Position und die Event-Schleife mit nachgebautem UIManager.
Aufruf: python tests/test_panel.py"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import test_versions as tv  # noqa: E402
import vfx_panel as vp  # noqa: E402

check = tv.check


# ---------------------------------------------------------------- Attrappe UIManager
class Obj(object):
    def __init__(self, props=None):
        self.__dict__.update(props or {})


class Events(object):
    def __getattr__(self, name):
        ev = Obj()
        object.__setattr__(self, name, ev)
        return ev


class FakeUI(object):
    def __init__(self):
        self.widgets = {}

    def _w(self, props=None, children=None):
        w = Obj(dict(props or {}))
        if "ID" in w.__dict__:
            self.widgets[w.ID] = w
        w.Enabled = True
        w.Start = w.Stop = lambda: None
        return w

    def __getattr__(self, name):
        if name in ("Label", "Button", "CheckBox", "HGroup", "VGroup", "VGap", "Timer"):
            return lambda *a: self._w(a[0] if a and isinstance(a[0], dict) else None)
        raise AttributeError(name)


class FakeWin(object):
    def __init__(self, ui, props):
        self.ui, self.props, self.On = ui, props, Events()
        self.Geometry = props["Geometry"]
        self.shown = False

    def GetItems(self):
        return self.ui.widgets

    def Show(self):
        self.shown = True

    def Hide(self):
        self.shown = False


class FakeDisp(object):
    """Spielt eine Liste von Klicks ab. Jeder RunLoop-Aufruf liefert den naechsten Klick."""

    def __init__(self, ui, clicks):
        self.ui, self.clicks, self.On = ui, list(clicks), Events()
        self.in_handler = False
        self.loops = 0

    def AddWindow(self, props, children):
        self.win = FakeWin(self.ui, props)
        return self.win

    def ExitLoop(self):
        self.exited = True

    def RunLoop(self):
        self.loops += 1
        self.exited = False
        while not self.exited:
            wid = self.clicks.pop(0) if self.clicks else "BtnClose"
            if wid == "TICK":
                self.in_handler = True
                self.On.VFXPanelTimer.Timeout(None)
                self.in_handler = False
                continue
            self.in_handler = True
            getattr(self.win.On, wid).Clicked(None)
            self.in_handler = False


class FakeBmd(object):
    def __init__(self, disp):
        self.disp = disp

    def UIDispatcher(self, ui):
        return self.disp


def main():
    tmp = tempfile.mkdtemp()
    os.environ["APPDATA"] = tmp
    try:
        # ---- Position
        area = (0, 0, 2560, 1400)
        geo = vp.default_geometry(area)
        check(geo[0] + geo[2] <= 2560 and geo[0] > 2560 - 300, "Panel sitzt am rechten Rand: {}".format(geo))
        check(vp.start_geometry({1: 100, 2: 50, 3: 240, 4: 700}, area) == [100, 50, 240, 700],
              "gespeicherte Position (Dict wie UIManager) wird genommen")
        check(vp.start_geometry([5000, 50, 240, 700], area) == geo, "Position ausserhalb des Bildschirms: rechter Rand")

        check(vp.scale_area((0, 0, 3840, 2088), 144) == (0, 0, 2560, 1392), "4K mit 150 %: Qt-Koordinaten 2560 breit")
        check(vp.start_geometry([3583, 70, 240, 720], (0, 0, 2560, 1392))[0] < 2560 - 240,
              "alte Position aus echten Pixeln wird verworfen")

        # ---- Info
        out30, _out40, _mov = tv.build_tree(tmp)
        v2 = tv.mpi_for_seq(os.path.join(out30, "JPT_0001_030_v02"), "JPT_0001_030_v02.", ".exr", 1005, 1020)
        v3 = tv.mpi_for_seq(os.path.join(out30, "JPT_0001_030_v03"), "JPT_0001_030_v03.", ".exr", 1001, 1015)
        item = tv.FakeItem("JPT_0001_030_v02", v2, 2, 8, track=2)
        tl = tv.FakeTimeline({1: [], 2: [item]})
        tl.GetTrackName = lambda t, i: {2: "VFX"}.get(i, "")
        pool = tv.FakePool()
        resolve = tv.FakeResolve(tv.FakeProject(tl, pool))
        session = vp.ResolveSession(resolve)
        lines, state = vp.clip_info(session, item)
        check(state == "old" and "Neuere Version: v03" in lines and "Spur V2  VFX" in lines,
              "Info v02: neuere v03 gemeldet {}".format(lines))
        lines, state = vp.clip_info(session, tv.FakeItem("JPT_0001_030_v03", v3, 0, 8))
        check(state == "latest", "Info v03: neueste")
        check(vp.clip_info(session, None)[1] == "none", "kein Clip unter dem Playhead")
        html = vp.info_html(["a<b", "Neuere Version: v03"], "old")
        check("a&lt;b" in html and "#ff9a3c" in html, "Info als HTML, Text escaped")

        calls = []
        clock = [0.0]
        cache = vp.VersionCache(seconds=10, clock=lambda: clock[0])
        orig_find = vp.find_versions
        vp.find_versions = lambda m: calls.append(1) or orig_find(m)
        media = session.media_of(item)
        cache.versions(media)
        cache.versions(media)
        clock[0] = 11
        cache.versions(media)
        vp.find_versions = orig_find
        check(len(calls) == 2, "Versionsordner wird nur alle 10 s neu gelesen")

        # ---- Event-Schleife: Aktionen laufen nie im Handler
        tl.current = item
        ui = FakeUI()
        disp = FakeDisp(ui, ["TICK", "Btn_up", "TICK", "Btn_export", "Refresh", "Btn_color_show", "BtnClose"])
        ran = []

        def fake_action(name):
            def act(g):
                ran.append((name, disp.in_handler, ui.widgets["Btn_up"].Enabled))
            return act
        orig_actions = vp.panel_actions
        vp.panel_actions = lambda: dict((k, fake_action(k)) for k in orig_actions())
        g = {"resolve": resolve, "fusion": Obj({"UIManager": ui}), "bmd": FakeBmd(disp)}
        vp.show_panel(g)
        vp.panel_actions = orig_actions
        check([r[0] for r in ran] == ["up", "export", "color_show"], "Klicks ausgefuehrt: {}".format(ran))
        check(not any(r[1] for r in ran), "keine Aktion lief im Event-Handler")
        check(not any(r[2] for r in ran), "Buttons waehrend der Aktion gesperrt")
        check(ui.widgets["Btn_up"].Enabled is True, "Buttons danach wieder frei")
        check(disp.loops == 4, "Event-Schleife nach jeder Aktion neu gestartet ({})".format(disp.loops))
        check("Neuere Version: v03" in ui.widgets["Info"].Text, "Live-Info im Panel")
        check(os.path.isfile(vp.panel_settings_file()), "Position gespeichert")
        check(not disp.win.shown, "Panel nach Schliessen weg")
        check("WindowStaysOnTopHint" in disp.win.props.get("WindowFlags", {}), "Panel bleibt im Vordergrund")
        # Installiertes Skript wird frisch ausgefuehrt (Update greift ohne Panel-Neustart)
        sdir = os.path.join(tmp, "Utility")
        os.makedirs(os.path.join(sdir, "VFX"))
        with open(os.path.join(sdir, "VFX", "Export.py"), "w", encoding="utf-8") as fh:
            fh.write("globals()['resolve'].ran = 'neu'\n")
        open(os.path.join(sdir, "VFX Panel.py"), "w").close()
        g2 = {"resolve": Obj(), "bmd": 1, "__file__": os.path.join(sdir, "VFX Panel.py"), "run_panel": 1}
        vp.run_installed(g2, "export", lambda g: None)
        check(getattr(g2["resolve"], "ran", "") == "neu", "Export: installierte Datei frisch ausgefuehrt")
        hit = []
        vp.run_installed(g2, "up", lambda g: hit.append(1))
        check(hit == [1], "fehlt die Datei: eingebaute Fassung")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n{} Fehler".format(check.failed))
    sys.exit(1 if check.failed else 0)


if __name__ == "__main__":
    main()
