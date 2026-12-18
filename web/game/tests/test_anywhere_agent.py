"""Regression tests for the client-side autobot's pure logic and battle dispatch."""
import unittest

from anywhere_agent import battle_choice, geometry, quest_view
from anywhere_agent.agent import Agent
from anywhere_agent.stuck import StuckDetector
from anywhere_agent.takeover import HumanGuard


class FakeWorld:
    def __init__(self):
        self.state = "walk"
        self.battle_state_value = "Attack"
        self.inputs = {}
        self.physical = False
        self.actions = []
        self.battle = type("Battle", (), {})()
        self.battle._TownBattle__handleAttackPanelDone = lambda value: self.actions.append(("attack", value))
        self.battle._TownBattle__handleChooseCogPanelDone = lambda value: self.actions.append(("target", value))
        self.battle._TownBattle__handleRunPanelDone = lambda value: self.actions.append(("run", value))

    def ready(self): return True
    def hp(self): return 80, 100
    def pos(self): return (0, 0, 0)
    def heading(self): return float(getattr(self, 'h', 0.0))
    def in_playground(self): return bool(getattr(self, 'playground', False))
    def hood_zone(self): return getattr(self, 'hood', 1000)
    def place_state(self): return self.state
    def town_battle(self): return self.battle
    def battle_state(self): return self.battle_state_value
    def battle_cogs(self): return [{"hp": 18}, {"hp": 7}, {"hp": 0}]
    def num_item(self, track, level): return 1 if (track, level) == (4, 2) else 0
    def input_set(self, name, on): self.inputs[name] = on
    def input_is_set(self, name): return bool(self.inputs.get(name))
    def physical_down(self): return self.physical
    def in_toon_interior(self): return False


class PureBotTests(unittest.TestCase):
    def test_quest_rows_are_parsed_without_partial_rows(self):
        rows = [[10, 1, 2, 3, 4], [11, 5, 6], None]
        parsed = quest_view.parse(rows)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].quest_id, 10)
        self.assertEqual(parsed[0].progress, 4)

    def test_attack_picker_uses_available_highest_priority_gag(self):
        count = lambda track, level: int((track, level) in {(4, 2), (5, 6)})
        self.assertEqual(battle_choice.pick_attack(count), (4, 2))

    def test_target_picker_skips_defeated_cogs(self):
        self.assertEqual(battle_choice.pick_target([{"hp": 18}, {"hp": 7}, {"hp": 0}]), 1)
        self.assertIsNone(battle_choice.pick_target([{"hp": 0}]))

    def test_steering_arrives_and_turns_toward_target(self):
        self.assertTrue(geometry.steer(0.2, 0.2)["arrived"])
        turn = geometry.steer(-10, 2)
        self.assertTrue(turn["left"])
        self.assertFalse(turn["right"])
        self.assertFalse(turn["forward"])

    def test_stuck_detector_triggers_only_after_stationary_window(self):
        now = [0.0]
        detector = StuckDetector(window=1.0, min_move=0.4, clock=lambda: now[0])
        self.assertFalse(detector.update((0, 0, 0), True))
        now[0] = 0.5
        self.assertFalse(detector.update((0.1, 0, 0), True))
        now[0] = 1.6
        self.assertTrue(detector.update((0.1, 0, 0), True))

    def test_human_guard_detects_physical_takeover(self):
        active = {"physical": False, "forward": False}
        guard = HumanGuard(lambda key: active.get(key, False), lambda: active["physical"])
        self.assertFalse(guard.human_active(set()))
        active["forward"] = True
        self.assertTrue(guard.human_active(set()))
        active["forward"] = False
        active["physical"] = True
        self.assertTrue(guard.human_active(set()))

    def test_agent_starts_paused_and_resumes(self):
        world = FakeWorld()
        agent = Agent(world)
        self.assertTrue(agent.paused)
        self.assertIn("PAUSED", agent.tick())
        agent.resume()
        self.assertFalse(agent.paused)
        self.assertIn("idle", agent.tick())

    def test_auto_battle_dispatches_selected_gag_to_game_handler(self):
        world = FakeWorld()
        world.state = "battle"
        agent = Agent(world)
        agent.resume()
        status = agent.tick()
        self.assertIn("BATTLE", status)
        self.assertEqual(world.actions[0][0], "attack")
        self.assertEqual(world.actions[0][1]["mode"], "Inventory")
        self.assertEqual((world.actions[0][1]["track"], world.actions[0][1]["level"]), (4, 2))


if __name__ == "__main__":
    unittest.main()
