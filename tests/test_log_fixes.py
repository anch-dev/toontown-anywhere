"""Regressions from the device logs: stuck on the fishing pier, street sections treated as streets, 'arrived' spam at a Cog, lost last cast."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seeded  # noqa: F401,E402
from test_fishing import make  # noqa: E402
from test_navigation import Clock, Sim  # noqa: E402
from test_task_adapters import Base, Obj, run  # noqa: E402
from anywhere_agent import nav  # noqa: E402
from anywhere_agent.live import branch_zone  # noqa: E402


class PierTests(unittest.TestCase):
    def test_a_probe_that_sees_walls_all_round_does_not_trap_the_toon(self):
        sim, c = Sim([]), Clock()
        n, goal = nav.Navigator(clock=c), (0.0, -30.0)              # the Fisherman is behind the toon, on land
        fooled = [0.8] * len(nav.OFFSETS)                           # every ray hits the barrier the toon stands in
        for _ in range(int(20 / 0.05)):
            c.t += 0.05
            if math.dist((sim.x, sim.y), goal) <= 3.0:
                break
            boxed = math.hypot(sim.x, sim.y) < 4.0                  # off the pier the probe is honest again
            act = n.decide(goal, (sim.x, sim.y), sim.h, fooled if boxed else sim.probe(), goal_radius=3.0)
            n.note_motion(act.forward or act.reverse, (sim.x, sim.y))
            sim.move(act, 0.05)
        self.assertLessEqual(math.dist((sim.x, sim.y), goal), 3.0)


class ZoneTests(unittest.TestCase):
    def test_street_sections_count_as_their_street(self):
        for section, street in ((1105, 1100), (1122, 1100), (1235, 1200), (2340, 2300), (5102, 5100)):
            self.assertEqual(branch_zone(section), street)

    def test_playgrounds_and_interiors_are_unchanged(self):
        self.assertEqual(branch_zone(5000), 5000)
        self.assertEqual(branch_zone(2514), 2514)


class CogApproachTests(Base):
    def test_standing_by_a_cog_waits_instead_of_arriving_over_and_over(self):
        lines = []
        self.a._sink = lines.append
        cog = Obj((0.0, 1.0, 0.0))
        self.a.goal = ("object", cog)
        run(self.a, self.w, self.c, 4)
        self.assertEqual(self.a.goal, ("object", cog))              # still on it, so it follows if the Cog walks on
        self.assertEqual(sum("waiting for the battle" in l for l in lines), 1)
        self.assertFalse(any("arrived" in l for l in lines))

    def test_a_cog_that_never_engages_is_given_up(self):
        self.a.goal = ("object", Obj((0.0, 1.0, 0.0)))
        run(self.a, self.w, self.c, 12)
        self.assertGreaterEqual(self.a.stats["giveups"], 1)


class LastCastTests(unittest.TestCase):
    def test_the_pier_is_not_left_while_the_line_is_in_the_water(self):
        a, w, c, _ = make(cap=50)
        run(a, w, c, 4)
        self.assertTrue(w.on_pier)
        w.beans = 0
        w.line_out = lambda spot: True
        run(a, w, c, 2)
        self.assertTrue(w.on_pier)
        w.line_out = lambda spot: False
        run(a, w, c, 0.5)
        self.assertFalse(w.on_pier)


if __name__ == "__main__":
    unittest.main()
