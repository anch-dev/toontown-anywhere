"""The agent's battle step with the real gag chooser: it must pick through the game's own handlers and log why."""
import sys
import unittest

sys_path_fix = None
try:
    import seeded  # noqa: F401
except ImportError:
    from tests import seeded  # noqa: F401
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web" / "game"))
from test_gagpick import THROW_NAMES, full, gags  # noqa: E402
from test_task_adapters import Clock, FakeWorld, run  # noqa: E402
from anywhere_agent.agent import Agent  # noqa: E402
from anywhere_agent.store import Store  # noqa: E402


class BattleWorld(FakeWorld):
    def __init__(self, cogs, stats):
        super().__init__()
        self.cog_list, self.stats = cogs, stats
        self.state, self.battle = "battle", "Attack"
        self.fighting = True
        self.calls = []

    def town_battle(self): return self
    def battle_state(self): return self.battle
    def _TownBattle__handleAttackPanelDone(self, d): self.calls.append(("attack", d))
    def _TownBattle__handleChooseCogPanelDone(self, d): self.calls.append(("cog", d))
    def _TownBattle__handleRunPanelDone(self, d): self.calls.append(("run", d))
    def battle_cogs(self): return self.cog_list
    def gag_stats(self): return self.stats
    def gag_name(self, t, l): return THROW_NAMES[l] if t == 4 else "t%d l%d" % (t, l)
    def gag_track_name(self, t): return {3: "sound", 4: "throw", 5: "squirt", 6: "drop"}[t]


def make(cogs, stats, store=None):
    w, c, lines = BattleWorld(cogs, stats), Clock(), []
    a = Agent(w, clock=c, log=lines.append, store=store)
    a.resume()
    c.t += 1
    return a, w, c, lines


class BattleIntegrationTests(unittest.TestCase):
    def test_birthday_cake_is_used_and_the_wedding_cake_stays_in_the_bag(self):
        a, w, c, lines = make([{"hp": 42}], full((4,)))
        a.gag_prefs = type(a.gag_prefs).from_dict({"enabled": [4]})
        run(a, w, c, 0.3)
        kind, d = w.calls[0]
        self.assertEqual((kind, d["track"], d["level"]), ("attack", 4, 5))
        self.assertTrue(any("birthday cake" in l and "wedding cake kept in reserve" in l for l in lines), lines)

    def test_the_reason_for_each_choice_is_logged(self):
        a, w, c, lines = make([{"hp": 14}, {"hp": 30}], full((4,)))
        a.gag_prefs = type(a.gag_prefs).from_dict({"enabled": [4]})
        run(a, w, c, 0.3)
        self.assertTrue(any("attack with" in l and "hp)" in l for l in lines), lines)

    def test_the_target_matches_the_gag_chosen_for_it(self):
        a, w, c, lines = make([{"hp": 40}, {"hp": 8}, {"hp": 30}], full((4,)))
        a.gag_prefs = type(a.gag_prefs).from_dict({"enabled": [4]})
        run(a, w, c, 0.2)
        w.battle = "ChooseCog"
        run(a, w, c, 0.2)
        self.assertEqual(w.calls[-1], ("cog", {"mode": "Avatar", "avatar": 1}))

    def test_training_a_track_uses_that_track(self):
        a, w, c, lines = make([{"hp": 30}], full())
        a.set_train_track(5)
        run(a, w, c, 0.3)
        self.assertEqual(w.calls[0][1]["track"], 5)

    def test_out_of_gags_passes(self):
        a, w, c, lines = make([{"hp": 30}], [])
        w.inv = {}
        run(a, w, c, 0.3)
        self.assertEqual(w.calls[0][0:1], ("attack",))
        self.assertEqual(w.calls[0][1], {"mode": "Pass"})

    def test_preferences_are_saved_and_restored(self):
        backend = {}
        a, w, c, lines = make([{"hp": 30}], full(), Store(backend))
        a.set_gag_mode("strongest")
        a.toggle_gag_track(6)
        a.toggle_reserve_uber()
        a.move_track_first(5)
        b = Agent(w, clock=c, store=Store(backend))
        self.assertEqual(b.gag_prefs.mode, "strongest")
        self.assertNotIn(6, b.gag_prefs.enabled)
        self.assertFalse(b.gag_prefs.reserve_uber)
        self.assertEqual(b.gag_prefs.order[0], 5)

    def test_cannot_switch_every_track_off(self):
        a, w, c, lines = make([{"hp": 30}], full())
        for t in (3, 4, 5, 6):
            a.toggle_gag_track(t)
        self.assertTrue(len(a.gag_prefs.enabled) >= 1)

    def test_stats_failure_falls_back_to_the_basic_picker(self):
        a, w, c, lines = make([{"hp": 30}], [])
        w.inv = {(4, 2): 3}
        run(a, w, c, 0.3)
        self.assertEqual(w.calls[0][1]["level"], 2)
        self.assertTrue(any("basic picker" in l for l in lines))


if __name__ == "__main__":
    unittest.main()
