"""The steering smoother: proportional turn pulses, no immediate reversals, forward kept while turning a little."""
import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seeded  # noqa: F401,E402
from test_navigation import Clock, Sim  # noqa: E402
from anywhere_agent import nav, steer  # noqa: E402


def act(err, forward=True):
    return nav.Action(left=err > 7, right=err < -7, forward=forward, err=err)


class HumanizerUnitTests(unittest.TestCase):
    def setUp(self):
        self.c = Clock()
        self.h = steer.Humanizer(clock=self.c, rng=random.Random(5), jitter=False)

    def tick(self, a, n=1, dt=0.02):
        out = []
        for _ in range(n):
            self.c.t += dt
            out.append(self.h.apply(a))
        return out

    def test_small_error_is_ignored_and_the_toon_keeps_walking(self):
        self.assertEqual(self.tick(act(4.0))[0], (False, False, True, False))

    def test_a_turn_is_a_pulse_proportional_to_the_angle_then_a_coast(self):
        outs = self.tick(act(40.0), n=60)                    # 1.2 s at 50 Hz (the toon does not turn here, so the error stays 40)
        first = 0
        while first < len(outs) and outs[first][0]:
            first += 1                                       # length of the first pulse
        held = first * 0.02
        self.assertAlmostEqual(held, 40.0 / steer.TURN_RATE, delta=0.1)
        self.assertFalse(outs[first][0] or outs[first][1])   # then it lets go and coasts

    def test_a_big_turn_is_capped_so_it_can_re_aim_mid_turn(self):
        outs = self.tick(act(170.0), n=60)
        first = 0
        while first < len(outs) and outs[first][0]:
            first += 1
        self.assertLessEqual(first * 0.02, steer.MAX_PULSE + 0.05)
        self.assertGreaterEqual(first * 0.02, steer.MAX_PULSE - 0.05)

    def test_no_immediate_reversal_for_a_modest_error(self):
        self.tick(act(30.0), n=40)                           # turn left, finish the pulse and the coast
        out = self.tick(act(-20.0), n=3)                     # the heading target flickers to the other side
        self.assertTrue(all(not r for l, r, f, rv in out))

    def test_a_large_correction_is_allowed_to_reverse(self):
        self.tick(act(30.0), n=40)
        out = self.tick(act(-80.0), n=40)
        self.assertTrue(any(r for l, r, f, rv in out))

    def test_forward_is_dropped_for_a_sharp_turn_but_kept_for_a_gentle_one(self):
        self.assertFalse(self.tick(act(90.0))[0][2])
        h2 = steer.Humanizer(clock=Clock(), jitter=False)
        self.assertTrue(h2.apply(act(20.0))[2])

    def test_manoeuvres_pass_straight_through(self):
        m = nav.Action(reverse=True, left=True, status="backing out")          # err is None
        self.assertEqual(self.h.apply(m), (True, False, False, True))

    def test_aim_noise_is_small_and_slow(self):
        h = steer.Humanizer(clock=self.c, rng=random.Random(9), jitter=True)
        vals = []
        for _ in range(200):
            self.c.t += 0.1
            vals.append(h._aim_noise(self.c.t))
        self.assertLess(max(abs(v) for v in vals), 3.0)
        self.assertGreater(len(set(round(v, 2) for v in vals)), 5)             # it does vary


class WeaveTests(unittest.TestCase):
    """Direction changes while walking around obstacles: the smoother must reduce them without losing time."""
    def walk(self, walls, goal, humanize, seconds=150, arrive=2.5):
        sim, c = Sim(walls), Clock()
        n, h = nav.Navigator(clock=c), steer.Humanizer(clock=c)
        flips, last, dt, a, t_dec = 0, 0, 0.05, None, -1
        for _ in range(int(seconds / dt)):
            c.t += dt
            if math.dist((sim.x, sim.y), goal) <= arrive:
                return c.t, flips
            if a is None or c.t - t_dec >= 0.1:
                a = n.decide(goal, (sim.x, sim.y), sim.h, sim.probe(), goal_radius=arrive)
                t_dec = c.t
                if a.give_up:
                    return None, flips
            l, r, f, rv = h.apply(a) if humanize else (a.left, a.right, a.forward, a.reverse)
            n.note_motion(f or rv, (sim.x, sim.y))
            d = 1 if l else (-1 if r else 0)
            if d:
                flips += 1 if (last and d != last) else 0
                last = d

            class M: pass
            m = M()
            m.left, m.right, m.forward, m.reverse = l, r, f, rv
            sim.move(m, dt)
        return None, flips

    def test_fewer_direction_changes_and_about_the_same_time(self):
        cases = [("building", [(-12, 10, 12, 30)], (0, 40)),
                 ("gap", [(-30, 15, -3, 17), (3, 15, 30, 17)], (-20, 40)),
                 ("u-trap", [(-10, 12, -8, 30), (8, 12, 10, 30), (-10, 30, 10, 32)], (0, 42))]
        for name, walls, goal in cases:
            t_naive, f_naive = self.walk(walls, goal, False)
            t_human, f_human = self.walk(walls, goal, True)
            self.assertIsNotNone(t_naive, name)
            self.assertIsNotNone(t_human, name)
            self.assertLessEqual(f_human, f_naive * 0.75, "%s: %d vs %d direction changes" % (name, f_human, f_naive))
            self.assertLessEqual(t_human, t_naive * 1.25 + 2.0, name)

    def test_a_straight_run_stays_straight(self):
        t, flips = self.walk([], (10, 60), True)
        self.assertIsNotNone(t)
        self.assertEqual(flips, 0)


if __name__ == "__main__":
    unittest.main()
