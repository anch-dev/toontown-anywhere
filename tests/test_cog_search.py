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

    def current_canonical_zone(self): return self.zone
    def zone_name(self, z): return "zone-%d" % z
    def tunnel_exits(self):
        return [{"origin": Obj((0, 10 + i, 0)), "event": "ev-%d" % d, "zone": d, "dist": 10 + i} for i, d in enumerate(self.zones[self.zone]["exits"])]
    def scan_cogs(self): return list(self.zones[self.zone].get("cogs", []))
    def cog_matcher(self, quest): return NEEDS_M3
    def nearest_cog(self, quest, *a):
        hits = [c for c in self.zones[self.zone].get("cogs", []) if c["dept"] == "m" and c["level"] >= 3]
        return Obj((0, 25, 0)) if hits else None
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
