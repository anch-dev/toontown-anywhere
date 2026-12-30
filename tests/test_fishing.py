"""Auto fishing: walk to a free pier, cast, sell to the Fisherman when the bucket is full, stop when the jellybeans are gone."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seeded  # noqa: F401,E402
from test_task_adapters import Clock, FakeWorld, Obj, run  # noqa: E402
from anywhere_agent import geometry  # noqa: E402
from anywhere_agent.agent import Agent  # noqa: E402


class Pond(FakeWorld):
    """A playground with one pier at y=20 and a Fisherman at y=40. Each cast costs a bean and lands one fish."""
    def __init__(self):
        super().__init__()
        self.playground = True
        self.spot, self.npc_obj = Obj((0, 20, 0)), Obj((0, 40, 0), npcId=2004)
        self.on_pier, self.tank, self.cap, self.beans, self.gui = False, 0, 3, 20, False
        self.last_cast = -99.0
        self.t = 0.0

    def fish_tank(self): return self.tank, self.cap
    def jellybeans(self): return self.beans
    def cast_cost(self): return 2
    def nearest_fishing_spot(self, quest): return self.spot
    def fishing_spot_pos(self, s): return s.pos
    def fisherman(self): return self.npc_obj
    def active_fishing_spot(self): return self.spot if self.on_pier else None
    def fishing_entry_pending(self): return False

    def enter_fishing(self, spot):
        self.actions.append(("pier",))
        self.on_pier, self.state = True, "fishing"
        return True

    def leave_fishing(self, spot):
        self.actions.append(("leave",))
        self.on_pier, self.state = False, "walk"

    def cast_tick(self, spot):
        self.t += 0.05
        if self.t - self.last_cast < 1.0:
            return "Waiting for a bite."
        self.last_cast = self.t
        self.beans -= 2
        self.tank += 1
        self.actions.append(("cast",))
        return "Casting toward a fish."

    def talk_fisherman(self, npc):
        self.actions.append(("talk",))
        self.gui, self.state = True, "purchase"
        return True

    def sell_fish(self):
        if not self.gui:
            return False
        self.actions.append(("sell", self.tank))
        self.beans += 5 * self.tank
        self.tank, self.gui, self.state = 0, False, "walk"
        return True


def make(**kw):
    w, c, lines = Pond(), Clock(), []
    for k, v in kw.items():
        setattr(w, k, v)
    a = Agent(w, clock=c, wall=c, log=lines.append)
    a.resume()
    a.toggle_auto_fish()
    c.t += 1
    return a, w, c, lines


def kinds(w):
    return [x[0] for x in w.actions]


class AutoFishingTests(unittest.TestCase):
    def test_walks_to_the_pier_and_casts(self):
        a, w, c, _ = make()
        run(a, w, c, 8)
        self.assertEqual(kinds(w)[:2], ["pier", "cast"])

    def test_full_bucket_is_sold_and_fishing_resumes(self):
        a, w, c, lines = make()
        run(a, w, c, 40)
        k = kinds(w)
        self.assertIn(("sell", 3), w.actions)
        self.assertLess(k.index("leave"), k.index("talk"))
        self.assertIn("cast", k[k.index("sell"):])                      # back on the pier afterwards
        self.assertGreaterEqual(a.stats["fish_sold"], 3)
        self.assertTrue(any("sold 3 fish" in l for l in lines))

    def test_out_of_jellybeans_with_fish_aboard_sells_first(self):
        a, w, c, _ = make(beans=4, cap=10)
        run(a, w, c, 30)
        self.assertIn("sell", kinds(w))

    def test_out_of_jellybeans_and_nothing_to_sell_pauses_with_the_reason(self):
        a, w, c, lines = make(beans=1)
        run(a, w, c, 3)
        self.assertTrue(a.paused)
        self.assertFalse(a.auto_fish)
        self.assertTrue(any("out of jellybeans" in l for l in lines))
        self.assertNotIn("cast", kinds(w))

    def test_switching_it_off_gets_off_the_pier(self):
        a, w, c, _ = make(cap=50)                  # a bucket that does not fill during the test
        run(a, w, c, 6)
        self.assertTrue(w.on_pier)
        a.toggle_auto_fish()
        self.assertFalse(w.on_pier)

    def test_no_pier_in_a_street_heads_to_the_playground(self):
        a, w, c, lines = make()
        w.playground = False
        w.nearest_fishing_spot = lambda q: None
        run(a, w, c, 2)
        self.assertTrue(any("travel route" in l for l in lines), lines)


class CatchAndSellTests(unittest.TestCase):
    def test_every_catch_is_announced(self):
        a, w, c, lines = make(cap=10)
        w.last_fish = lambda: "Clown Fish (12 oz)"
        run(a, w, c, 8)
        self.assertTrue(any("caught Clown Fish (12 oz)! bucket 1/10" in l for l in lines), lines)
        self.assertGreaterEqual(a.stats["fish_caught"], 2)

    def test_a_fishing_task_with_a_full_bucket_sells_before_fishing_more(self):
        a, w, c, lines = make(cap=3)
        a.toggle_auto_fish()                                   # off: the task planner is in charge
        w.tank = 3
        self.assertTrue(a._bucket_full())
        goal = a._sell_goal()
        self.assertEqual(goal[0], "fisherman")
        a.goal = goal
        run(a, w, c, 12)
        self.assertIn(("sell", 3), w.actions)
        self.assertEqual(w.tank, 0)


class CastAimTests(unittest.TestCase):
    """The old adapter used atan2(dx, dy), which aims at the mirror image of the fish."""
    def forward(self, heading):
        r = math.radians(heading)
        return -math.sin(r), math.cos(r)           # Panda: heading 0 faces +y, positive turns left

    def test_heading_points_at_the_fish(self):
        for dx, dy in ((5, 10), (-5, 10), (8, -3)):
            fx, fy = self.forward(geometry.heading_error(dx, dy))
            d = math.hypot(dx, dy)
            self.assertAlmostEqual(fx, dx / d, places=6)
            self.assertAlmostEqual(fy, dy / d, places=6)

    def test_the_old_formula_was_mirrored(self):
        fx, _ = self.forward(math.degrees(math.atan2(5, 10)))
        self.assertLess(fx, 0)                     # fish to the right, cast to the left


if __name__ == "__main__":
    unittest.main()
