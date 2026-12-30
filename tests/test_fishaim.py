"""Cast aiming, checked by flying the bob the way DistributedFishingSpot.moveBobTask does, frame by frame."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web" / "game"))
from anywhere_agent import fishaim  # noqa: E402


def game_flight(power, water=0.0, dt=1.0 / 60):
    """moveBobTask: start at (0, 3, 8.5) in the aiming node, step until below the water. -> distance out, time."""
    v, a, t = power * 25.0, math.radians(power * 30.0), 0.0
    while True:
        y = 3.0 + v * math.cos(a) * t
        z = 8.5 + v * math.sin(a) * t - 32.2 * t * t / 2.0
        if z < water:
            return y, t
        t += dt


class AimTests(unittest.TestCase):
    def test_the_formula_matches_the_game_flight(self):
        for p in (0.1, 0.4, 0.7, 1.0):
            self.assertAlmostEqual(fishaim.flight(p)[0], game_flight(p)[0], delta=0.45, msg=p)

    def test_solved_power_lands_on_the_distance(self):
        for d in (8.0, 12.0, 16.0, 20.0):
            landed = game_flight(fishaim.solve_power(d))[0]
            self.assertAlmostEqual(landed, d, delta=0.45, msg=d)

    def test_the_old_aim_overshot_by_the_pole_offset(self):
        p = fishaim.solve_power(15.0)
        old = fishaim.solve_power(15.0 + 3.0)                # the old code ignored the 3 units the bob starts ahead
        self.assertAlmostEqual(game_flight(old)[0] - game_flight(p)[0], 3.0, delta=0.45)

    def test_a_swimming_shadow_is_hit_where_it_will_be(self):
        def shadow(ahead):                                   # drifting sideways at 1.5 units a second
            return -3.0 + 1.5 * ahead, 14.0
        power, dx, dy, lead, drift = fishaim.aim((0.0, 0.0), shadow)
        out, _ = game_flight(power)
        h = math.hypot(dx, dy)
        bob = (dx / h * out, dy / h * out)
        real_lead = 0.2 + 0.3 * power + game_flight(power)[1]
        self.assertLess(math.dist(bob, shadow(real_lead)), 1.0)
        self.assertGreater(math.dist(bob, shadow(0.0)), 1.5)        # aiming where it is now would have missed
        self.assertAlmostEqual(drift, 1.5, places=3)

    def test_out_of_reach_is_clamped(self):
        self.assertGreater(fishaim.solve_power(200.0), 0.999)


if __name__ == "__main__":
    unittest.main()
