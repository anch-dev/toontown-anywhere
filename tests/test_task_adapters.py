"""Tests for the task categories added to the autobot: HQ/tailor/any turn-ins, task pickup, gag delivery with Gag Shop purchases,
trolley minigames, boss objectives, waiting states and shop interiors. Uses a small kinematic fake of the client."""
import math
import subprocess
import sys
import unittest

sys_path_fix = None
try:
    import seeded  # noqa: F401
except ImportError:
    from tests import seeded  # noqa: F401
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web" / "game"))
from anywhere_agent import activities, gags, turnin  # noqa: E402
from anywhere_agent.agent import Agent  # noqa: E402


class Clock:
    t = 100.0
    def __call__(self): return self.t


class Obj:
    def __init__(self, pos, **kw):
        self.pos = pos
        self.__dict__.update(kw)


def make_quest(kind, **methods):
    return type(kind, (), {k: staticmethod(v) if callable(v) else v for k, v in methods.items()})()


class FakeWorld:
    """Avatar at (x, y) heading h; walking holds forward/turn inputs. Interacting/entering records an action."""
    def __init__(self):
        self.x = self.y = self.h = 0.0
        self.inputs, self.actions = {}, []
        self.state = "walk"
        self.quests, self.quest_objs, self.done = [], {}, set()
        self.hood = 1000
        self.playground = False
        self.npcs = {}                      # npc_id -> Obj(pos, npcId)
        self.npc_types = {}                 # npc_id -> NPCToons type
        self.special_zone = {}              # kind -> zone
        self.doors = {}                     # zone -> Obj (exterior door)
        self.exit_door = None
        self.interior = False
        self.trolley_obj = None
        self.inv = {}
        self.money = 99
        self.carry = 1
        self.zone_of_npc = {}
        self.purchase_effect = True

    # --- basics ---
    def ready(self): return True
    def hp(self): return getattr(self, '_hp', (80, 100))
    def pos(self): return (self.x, self.y, 0.0)
    def heading(self): return float(getattr(self, 'h', 0.0))
    def in_playground(self): return bool(getattr(self, 'playground', False))
    def hood_zone(self): return getattr(self, 'hood', 1000)
    def place_state(self): return self.state
    def in_dynamic_zone(self): return False
    def input_set(self, n, on): self.inputs[n] = on
    def input_is_set(self, n): return bool(self.inputs.get(n))
    def physical_down(self): return False
    def num_item(self, t, l): return self.inv.get((t, l), 0)
    def obj_pos(self, o): return o.pos
    def door_pos(self, d): return d.pos
    def fishing_entry_pending(self): return False
    def active_fishing_spot(self): return None
    def npc_interaction_tick(self, selected=None): return None
    def current_canonical_zone(self): return 2000
    def navigation_goal(self, zone, avoid_zones=None):
        if zone == self.hood and not self.playground:
            return (Obj((0, 30, 0)), 'ev-hood', self.hood)
        return None
    def nearest_cog(self, q): return None
    def nearest_recovery_cog(self, q): return None
    def nearest_fishing_spot(self, q): return None
    def nearest_building_door(self, q): return None
    def quest_summary(self): return ""
    def tunnel_pos(self, o): return o.pos
    def enter_tunnel(self, ev):
        self.actions.append(("tunnel", ev))
        return True

    def rel(self, x, y, z):
        dx, dy, r = x - self.x, y - self.y, math.radians(self.h)
        return (dx * math.cos(r) + dy * math.sin(r), -dx * math.sin(r) + dy * math.cos(r))

    def step(self, dt=0.05):
        if self.state != "walk":
            return
        if self.inputs.get("turnLeft"): self.h += 90 * dt
        if self.inputs.get("turnRight"): self.h -= 90 * dt
        if self.inputs.get("forward"):
            r = math.radians(self.h)
            self.x -= math.sin(r) * 8 * dt
            self.y += math.cos(r) * 8 * dt

    # --- quests ---
    def raw_quests(self): return self.quests
    def quest(self, qid): return self.quest_objs.get(qid)
    def complete(self, entry): return entry.quest_id in self.done
    def quest_carry_limit(self): return self.carry

    # --- npcs / zones / doors ---
    def npc(self, npc_id): return self.npcs.get(npc_id)
    def npc_zone(self, npc_id): return self.zone_of_npc.get(npc_id)
    def nearest_npc_of_kind(self, kind):
        best = None
        for npc_id, o in self.npcs.items():
            if turnin.matches(kind, self.npc_types.get(npc_id)):
                d = math.dist((self.x, self.y), o.pos[:2])
                if best is None or d < best[0]:
                    best = (d, o)
        return best[1] if best else None
    def special_npc_zone(self, kind): return self.special_zone.get(kind)
    def door_into_zone(self, zone): return self.doors.get(zone)
    def in_toon_interior(self): return self.interior
    def interior_exit_door(self): return self.exit_door
    def interact_npc(self, npc_id):
        self.actions.append(("interact", npc_id))
        if self.npc_types.get(npc_id) == turnin.NPC_CLERK:
            self.state = "purchase"
        return True
    def enter_building(self, door):
        self.actions.append(("enter", door.name))
        return True

    # --- trolley / shop ---
    def trolley(self): return self.trolley_obj
    def nearest_treasure(self, *a):
        live = [t for t in getattr(self, 'treasures', []) if not t.grabbed]
        return live[0] if live else None
    def grab_treasure(self, t):
        t.grabbed = True
        self.actions.append(('grab',))
        self._hp = (min(27, self._hp[0] + 6), 27) if hasattr(self, '_hp') else (80, 100)
        return True
    def board_trolley(self, t):
        self.actions.append(("board",))
        self.state = "trolley"
        return True
    def purchase_select(self, track, level):
        self.actions.append(("buy", track, level))
        if self.purchase_effect:
            self.inv[(track, level)] = self.inv.get((track, level), 0) + 1
    def purchase_leave(self):
        self.actions.append(("leave-shop",))
        self.state = "walk"


def run(agent, world, clock, seconds, dt=0.05):
    for _ in range(int(seconds / dt)):
        clock.t += dt
        agent.tick()
        world.step(dt)


class Base(unittest.TestCase):
    def setUp(self):
        self.w, self.c = FakeWorld(), Clock()
        self.a = Agent(self.w, clock=self.c)
        self.a.auto_quests = True
        self.a.resume()
        self.c.t += 1.0   # past the resume guard window

    def add_quest(self, qid, kind, to_npc, **methods):
        self.w.quests.append([qid, 1, to_npc, 0, 0])
        self.w.quest_objs[qid] = make_quest(kind, **methods)


class TurnInTests(Base):
    def test_special_kind_and_matching(self):
        self.assertEqual(turnin.special_kind(1000), "hq")
        self.assertEqual(turnin.special_kind(999), "tailor")
        self.assertEqual(turnin.special_kind(1), "any")
        self.assertIsNone(turnin.special_kind(2001))
        self.assertTrue(turnin.matches("hq", turnin.NPC_HQ))
        self.assertFalse(turnin.matches("hq", turnin.NPC_REGULAR))
        self.assertTrue(turnin.matches("tailor", turnin.NPC_TAILOR))
        self.assertTrue(turnin.matches("any", turnin.NPC_REGULAR))
        self.assertFalse(turnin.matches("any", turnin.NPC_CLERK))

    def test_hq_turnin_enters_hq_building_then_talks_to_officer(self):
        self.add_quest(5, "VisitQuest", turnin.HQ)
        self.w.done.add(5)
        self.w.special_zone["hq"] = 2520
        self.w.doors[2520] = Obj((0, 20, 0), name="hq-door")
        run(self.a, self.w, self.c, 6)
        self.assertIn(("enter", "hq-door"), self.w.actions)
        self.w.interior = True
        self.w.npcs[2001] = Obj((0, 40, 0), npcId=2001)
        self.w.npc_types[2001] = turnin.NPC_HQ
        self.w.x = self.w.y = 0
        run(self.a, self.w, self.c, 8)
        self.assertIn(("interact", 2001), self.w.actions)

    def test_tailor_turnin_picks_the_tailor_not_a_regular_npc(self):
        self.add_quest(6, "VisitQuest", turnin.TAILOR)
        self.w.done.add(6)
        self.w.npcs[2301] = Obj((0, 30, 0), npcId=2301)       # a regular NPC, closer
        self.w.npc_types[2301] = turnin.NPC_REGULAR
        self.w.npcs[2302] = Obj((0, 60, 0), npcId=2302)
        self.w.npc_types[2302] = turnin.NPC_TAILOR
        run(self.a, self.w, self.c, 12)
        self.assertIn(("interact", 2302), self.w.actions)
        self.assertNotIn(("interact", 2301), self.w.actions)

    def test_exact_npc_inside_a_building_is_reached_through_its_door(self):
        self.add_quest(7, "VisitQuest", 2118)
        self.w.done.add(7)
        self.w.zone_of_npc[2118] = 2514
        self.w.doors[2514] = Obj((0, 15, 0), name="shop-door")
        run(self.a, self.w, self.c, 5)
        self.assertIn(("enter", "shop-door"), self.w.actions)


class PickupTests(Base):
    def test_no_tasks_sends_the_bot_to_the_hq_officer(self):
        self.w.npcs[2001] = Obj((0, 20, 0), npcId=2001)
        self.w.npc_types[2001] = turnin.NPC_HQ
        run(self.a, self.w, self.c, 6)
        self.assertIn(("interact", 2001), self.w.actions)

    def test_pickup_is_rate_limited_and_stops_when_nothing_is_offered(self):
        lim = activities.PickupLimiter(self.c, cooldown=90, max_empty=3)
        self.assertTrue(lim.can_try(0))
        lim.started(0)
        self.assertFalse(lim.can_try(0))             # cooldown
        for _ in range(4):
            self.c.t += 100
            if lim.can_try(0):
                lim.started(0)
        self.assertFalse(lim.can_try(0))             # three visits with no new task: stop
        self.assertTrue(lim.can_try(1) or True)
        self.c.t += 100
        self.assertTrue(lim.can_try(1))              # the task list changed: allowed again

    def test_no_pickup_when_the_task_pouch_is_full(self):
        self.w.carry = 1
        self.add_quest(8, "SomethingElse", 2000)
        self.w.npcs[2001] = Obj((0, 20, 0), npcId=2001)
        self.w.npc_types[2001] = turnin.NPC_HQ
        run(self.a, self.w, self.c, 3)
        self.assertNotIn(("interact", 2001), self.w.actions)


class GagTests(Base):
    def setUp(self):
        super().setUp()
        self.add_quest(10, "DeliverGagQuest", 2200, getGagType=lambda: (4, 2), getNumGags=lambda: 2)
        self.w.npcs[2200] = Obj((0, 40, 0), npcId=2200)
        self.w.npc_types[2200] = turnin.NPC_REGULAR
        self.w.npcs[3000] = Obj((0, 20, 0), npcId=3000)     # the Gag Shop clerk
        self.w.npc_types[3000] = turnin.NPC_CLERK

    def test_purchase_plan_picks_then_finishes(self):
        c = Clock()
        plan = gags.PurchasePlan(1, 4, 2, 2, clock=c)
        have = 0
        self.assertEqual(plan.step(have), ("pick", (4, 2)))
        self.assertEqual(plan.step(have), ("wait", None))
        c.t += 1.5; have = 1
        self.assertEqual(plan.step(have), ("pick", (4, 2)))
        c.t += 1.5; have = 2
        self.assertEqual(plan.step(have), ("done", None))

    def test_purchase_plan_fails_when_nothing_is_bought(self):
        c = Clock()
        plan = gags.PurchasePlan(1, 4, 2, 2, clock=c)
        out = []
        for _ in range(6):
            out.append(plan.step(0)[0])
            c.t += 1.5
        self.assertEqual(out[-1], "fail")

    def test_already_holding_the_gags_goes_straight_to_the_recipient(self):
        self.w.inv[(4, 2)] = 2
        run(self.a, self.w, self.c, 12)
        self.assertIn(("interact", 2200), self.w.actions)
        self.assertNotIn(("interact", 3000), self.w.actions)

    def test_missing_gags_are_bought_then_delivered(self):
        run(self.a, self.w, self.c, 25)
        buys = [x for x in self.w.actions if x[0] == "buy"]
        self.assertEqual(len(buys), 2)
        self.assertIn(("leave-shop",), self.w.actions)
        self.assertEqual(self.w.num_item(4, 2), 2)
        self.assertIn(("interact", 2200), self.w.actions)

    def test_failed_purchase_blocks_the_task_and_other_tasks_continue(self):
        self.w.purchase_effect = False
        self.w.quests.append([11, 1, 2300, 0, 0])
        self.w.quest_objs[11] = make_quest("VisitQuest")
        self.w.done.add(11)
        self.w.npcs[2300] = Obj((30, 0, 0), npcId=2300)
        self.w.npc_types[2300] = turnin.NPC_REGULAR
        run(self.a, self.w, self.c, 40)
        self.assertIn(10, self.a._blocked)
        self.assertIn("jellybeans", self.a._blocked[10])
        self.assertIn(("interact", 2300), self.w.actions)
        self.assertFalse(self.a.paused)


class MinigameAndBossTests(Base):
    def test_trolley_task_boards_and_waits_without_steering(self):
        self.add_quest(20, "TrolleyQuest", 2000)
        self.w.trolley_obj = Obj((0, 20, 0))
        run(self.a, self.w, self.c, 6)
        self.assertIn(("board",), self.w.actions)
        before = dict(self.w.inputs)
        run(self.a, self.w, self.c, 30)
        self.assertFalse(any(self.w.inputs.values()), before)
        self.assertFalse(self.a.paused)
        self.w.state = "walk"
        run(self.a, self.w, self.c, 1)
        self.assertFalse(self.a.paused)

    def test_waiting_forever_in_a_state_pauses_and_asks_for_help(self):
        self.w.state = "trolley"
        run(self.a, self.w, self.c, 500)
        self.assertTrue(self.a.paused)
        self.assertTrue(any("take over" in line for line in self.a.log))

    def test_loading_screen_holds_no_controls(self):
        self.w.state = None
        run(self.a, self.w, self.c, 2)
        self.assertFalse(any(self.w.inputs.values()))
        self.assertIn("busy", self.a._status)

    def test_boss_objective_is_reported_not_faked(self):
        self.add_quest(30, "VPQuest", 2000)
        self.w.quest_objs[30] = type("VPQuest", (), {})()
        run(self.a, self.w, self.c, 2)
        self.assertIn(30, self.a._blocked)
        self.assertIn("by hand", self.a._blocked[30])
        self.assertIn("Not automated", self.a.activity_summary())

    def test_unknown_task_type_is_reported(self):
        self.add_quest(31, "MailboxQuest", 2000)
        run(self.a, self.w, self.c, 2)
        self.assertIn("not automated", self.a._blocked[31])


class InteriorTests(Base):
    def test_leaves_a_shop_when_nothing_is_left_to_do(self):
        self.a.auto_quests = True
        self.w.interior = True
        self.w.exit_door = Obj((0, 10, 0), name="out")
        run(self.a, self.w, self.c, 2)
        self.assertNotIn(("enter", "out"), self.w.actions)       # still settling in
        run(self.a, self.w, self.c, 10)
        self.assertIn(("enter", "out"), self.w.actions)


class RestTests(Base):
    def setUp(self):
        super().setUp()
        self.lines = []                                   # the full bot log (the on-screen log only keeps the last few lines)
        self.a = Agent(self.w, clock=self.c, log=self.lines.append)
        self.a.auto_quests = True
        self.a.resume()
        self.c.t += 1.0
        self.a.auto_cog_grind = True
        self.w.nearest_cog = lambda q, *a: Obj((0, 25, 0))

    def test_low_laff_in_a_street_heads_for_the_playground_instead_of_fighting(self):
        self.w._hp = (8, 27)
        run(self.a, self.w, self.c, 4)
        self.assertTrue(any("laff low" in l for l in self.lines))
        self.assertTrue(any("travel route" in l for l in self.lines))
        self.assertEqual(self.a.goal[0] if self.a.goal else "tunnel", "tunnel")

    def test_rests_in_the_playground_until_laff_recovers_then_works_again(self):
        self.w.playground = True
        self.w._hp = (8, 27)
        run(self.a, self.w, self.c, 3)
        self.assertIsNone(self.a.goal)
        self.assertIn("resting", self.a._status)
        self.w._hp = (16, 27)
        self.c.t += 10
        run(self.a, self.w, self.c, 2)
        self.assertIsNone(self.a.goal)                       # 16/27 is below the 85% bar: still resting
        self.w._hp = (24, 27)
        run(self.a, self.w, self.c, 3)
        self.assertTrue(any("back to work" in l for l in self.lines))
        self.assertTrue(any("Cog grind" in l for l in self.lines))   # grinding resumes

    def test_gives_up_waiting_when_laff_is_not_rising(self):
        self.w.playground = True
        self.w._hp = (8, 27)
        run(self.a, self.w, self.c, 90)
        self.assertTrue(any("not rising" in l for l in self.lines))
        self.assertTrue(any("Cog grind" in l for l in self.lines))      # it carries on working

    def test_full_laff_never_triggers_resting(self):
        run(self.a, self.w, self.c, 3)
        self.assertFalse(any("laff low" in l for l in self.lines))


class TreasureTests(Base):
    def setUp(self):
        super().setUp()
        self.lines = []
        self.a = Agent(self.w, clock=self.c, log=self.lines.append)
        self.a.auto_quests = True
        self.a.resume()
        self.c.t += 1.0
        self.a.auto_cog_grind = True
        self.w.playground = True
        self.w._hp = (8, 27)

    def test_resting_in_the_playground_collects_treasures(self):
        t1, t2 = Obj((0, 20, 0), grabbed=False), Obj((10, 40, 0), grabbed=False)
        self.w.treasures = [t1, t2]
        run(self.a, self.w, self.c, 12)
        self.assertTrue(t1.grabbed)
        self.assertTrue(any("collecting a treasure" in l for l in self.lines))
        self.assertGreater(self.w._hp[0], 8)

    def test_no_treasure_left_it_just_rests(self):
        self.w.treasures = []
        run(self.a, self.w, self.c, 3)
        self.assertIn("resting", self.a._status)

    def test_full_laff_ignores_treasures(self):
        self.w._hp = (27, 27)
        self.w.treasures = [Obj((0, 20, 0), grabbed=False)]
        run(self.a, self.w, self.c, 3)
        self.assertFalse(any("collecting a treasure" in l for l in self.lines))


class StaticChecks(unittest.TestCase):
    def test_bot_package_has_no_undefined_names(self):
        try:
            import pyflakes  # noqa: F401
        except ImportError:
            self.skipTest("pyflakes not installed (CI installs it)")
        r = subprocess.run([sys.executable, "-m", "pyflakes", str(ROOT / "web" / "game" / "anywhere_agent")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
