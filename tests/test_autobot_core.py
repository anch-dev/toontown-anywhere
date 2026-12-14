import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web" / "game"))
from anywhere_agent import battle_choice, geometry, quest_view


class QuestViewTests(unittest.TestCase):
    def test_parse_active_task_rows(self):
        rows = [[101, 11, 12, 3, 4], [202, 13, 14, 5, 6], [1, 2]]
        parsed = quest_view.parse(rows)
        self.assertEqual([entry.quest_id for entry in parsed], [101, 202])
        self.assertEqual(parsed[0].progress, 4)

    def test_completed_task_is_selected_for_turn_in(self):
        entries = quest_view.parse([[101, 11, 12, 3, 4], [202, 13, 14, 5, 6]])
        goal = quest_view.next_goal(entries, lambda entry: entry.quest_id == 202)
        self.assertEqual(goal[0:2], ("turn_in", 14))


class BattleChoiceTests(unittest.TestCase):
    def test_prefers_highest_available_gag_in_priority_track(self):
        inventory = {(4, 2): 1, (5, 5): 1}
        self.assertEqual(battle_choice.pick_attack(lambda track, level: inventory.get((track, level), 0)), (4, 2))

    def test_targets_lowest_live_cog_hp(self):
        self.assertEqual(battle_choice.pick_target([{"hp": 20}, {"hp": 4}, {"hp": 0}]), 1)


class SteeringTests(unittest.TestCase):
    def test_arrival_releases_movement(self):
        result = geometry.steer(0.5, 0.5)
        self.assertTrue(result["arrived"])
        self.assertFalse(result["forward"])

    def test_forward_requires_reasonable_heading(self):
        self.assertTrue(geometry.steer(0, 10)["forward"])
        self.assertFalse(geometry.steer(10, 0)["forward"])


if __name__ == "__main__":
    unittest.main()
