"""Builds the real Hud against stand-ins for Panda3D's GUI, then opens every tab and presses every button. It cannot check how the menu
looks, but it catches wrong method names, bad layouts of the code, and buttons wired to things that do not exist."""
import builtins
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seeded  # noqa: F401,E402
from test_battle_integration import BattleWorld  # noqa: E402
from test_gagpick import full  # noqa: E402
from test_task_adapters import Clock  # noqa: E402
from anywhere_agent.agent import Agent  # noqa: E402
from anywhere_agent.store import Store  # noqa: E402


class Widget:
    instances = []

    def __init__(self, *a, **kw):
        self.kw = dict(kw)
        self.hidden = False
        self.text = kw.get("text", "")
        Widget.instances.append(self)

    def __setitem__(self, k, v): self.kw[k] = v
    def __getitem__(self, k): return self.kw.get(k)
    def show(self): self.hidden = False
    def hide(self): self.hidden = True
    def isHidden(self): return self.hidden
    def setText(self, t): self.text = t
    def setItems(self, items): self.kw["items"] = items
    def setTag(self, *a): pass
    def removeNode(self): pass
    def setPos(self, *a): pass
    def attachNewNode(self, *a): return Widget()
    def setLightOff(self): pass


class LineSegs:
    def __getattr__(self, name): return lambda *a, **k: Widget()


def install_gui_stubs():
    dg = types.ModuleType("direct.gui.DirectGui")
    for n in ("DirectButton", "DirectFrame", "DirectLabel", "DirectOptionMenu"):
        setattr(dg, n, Widget)
    ost = types.ModuleType("direct.gui.OnscreenText")
    ost.OnscreenText = Widget
    core = types.ModuleType("panda3d.core")
    core.LineSegs, core.VBase4 = LineSegs, tuple
    core.TextNode = types.SimpleNamespace(ALeft=0)
    for name, mod in (("direct", types.ModuleType("direct")), ("direct.gui", types.ModuleType("direct.gui")), ("direct.gui.DirectGui", dg),
                      ("direct.gui.OnscreenText", ost), ("panda3d", types.ModuleType("panda3d")), ("panda3d.core", core)):
        sys.modules[name] = mod
    builtins.base = types.SimpleNamespace(
        aspect2d=Widget(), a2dTopLeft=Widget(), a2dBottomLeft=Widget(), getAspectRatio=lambda: 1.78, accept=lambda *a, **k: None,
        taskMgr=None, cr=None)
    builtins.render = Widget()


def make_hud(share=True):
    install_gui_stubs()
    Widget.instances = []
    if share:
        sys.modules["platform"] = types.SimpleNamespace(window=types.SimpleNamespace(ttaShareLog=lambda: True))
    else:
        sys.modules["platform"] = types.SimpleNamespace(window=types.SimpleNamespace())
    from anywhere_agent.hud import Hud
    w = BattleWorld([{"hp": 30}], full())
    w.state = "walk"
    c = Clock()
    a = Agent(w, clock=c, wall=c, store=Store({}), log=lambda l: None)
    return Hud(a), a, w


def buttons(hud):
    return [b for b in hud._menu_buttons if b.kw.get("command")]


class HudTests(unittest.TestCase):
    def tearDown(self):
        sys.modules.pop("platform", None)

    def test_menu_builds_and_opens(self):
        hud, a, w = make_hud()
        hud.toggle_menu()
        self.assertFalse(hud._panel.isHidden())
        self.assertTrue(w.ignore_mouse)
        hud.toggle_menu()
        self.assertTrue(hud._panel.isHidden())
        self.assertFalse(w.ignore_mouse)

    def test_every_tab_opens_and_shows_one_frame_at_a_time(self):
        hud, a, w = make_hud()
        hud.toggle_menu()
        for name in hud.TABS:
            hud.show_tab(name)
            visible = [n for n, fr in hud._tab_frames.items() if not fr.isHidden()]
            self.assertEqual(visible, [name])

    def test_tab_contents_are_filled_in(self):
        hud, a, w = make_hud()
        hud.toggle_menu()
        hud.show_tab("CONTROL")
        self.assertIn("Laff", hud._c_status.text)
        self.assertIn("Battles", hud._c_stats.text)
        hud.show_tab("GAGS")
        self.assertIn("Strategy: efficient", hud._g_summary.text)
        hud.show_tab("MAP")
        self.assertIn("Known:", hud._m_text.text)
        hud.show_tab("LOG")
        self.assertIn("Bot:", hud._activity.text)

    def test_every_button_can_be_pressed_without_error(self):
        hud, a, w = make_hud()
        hud.toggle_menu()
        for b in buttons(hud):
            b.kw["command"]()
            hud.refresh_menu(force=True)

    def test_gag_buttons_change_the_saved_preferences(self):
        hud, a, w = make_hud()
        hud.toggle_menu()
        hud.show_tab("GAGS")
        hud._b["mode_strongest"].kw["command"]()
        self.assertEqual(a.gag_prefs.mode, "strongest")
        hud._b["train_5"].kw["command"]()
        self.assertEqual((a.gag_prefs.train, a.gag_prefs.mode), (5, "train"))
        hud._b["train_none"].kw["command"]()
        self.assertIsNone(a.gag_prefs.train)
        hud._b["use_6"].kw["command"]()
        self.assertNotIn(6, a.gag_prefs.enabled)
        hud._b["first_5"].kw["command"]()
        self.assertEqual(a.gag_prefs.order[0], 5)
        hud._b["reserve"].kw["command"]()
        self.assertFalse(a.gag_prefs.reserve_uber)
        hud.refresh_menu(force=True)
        self.assertEqual(a.gag_prefs.mode, "strongest")                  # switching training off restores the strategy used before it
        self.assertEqual(hud._b["mode_strongest"]["frameColor"], hud.ON)
        self.assertEqual(hud._b["use_6"]["frameColor"], hud.OFF)

    def test_mode_toggles_show_their_state(self):
        hud, a, w = make_hud()
        hud.toggle_menu()
        hud._b["tasks"].kw["command"]()
        hud.refresh_menu(force=True)
        self.assertEqual(hud._b["tasks"]["text"], "TASKS: ON")
        self.assertEqual(hud._b["tasks"]["frameColor"], hud.ON)
        hud._b["verbose"].kw["command"]()
        hud.refresh_menu(force=True)
        self.assertEqual(hud._b["verbose"]["text"], "LOG: OFF")

    def test_start_and_pause_buttons_drive_the_agent(self):
        hud, a, w = make_hud()
        hud.toggle_menu()
        hud._b["start"].kw["command"]()
        self.assertFalse(a.paused)
        hud._b["pause"].kw["command"]()
        self.assertTrue(a.paused)

    def test_share_button_exists_only_where_the_page_offers_it(self):
        hud, a, w = make_hud(share=True)
        hud.toggle_menu()
        self.assertIsNotNone(hud._share_button)
        self.assertIsNotNone(hud._share_button.kw["command"])
        hud2, a2, w2 = make_hud(share=False)
        hud2.toggle_menu()
        self.assertIsNone(hud2._share_button)

    def test_the_per_frame_update_path_works_with_the_menu_open_and_closed(self):
        hud, a, w = make_hud()
        hud.update("status", ["line"], None, None)
        hud.toggle_menu()
        hud.update("status", ["line"], (1, 2, 3), (0, 0, 0))
        a.resume()
        hud.update("status", ["line"], (1, 2, 3), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
