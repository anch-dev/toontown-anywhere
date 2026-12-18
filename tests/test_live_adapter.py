"""World (the adapter onto the running game) against small stand-ins for the game and Panda3D, for behaviour that bit us on a device:
tunnel events need their collision-entry argument, and touches/mouse presses must never count as a human taking over."""
import builtins
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web" / "game"))


class Messenger:
    """Like Panda's: a handler registered with extra args is called with extra args + the arguments the event is sent with."""
    def __init__(self):
        self.handlers = {}

    def accept(self, event, fn, extra=()):
        self.handlers[event] = (fn, list(extra))

    def send(self, event, sent=()):
        fn, extra = self.handlers[event]
        fn(*(extra + list(sent)))


class Btn(str):
    pass


class FakeMouseWatcher:
    def __init__(self):
        self.down = set()

    def is_button_down(self, b):
        return b in self.down


def install_stubs():
    core = types.ModuleType("panda3d.core")
    core.KeyboardButton = types.SimpleNamespace(
        up=lambda: Btn("up"), down=lambda: Btn("down"), left=lambda: Btn("left"), right=lambda: Btn("right"),
        control=lambda: Btn("control"), space=lambda: Btn("space"), ascii_key=lambda ch: Btn(ch))
    core.MouseButton = types.SimpleNamespace(one=lambda: Btn("mouse1"), three=lambda: Btn("mouse3"))
    pkg = types.ModuleType("panda3d")
    pkg.core = core
    sys.modules["panda3d"], sys.modules["panda3d.core"] = pkg, core


class State:
    def __init__(self, name): self.name = name
    def getName(self): return self.name


class Place:
    def __init__(self, state): self.fsm = types.SimpleNamespace(getCurrentState=lambda: State(state))


def make_world(state="walk"):
    install_stubs()
    from anywhere_agent.live import World
    mw = FakeMouseWatcher()
    messenger = Messenger()
    builtins.messenger = messenger
    builtins.base = types.SimpleNamespace(
        cr=types.SimpleNamespace(playGame=types.SimpleNamespace(getPlace=lambda: Place(state))), mouseWatcherNode=mw)
    builtins.localAvatar = object()
    w = World()
    return w, mw, messenger


class TunnelTests(unittest.TestCase):
    def test_tunnel_event_is_sent_with_the_collision_entry_argument(self):
        w, _, m = make_world("walk")
        seen = []
        # exactly how the game registers it: handler(requestStatus, collEntry) with requestStatus as the extra argument
        m.accept("entertunnel_trigger_dd_1225", lambda req, coll: seen.append((req, coll)), [{"zoneId": 1225}])
        self.assertTrue(w.enter_tunnel("entertunnel_trigger_dd_1225"))
        self.assertEqual(seen, [({"zoneId": 1225}, None)])

    def test_the_old_call_shape_really_was_broken(self):
        _, _, m = make_world("walk")
        m.accept("e", lambda req, coll: None, [{}])
        with self.assertRaises(TypeError):
            m.send("e")                        # what the bot used to do

    def test_tunnel_is_refused_outside_the_walking_state_and_the_reason_is_kept(self):
        w, _, m = make_world("battle")
        m.accept("e", lambda req, coll: None, [{}])
        self.assertFalse(w.enter_tunnel("e"))
        w2, _, m2 = make_world("walk")
        self.assertFalse(w2.enter_tunnel("never-registered"))       # KeyError inside: reported, not swallowed silently
        self.assertTrue(w2.last_error)


class TakeoverTests(unittest.TestCase):
    def test_touches_and_mouse_buttons_do_not_pause_the_bot(self):
        w, mw, _ = make_world()
        mw.down = {Btn("mouse1"), Btn("mouse3")}
        self.assertFalse(w.physical_down())

    def test_a_movement_key_does(self):
        w, mw, _ = make_world()
        mw.down = {Btn("w")}
        self.assertTrue(w.physical_down())
        self.assertEqual(w.last_human, "key w")

    def test_closing_the_menu_changes_nothing(self):
        w, mw, _ = make_world()
        mw.down = {Btn("mouse1")}
        w.ignore_mouse = True
        a = w.physical_down()
        w.ignore_mouse = False
        self.assertEqual((a, w.physical_down()), (False, False))


if __name__ == "__main__":
    unittest.main()
