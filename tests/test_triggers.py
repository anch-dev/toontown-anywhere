"""Doors, tunnel mouths and NPCs fire when walked into. The bot must keep out of them unless they are the target."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seeded  # noqa: F401,E402
from test_cog_search import dd, make  # noqa: E402
from test_navigation import Clock, Sim  # noqa: E402
from test_task_adapters import Base, Obj, run  # noqa: E402
from anywhere_agent import nav  # noqa: E402


def walk(goal, zones, avoid, seconds=90):
    """Walks an open field; returns (arrived, set of zone indexes the toon stepped into)."""
    sim, c, hit = Sim([]), Clock(), set()
    n, act, t_dec = nav.Navigator(clock=c), None, -1
    for _ in range(int(seconds / 0.05)):
        c.t += 0.05
        for i, (x, y, r) in enumerate(zones):
            if math.hypot(sim.x - x, sim.y - y) < r:
                hit.add(i)
        if math.dist((sim.x, sim.y), goal) <= 2.5:
            return True, hit
        if act is None or c.t - t_dec >= 0.1:
            act = n.decide(goal, (sim.x, sim.y), sim.h, sim.probe(), goal_radius=2.5, avoid=zones if avoid else ())
            t_dec = c.t
            if act.give_up:
                return False, hit
        sim.move(act, 0.05)
    return False, hit


class RouteAroundTriggerTests(unittest.TestCase):
    ZONES = [(0, 30, 9.0), (6, 60, 5.0)]          # a tunnel mouth and a door right on the straight line

    def test_without_the_zones_the_toon_walks_into_them(self):
        arrived, hit = walk((0, 80), self.ZONES, avoid=False)
        self.assertTrue(arrived)
        self.assertIn(0, hit)

    def test_with_the_zones_it_goes_round_and_still_arrives(self):
        arrived, hit = walk((0, 80), self.ZONES, avoid=True)
        self.assertTrue(arrived)
        self.assertEqual(hit, set())


class AgentTriggerTests(Base):
    def test_the_target_s_own_trigger_is_not_avoided(self):
        door = Obj((0, 30, 0), name="d")
        self.w.trigger_zones = lambda: [(0, 30, 5.0, ("building", id(door))), (9, 9, 4.0, ("npc", 5))]
        self.a.goal = ("building", door)
        self.assertEqual(self.a._avoid_zones(), [(9, 9, 4.0)])

    def test_a_point_inside_a_trigger_is_moved_outside_it(self):
        self.a._zones = [(0, 0, 9.0, ("tunnel", "e"))]
        x, y = self.a._safe_point(1.0, 2.0)
        self.assertGreater(math.hypot(x, y), 11.0)
        self.assertEqual(self.a._safe_point(40.0, 40.0), (40.0, 40.0))

    def test_an_unplanned_building_is_left_quickly(self):
        self.w.interior = True
        self.w.exit_door = Obj((0, 10, 0), name="out")
        run(self.a, self.w, self.c, 3)
        self.assertIn(("enter", "out"), self.w.actions)


class AccidentalEntryTests(unittest.TestCase):
    def test_a_zone_change_the_bot_did_not_choose_is_counted_and_logged(self):
        lines = []
        a, w, c = make(dd(), lines=lines)
        run(a, w, c, 0.2)                               # before the bot has reached any tunnel on purpose
        w.zone = 1200                                   # walked into something
        a._scan_at = -99.0
        run(a, w, c, 1)
        self.assertEqual(a.stats["accidents"], 1)
        self.assertTrue(any("by accident" in l for l in lines))

    def test_tunnels_the_bot_takes_on_purpose_are_not_accidents(self):
        a, w, c = make(dd())
        run(a, w, c, 90)
        self.assertGreater(len(w.tunnels), 0)
        self.assertEqual(a.stats["accidents"], 0)


if __name__ == "__main__":
    unittest.main()
