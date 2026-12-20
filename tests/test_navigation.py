"""Navigation tests in a small 2D world with walls: the Navigator must reach targets around obstacles, escape dead ends, and give up on
unreachable targets instead of freezing."""
import math
import sys
import unittest

sys_path_fix = None
try:
    import seeded  # noqa: F401
except ImportError:
    from tests import seeded  # noqa: F401
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web" / "game"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from anywhere_agent import geometry, nav  # noqa: E402


class Clock:
    t = 0.0
    def __call__(self): return self.t


class Sim:
    """Toon at (x, y) heading h (deg, +left). Rectangles are walls (x0, y0, x1, y1)."""
    R = 0.9

    def __init__(self, walls, start=(0.0, 0.0), heading=0.0):
        self.walls, (self.x, self.y), self.h = walls, start, heading

    def blocked(self, x, y, r=None):
        r = self.R if r is None else r
        return any(x0 - r < x < x1 + r and y0 - r < y < y1 + r for x0, y0, x1, y1 in self.walls)

    def rel(self, tx, ty):
        dx, dy, r = tx - self.x, ty - self.y, math.radians(self.h)
        return (dx * math.cos(r) + dy * math.sin(r), -dx * math.sin(r) + dy * math.cos(r))

    def probe(self):
        out = []
        for off in nav.OFFSETS:
            a = math.radians(self.h + off)
            dx, dy = -math.sin(a), math.cos(a)
            lat = (-dy * 0.6, dx * 0.6)
            best = nav.LOOK
            for sx, sy in ((0, 0), lat, (-lat[0], -lat[1])):
                d = 0.0
                while d < best:
                    if self.blocked(self.x + sx + dx * d, self.y + sy + dy * d, 0.05):
                        best = d
                        break
                    d += 0.25
            out.append(best)
        return out

    def move(self, action, dt):
        if action.left: self.h += 90 * dt
        if action.right: self.h -= 90 * dt
        sp = 8.0 if action.forward else (-4.0 if action.reverse else 0.0)
        if sp:
            a = math.radians(self.h)
            nx, ny = self.x - math.sin(a) * sp * dt, self.y + math.cos(a) * sp * dt
            if not self.blocked(nx, ny):
                self.x, self.y = nx, ny
            elif not self.blocked(nx, self.y):
                self.x = nx
            elif not self.blocked(self.x, ny):
                self.y = ny


def navigate(sim, goal, seconds=90, probe=True, arrive=2.0):
    c = Clock()
    n = nav.Navigator(clock=c)
    dt = 0.05
    for _ in range(int(seconds / dt)):
        c.t += dt
        if math.dist((sim.x, sim.y), goal) <= arrive:
            return "arrived", c.t, n
        act = n.decide(goal, (sim.x, sim.y), sim.h, sim.probe() if probe else None, goal_radius=arrive)
        if act.give_up:
            return "gave up", c.t, n
        sim.move(act, dt)
    return "timeout", c.t, n


class NavigationTests(unittest.TestCase):
    def test_open_field(self):
        r, t, _ = navigate(Sim([]), (10, 40))
        self.assertEqual(r, "arrived")
        self.assertLess(t, 8)

    def test_wall_in_the_way(self):
        r, t, _ = navigate(Sim([(-15, 15, 15, 17)]), (0, 40))
        self.assertEqual(r, "arrived", t)

    def test_wall_with_a_gap(self):
        walls = [(-30, 15, -3, 17), (3, 15, 30, 17)]
        r, t, _ = navigate(Sim(walls), (-20, 40))
        self.assertEqual(r, "arrived", t)

    def test_goal_behind_the_closed_side_of_a_u(self):
        # U open toward the start: arms up the sides, back wall far side; goal is behind the back wall
        walls = [(-10, 12, -8, 30), (8, 12, 10, 30), (-10, 30, 10, 32)]
        r, t, _ = navigate(Sim(walls), (0, 42), seconds=150)
        self.assertEqual(r, "arrived", t)

    def test_start_inside_a_dead_end(self):
        walls = [(-6, 0, -4, 30), (4, 0, 6, 30), (-6, 30, 6, 32)]
        sim = Sim(walls, start=(0, 20), heading=0)
        r, t, _ = navigate(sim, (0, 50), seconds=150)
        self.assertEqual(r, "arrived", t)

    def test_around_a_building_to_a_door_on_the_far_side(self):
        r, t, _ = navigate(Sim([(-12, 10, 12, 30)]), (0, 40), seconds=120)
        self.assertEqual(r, "arrived", t)

    def test_unreachable_goal_gives_up_instead_of_freezing(self):
        walls = [(-30, -30, 30, -28), (-30, 28, 30, 30), (-30, -30, -28, 30), (28, -30, 30, 30), (-6, 18, 6, 20), (-6, 24, 6, 26), (-6, 18, -4, 26), (4, 18, 6, 26)]
        r, t, _ = navigate(Sim(walls), (0, 22), seconds=200)   # goal inside a sealed box
        self.assertEqual(r, "gave up", t)

    def test_without_a_probe_it_still_never_freezes_silently(self):
        r, t, n = navigate(Sim([(-25, 15, 25, 17)]), (0, 40), probe=False, seconds=120)
        self.assertIn(r, ("arrived", "gave up"))

    def test_free_distance_interpolation_uses_the_worse_neighbour(self):
        free = [7.0] * len(nav.OFFSETS)
        free[nav.OFFSETS.index(25)] = 1.0
        self.assertEqual(nav.Navigator._free_at(free, 20), 1.0)
        self.assertEqual(nav.Navigator._free_at(free, -50), 7.0)

    def test_goal_buried_in_solid_geometry_is_approached_not_declared_walled_in(self):
        # a tunnel mouth / door / NPC sits inside or against solid walls: the toon must get as close as the walls allow
        r, t, _ = navigate(Sim([(-6, 40, 6, 44)]), (0, 42), arrive=4.0)
        self.assertEqual(r, "arrived", t)

    def test_goal_at_the_back_of_a_three_sided_alcove(self):
        walls = [(-5, 38, -3, 50), (3, 38, 5, 50), (-5, 50, 5, 52)]
        r, t, _ = navigate(Sim(walls), (0, 46), arrive=3.0)
        self.assertEqual(r, "arrived", t)

    def test_big_fenced_area_with_a_distant_gap_is_not_called_walled_in(self):
        # a playground-sized fence: the goal is just outside, right next to the start, but the only gap is ~90 m away.
        fence = [(-50, -50, 50, -48), (-50, 48, 50, 50), (-50, -50, -48, 50), (48, -50, 50, 20), (48, 32, 50, 50)]
        sim = Sim(fence, start=(30, 0), heading=0)
        r, t, n = navigate(sim, (60, 0), seconds=230, arrive=3.0)
        self.assertEqual(r, "arrived", t)

    def test_long_open_walk_does_not_exhaust_the_search_budget(self):
        r, t, n = navigate(Sim([(-5, 100, 5, 102)]), (0, 190), seconds=120, arrive=3.0)
        self.assertEqual(r, "arrived", t)

    def test_map_is_kept_across_goals_and_dropped_after_a_teleport(self):
        c = Clock()
        n = nav.Navigator(clock=c)
        free = [3.0] * len(nav.OFFSETS)
        n.decide((0, 50), (0, 0), 0.0, free)
        known = len(n.walls)
        self.assertGreater(known, 0)
        n.reset(keep_map=True)
        self.assertEqual(len(n.walls), known)
        c.t += 1
        n.decide((0, 50), (200, 0), 0.0, [nav.LOOK] * len(nav.OFFSETS))     # 200 m away at once: a tunnel
        self.assertEqual(len(n.walls), 0)

    def test_reaching_a_point_exactly_at_the_wall_arrival_radius(self):
        sim = Sim([(-5, 10, 5, 12)])
        r, t, _ = navigate(sim, (0, 9.0), arrive=3.0)
        self.assertEqual(r, "arrived")


# ---- the agent driving the navigator through a walled world ----
from test_task_adapters import FakeWorld, Obj, turnin  # noqa: E402
from anywhere_agent.agent import Agent  # noqa: E402


class WalledWorld(FakeWorld):
    def __init__(self, walls):
        super().__init__()
        self.sim = Sim(walls)

    def probe_free(self, offsets, look):
        self.sim.x, self.sim.y, self.sim.h = self.x, self.y, self.h
        return self.sim.probe()

    def step(self, dt=0.05):
        if self.state != "walk":
            return
        self.sim.x, self.sim.y, self.sim.h = self.x, self.y, self.h

        class A: pass
        a = A()
        a.left, a.right = bool(self.inputs.get("turnLeft")), bool(self.inputs.get("turnRight"))
        a.forward, a.reverse = bool(self.inputs.get("forward")), bool(self.inputs.get("reverse"))
        self.sim.move(a, dt)
        self.x, self.y, self.h = self.sim.x, self.sim.y, self.sim.h


def run_agent(agent, world, clock, seconds, dt=0.05):
    for _ in range(int(seconds / dt)):
        clock.t += dt
        agent.tick()
        world.step(dt)


class AgentNavigationTests(unittest.TestCase):
    def make(self, walls, lines=None):
        from test_task_adapters import Clock as TClock
        w, c = WalledWorld(walls), TClock()
        a = Agent(w, clock=c, log=(lines.append if lines is not None else None))
        a.resume()
        c.t += 1.0
        return a, w, c

    def test_goto_a_point_behind_a_wall(self):
        a, w, c = self.make([(-15, 15, 15, 17)])
        a.goto(0, 40)
        run_agent(a, w, c, 40)
        self.assertIsNone(a.goal)
        self.assertLess(math.dist((w.x, w.y), (0, 40)), 3.0)

    def test_npc_behind_a_building_is_reached_and_talked_to(self):
        a, w, c = self.make([(-12, 10, 12, 30)])
        w.npcs[7] = Obj((0, 45, 0), npcId=7)
        w.npc_types[7] = turnin.NPC_REGULAR
        a.goto_npc(7)
        run_agent(a, w, c, 60)
        self.assertIn(("interact", 7), w.actions)

    def test_unreachable_target_is_dropped_not_frozen_on(self):
        sealed = [(-30, -30, 30, -28), (-30, 28, 30, 30), (-30, -30, -28, 30), (28, -30, 30, 30), (-6, 18, 6, 20), (-6, 24, 6, 26), (-6, 18, -4, 26), (4, 18, 6, 26)]
        lines = []
        a, w, c = self.make(sealed, lines)
        a.goto(0, 22)
        run_agent(a, w, c, 200)
        self.assertIsNone(a.goal)
        self.assertTrue(any("giving up" in l for l in lines), lines)
        self.assertFalse(a.paused)                       # one unreachable target must not stop the whole bot

    def test_several_unreachable_targets_in_a_row_pause_with_a_clear_reason(self):
        a, w, c = self.make([])
        for _ in range(4):
            a.goal = ("point", 0, 30, 0)
            a._abandon("unreachable")
        self.assertTrue(a.paused)
        self.assertTrue(any("please take over" in l for l in a.log))

    def test_solid_npc_keeps_the_toon_short_but_the_interaction_still_happens(self):
        # a thick pillar around the NPC: the toon can get within ~5 m, never the 3 m arrival radius
        a, w, c = self.make([(-4, 38, 4, 46)])
        w.npcs[9] = Obj((0, 42, 0), npcId=9)
        w.npc_types[9] = turnin.NPC_REGULAR
        a.goto_npc(9)
        run_agent(a, w, c, 80)
        self.assertIn(("interact", 9), w.actions)

    def test_vanished_target_drops_the_goal(self):
        a, w, c = self.make([])
        gone = Obj((0, 30, 0))
        a.goal = ("object", gone)

        def boom(o):
            raise RuntimeError("removed")
        w.obj_pos = boom
        run_agent(a, w, c, 10)
        self.assertIsNone(a.goal)

    def test_bot_lines_reach_the_diagnostic_sink_with_a_heartbeat(self):
        lines = []
        a, w, c = self.make([], lines)
        a.goto(0, 200)
        run_agent(a, w, c, 45)
        self.assertTrue(all(l.startswith("[bot] ") for l in lines))
        self.assertTrue(any(l.startswith("[bot] hb ") for l in lines), lines)
        self.assertTrue(any("goal: point" in l for l in lines))


if __name__ == "__main__":
    unittest.main()
