# -*- coding: utf-8 -*-
"""Offline-Test fuer VFX Copy Cuts. Aufruf: python tests/test_copycuts.py"""
import os
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import test_versions as tv  # noqa: E402
import vfx_copycuts as cc  # noqa: E402

check = tv.check
cuts = [(100, 150, 0, "a"), (150, 220, 5, "b"), (300, 350, 0, "c"), (900, 950, 0, "d")]
refs = [(90, 320, 40, "R1")]
pieces, problems = cc.cut_pieces(cuts, refs)
check([p[:5] for p in pieces[:2]] == [["a", "R1", 100, 50, 50], ["b", "R1", 150, 100, 70]],
      "Stuecke a, b: Quelle = Referenz-Offset + Abstand")
check(pieces[2][:5] == ["c", "R1", 300, 250, 20] and pieces[2][5] is False, "c ragt raus: nur 20 Frames, markiert")
check([p[0] for p in problems] == ["c", "d"], "Probleme: c teilweise, d ohne Referenz")
free, blocked = cc.free_pieces(pieces, [(140, 160), (350, 400)])
check([p[0] for p in free] == ["c"] and [p[0] for p in blocked] == ["a", "b"],
      "Zielspur belegt: a und b uebersprungen, c frei (Kante 350 zaehlt nicht)")
check(cc.default_target(["REF", "EASY", "MEDIUM", "REF_cuts"], 1) == 4, "Vorauswahl: vorhandene REF_cuts")
check(cc.default_target(["REF", "EASY"], 1) == 0, "Vorauswahl: neue Spur")
print("\n{} Fehler".format(check.failed))
sys.exit(1 if check.failed else 0)
