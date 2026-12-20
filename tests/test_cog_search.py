"""Searching the world for the Cog a task wants: scan each street, remember what was seen, go where it was seen, explore the rest."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seeded  # noqa: F401,E402
from test_task_adapters import Clock, FakeWorld, Obj, make_quest, run  # noqa: E402
from anywhere_agent import worldmap  # noqa: E402
from anywhere_agent.agent import Agent  # noqa: E402
from anywhere_agent.store import Store  # noqa: E402

COG_M4 = {"name": "bf", "dept": "m", "level": 4, "skele": False}
COG_S2 = {"name": "cc", "dept": "s", "level": 2, "skele": False}
NEEDS_M3 = {"spec": {"type": "m", "min_level": 3}, "zone_ok": lambda z: True, "key": "cog:m:3:0", "label": "m Cog"}


class Topology(FakeWorld):
    """Donald's Dock-like layout: playground 1000 with streets 1100/1200/1300; each street links back to the playground."""
    def __init__(self, zones, start=1000):
        super().__init__()
        self.zones, self.zone = zones, start
        self.tunnels = []
        self.max_y = {}

    LOAD_RANGE = 50.0                        # a Cog only exists on the client while the toon is within this distance of it

    def step(self, dt=0.05):
        super().step(dt)
        self.max_y[self.zone] = max(self.max_y.get(self.zone, 0.0), self.y)

    def _loaded(self):
        return [c for c in self.zones[self.zone].get("cogs", []) if "y" not in c or abs(self.y - c["y"]) <= self.LOAD_RANGE]

    def street_waypoints(self):
        return [(i, 0.0, y, 0.0) for i, y in enumerate(self.zones[self.zone].get("waypoints", []))]

    def current_canonical_zone(self): return self.zone
    def zone_name(self, z): return "zone-%d" % z
    def tunnel_exits(self):
        return [{"origin": Obj((0, 10 + i, 0)), "event": "ev-%d" % d, "zone": d, "dist": 10 + i} for i, d in enumerate(self.zones[self.zone]["exits"])]
    def scan_cogs(self): return [{k: v for k, v in c.items() if k != "y"} for c in self._loaded()]
    def cog_matcher(self, quest): return NEEDS_M3
    def nearest_cog(self, quest, *a):
        hits = [c for c in self._loaded() if c["dept"] == "m" and c["level"] >= 3]
        return Obj((0, hits[0].get("y", 25), 0)) if hits else None
    def navigation_goal(self, zone, avoid_zones=None): return None            # force the learned-map router
    def tunnel_pos(self, o): return o.pos
    def enter_tunnel(self, event):
        dest = int(event.split("-")[1])
        self.tunnels.append(dest)
        self.zone, self.x, self.y, self.h = dest, 0.0, 0.0, 0.0
        return True


def dd(streets=None):
    z = {1000: {"exits": [1100, 1200, 1300]},
         1100: {"exits": [1000], "cogs": [COG_S2]},
         1200: {"exits": [1000], "cogs": [COG_S2]},
         1300: {"exits": [1000], "cogs": [COG_M4, COG_M4]}}
    z.update(streets or {})
    return z


def make(zones, start=1000, store=None, lines=None):
    w, c = Topology(zones, start), Clock()
    a = Agent(w, clock=c, wall=c, store=store, log=(lines.append if lines is not None else None))
    a.resume()
    a.auto_quests = True
    c.t += 1
    w.quests.append([40, 1, 2000, 0, 0])
    w.quest_objs[40] = make_quest("CogTrackQuest")
    return a, w, c


LONG = {"waypoints": [60, 120, 180]}


def long_streets(match_in=None):
    """Three 200 m streets; Cogs sit far from the tunnel mouth so they are invisible until the street is walked."""
    z = {1000: {"exits": [1100, 1200, 1300]}}
    for st in (1100, 1200, 1300):
        cogs = [dict(COG_S2, y=170)]
        if st == match_in:
            cogs = [dict(COG_M4, y=175)]
        z[st] = {"exits": [1000], "cogs": cogs, **LONG}
    return z


class StreetExplorationTests(unittest.TestCase):
    def test_a_street_is_walked_before_it_is_called_empty(self):
        a, w, c = make(long_streets(match_in=1100), start=1100)
        run(a, w, c, 60)
        self.assertEqual(w.tunnels, [])                       # it did not hop away: it explored and found the Cashbot at the far end
        self.assertGreaterEqual(w.max_y[1100], 100)

    def test_nothing_is_found_near_the_tunnel_mouth_so_it_must_keep_walking(self):
        a, w, c = make(long_streets(match_in=1100), start=1100)
        self.assertIsNone(w.nearest_cog(None))                # at the mouth the Cog does not exist yet
        run(a, w, c, 45)
        self.assertIsNotNone(w.nearest_cog(None))

    def test_leaves_only_after_covering_the_whole_street(self):
        a, w, c = make(long_streets(match_in=None), start=1100)
        run(a, w, c, 120)
        self.assertGreaterEqual(w.max_y[1100], 170)           # walked to the last waypoint (180, within 16 m)
        self.assertIn(1000, w.tunnels)                        # and only then took the tunnel

    def test_does_not_circle_the_tunnels(self):
        a, w, c = make(long_streets(match_in=1300), start=1000)
        run(a, w, c, 400)
        self.assertEqual(w.zone, 1300)
        self.assertLessEqual(len(w.tunnels), 5)               # each street explored once, then the right one: no street/playground shuttling
        for st in (1100, 1200):
            self.assertGreaterEqual(w.max_y.get(st, 0), 150, "street %d was left before being explored" % st)

    def test_the_verbose_log_says_what_is_being_explored(self):
        lines = []
        a, w, c = make(long_streets(match_in=None), start=1100, lines=lines)
        run(a, w, c, 40)
        self.assertTrue(any("exploring zone-1100" in l or "exploring 1100" in l for l in lines), lines[:12])


class CogSearchTests(unittest.TestCase):
    def test_explores_unscanned_streets_until_it_finds_the_cog(self):
        a, w, c = make(dd())
        run(a, w, c, 90)
        self.assertIn(1300, w.tunnels)                                   # found the street that has level-4 Cashbots
        self.assertEqual(w.zone, 1300)

    def test_every_zone_it_passes_is_learned(self):
        a, w, c = make(dd())
        run(a, w, c, 90)
        for z in (1000, 1100, 1200, 1300):
            self.assertIn(z, a.map.zones)
        self.assertEqual(a.map.route(1100, 1300), [1100, 1000, 1300])
        self.assertEqual(len(a.map.zones[1300]["c"]), 2)

    def test_goes_straight_to_a_remembered_sighting_over_learned_links(self):
        a, w, c = make(dd(), start=1200)
        a.map.observe(1000, [1100, 1200, 1300], [], c.t - 30)
        a.map.observe(1200, [1000], [COG_S2], c.t - 20)
        a.map.observe(1300, [1000], [COG_M4], c.t - 25)                  # seen 25 s ago
        run(a, w, c, 30)
        self.assertEqual(w.tunnels[:2], [1000, 1300])                    # 1200 -> playground -> 1300, no detours through 1100

    def test_does_not_shuttle_between_streets_it_just_checked(self):
        nothing = {1100: {"exits": [1000], "cogs": [COG_S2]}, 1200: {"exits": [1000], "cogs": [COG_S2]}, 1300: {"exits": [1000], "cogs": [COG_S2]}}
        a, w, c = make(dd(nothing))
        run(a, w, c, 400)
        self.assertLessEqual(len(w.tunnels), 9)                          # a few exploring hops, then it waits instead of ping-ponging
        self.assertIn("searched every known street", a._plan_note + a._status)

    def test_knowledge_survives_a_restart(self):
        backend = {}
        a, w, c = make(dd(), store=Store(backend))
        run(a, w, c, 90)
        a.store.save("map", a.map.to_dict())
        b, w2, c2 = make(dd(), store=Store(backend))
        self.assertIn(1300, b.map.zones)
        c2.t = c.t + 5
        cands = b.map.candidates(1000, c2.t, sight_match=lambda s: worldmap.cog_matches(NEEDS_M3["spec"], s), note_key="cog:m:3:0")
        self.assertEqual(cands[0][0], 1300)

    def test_cog_grind_searches_streets_too(self):
        a, w, c = make(dd())
        w.quests.clear()
        a.auto_quests = False
        a.auto_cog_grind = True
        run(a, w, c, 90)
        self.assertIn(1300, w.tunnels)

    def test_verbose_log_explains_each_decision(self):
        lines = []
        a, w, c = make(dd(), lines=lines)
        run(a, w, c, 60)
        text = "\n".join(lines)
        self.assertIn("map: entered", text)
        self.assertIn("search:", text)
        self.assertIn("searching for m Cog", text)

    def test_verbose_can_be_switched_off(self):
        lines = []
        a, w, c = make(dd(), lines=lines)
        a.verbose = False
        run(a, w, c, 30)
        self.assertFalse(any("map: entered" in l for l in lines))

    def test_verbose_output_is_rate_limited(self):
        lines = []
        a, w, c = make(dd(), lines=lines)
        for i in range(200):
            a.vlog("x", "line %d" % i)
        self.assertLessEqual(len(lines), 46)
        c.t += 11
        a.vlog("x", "later")
        self.assertTrue(any("dropped" in l for l in lines))


if __name__ == "__main__":
    unittest.main()
